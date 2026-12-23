"""Lightweight RTSP live preview window powered by FFmpeg and Qt."""

import datetime
import ipaddress
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.parse

from i18n import t
from qt_compat import (
    ALIGN_CENTER,
    ECHO_PASSWORD,
    KEEP_ASPECT_RATIO,
    MOUSE_LEFT_BUTTON,
    SCROLLBAR_AS_NEEDED,
    SIZE_IGNORED,
    SMOOTH_TRANSFORMATION,
    QColor,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QImage,
    QLabel,
    QLineEdit,
    QListView,
    QPainter,
    QPixmap,
    QPushButton,
    QRect,
    QSizePolicy,
    QThread,
    QTimer,
    QVBoxLayout,
    QWidget,
    pyqtSignal,
)

STREAM_SUB = "sub"
STREAM_MAIN = "main"
DEFAULT_RTSP_PORT = 554
DEFAULT_CONNECT_TIMEOUT = 12.0
MAX_FRAME_BUFFER_BYTES = 4 * 1024 * 1024

_JPEG_SOI = b"\xff\xd8\xff"
_JPEG_EOI = b"\xff\xd9"
_RTSP_CRED_RE = re.compile(r"rtsp://[^@\s/]+@", re.IGNORECASE)


def find_ffmpeg() -> str:
    """Return path to the ffmpeg executable, or an empty string if unavailable."""
    return shutil.which("ffmpeg") or ""


def normalize_preview_devices(
    devices, current_ip: str, current_model: str = ""
) -> list[dict]:
    """Return a deduplicated list of {ip, model} entries with valid IPv4 addresses."""
    result = []
    seen = set()
    for entry in devices or ():
        raw_ip = str(entry.get("ip", "")).strip()
        if not raw_ip or raw_ip in seen:
            continue
        try:
            ipaddress.IPv4Address(raw_ip)
        except ipaddress.AddressValueError:
            continue
        seen.add(raw_ip)
        raw_model = str(entry.get("model") or entry.get("modelo") or entry.get("nombre") or "").strip()
        result.append({"ip": raw_ip, "model": raw_model})

    cur_ip = current_ip.strip()
    if cur_ip and cur_ip not in seen:
        try:
            ipaddress.IPv4Address(cur_ip)
            result.insert(0, {"ip": cur_ip, "model": current_model.strip()})
        except ipaddress.AddressValueError:
            pass
    return result


def default_snapshot_filename(ip: str, now=None) -> str:
    """Build a filesystem-safe default JPEG snapshot filename."""
    stamp = (now or datetime.datetime.now()).strftime("%Y%m%d_%H%M%S")
    safe_ip = re.sub(r"[^0-9A-Za-z_-]+", "_", ip.strip()).strip("_") or "camera"
    return f"snapshot_{safe_ip}_{stamp}.jpg"


def build_rtsp_url(
    ip: str,
    username: str = "admin",
    password: str = "",
    stream: str = STREAM_SUB,
    port: int = DEFAULT_RTSP_PORT,
    channel: int = 1,
) -> str:
    """Build a standard Hikvision RTSP URL with properly escaped credentials."""
    address = ipaddress.IPv4Address(ip.strip())
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError("Invalid RTSP port")
    if not isinstance(channel, int) or not 1 <= channel <= 256:
        raise ValueError("Invalid channel number")
    if stream not in (STREAM_SUB, STREAM_MAIN):
        raise ValueError("Invalid stream type")

    stream_suffix = "01" if stream == STREAM_MAIN else "02"
    path = f"/Streaming/Channels/{channel}{stream_suffix}"

    user_clean = username.strip()
    if user_clean or password:
        user_enc = urllib.parse.quote(user_clean, safe="")
        pass_enc = urllib.parse.quote(password, safe="")
        auth = f"{user_enc}:{pass_enc}@"
    else:
        auth = ""

    return f"rtsp://{auth}{address}:{port}{path}"


def redact_rtsp_credentials(text: str) -> str:
    """Remove embedded credentials from any RTSP URLs before logging or display."""
    if not text:
        return ""
    return _RTSP_CRED_RE.sub("rtsp://***@", text)


def classify_ffmpeg_error(stderr_text: str) -> tuple[str, bool]:
    """Map FFmpeg stderr output to (translation_key, is_auth_error)."""
    low = (stderr_text or "").lower()
    if "401" in low or "unauthorized" in low or "authorization failed" in low:
        return "rtsp_err_auth", True
    if "404" in low or "stream not found" in low or "not found" in low:
        return "rtsp_err_not_found", False
    if any(
        token in low
        for token in (
            "connection refused",
            "no route to host",
            "network is unreachable",
            "connection timed out",
            "timed out",
            "failed to resolve",
            "i/o error",
        )
    ):
        return "rtsp_err_connect", False
    return "rtsp_err_generic", False


def build_ffmpeg_command(ffmpeg_path: str, rtsp_url: str, stream: str = STREAM_SUB) -> list[str]:
    """Return the FFmpeg command to transcode an RTSP stream to low-latency MJPEG frames."""
    max_width = 1280 if stream == STREAM_MAIN else 960
    return [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel", "error",
        "-rtsp_transport", "tcp",
        "-fflags", "nobuffer",
        "-flags", "low_delay",
        "-i", rtsp_url,
        "-an",
        "-sn",
        "-vf", f"scale=w='min({max_width},iw)':h=-2",
        "-r", "15",
        "-f", "image2pipe",
        "-vcodec", "mjpeg",
        "-q:v", "5",
        "-",
    ]


def extract_jpeg_frames(buffer: bytearray) -> list[bytes]:
    """Extract all complete JPEG frames from a byte buffer, keeping any trailing partial data."""
    frames = []
    while True:
        start = buffer.find(_JPEG_SOI)
        if start == -1:
            if len(buffer) > 2:
                del buffer[:-2]
            break
        if start > 0:
            del buffer[:start]
        end = buffer.find(_JPEG_EOI, 3)
        if end == -1:
            if len(buffer) > MAX_FRAME_BUFFER_BYTES:
                buffer.clear()
            break
        frames.append(bytes(buffer[: end + 2]))
        del buffer[: end + 2]
    return frames


class RtspStreamThread(QThread):
    """Background worker that reads MJPEG frames from FFmpeg without blocking the UI."""

    frame_ready = pyqtSignal(QImage)
    stream_error = pyqtSignal(str, bool)
    stream_stopped = pyqtSignal()

    def __init__(
        self,
        ffmpeg_path: str,
        rtsp_url: str,
        stream: str = STREAM_SUB,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
    ):
        super().__init__()
        self._ffmpeg_path = ffmpeg_path
        self._rtsp_url = rtsp_url
        self._stream = stream
        self._connect_timeout = connect_timeout
        self._stop_event = threading.Event()
        self._proc_lock = threading.Lock()
        self._process = None
        self._got_frame = False
        self._timed_out = False

    def stop(self):
        """Request immediate stop and terminate the underlying FFmpeg process."""
        self._stop_event.set()
        self.requestInterruption()
        self._terminate_process()

    def _terminate_process(self):
        with self._proc_lock:
            proc = self._process
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=1.0)
        except Exception:
            pass

    def _on_connect_timeout(self):
        if not self._got_frame and not self._stop_event.is_set():
            self._timed_out = True
            self._terminate_process()

    def run(self):
        cmd = build_ffmpeg_command(self._ffmpeg_path, self._rtsp_url, self._stream)
        stderr_chunks = []
        timeout_timer = None
        proc = None

        try:
            popen_kwargs = {
                "stdin": subprocess.DEVNULL,
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
            }
            if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
                popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

            proc = subprocess.Popen(cmd, **popen_kwargs)
            with self._proc_lock:
                self._process = proc

            if self._stop_event.is_set():
                self._terminate_process()
                return

            def _drain_stderr():
                collected = 0
                try:
                    while proc.stderr:
                        chunk = proc.stderr.read(4096)
                        if not chunk:
                            break
                        if collected < 16384:
                            stderr_chunks.append(chunk)
                            collected += len(chunk)
                except Exception:
                    pass

            stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
            stderr_thread.start()

            if self._connect_timeout > 0:
                timeout_timer = threading.Timer(self._connect_timeout, self._on_connect_timeout)
                timeout_timer.daemon = True
                timeout_timer.start()

            buffer = bytearray()
            while not self._stop_event.is_set() and proc.stdout:
                chunk = proc.stdout.read(32768)
                if not chunk:
                    break
                buffer.extend(chunk)
                frames = extract_jpeg_frames(buffer)
                if not frames:
                    continue
                # Decode only the latest frame in the batch to avoid latency buildup.
                image = QImage.fromData(frames[-1], "JPG")
                if not image.isNull():
                    if not self._got_frame:
                        self._got_frame = True
                        if timeout_timer:
                            timeout_timer.cancel()
                    self.frame_ready.emit(image)

            stderr_thread.join(timeout=1.0)
            try:
                proc.wait(timeout=1.0)
            except Exception:
                self._terminate_process()

            if not self._stop_event.is_set():
                if self._timed_out:
                    self.stream_error.emit("rtsp_err_timeout", False)
                else:
                    stderr_text = redact_rtsp_credentials(
                        b"".join(stderr_chunks).decode("utf-8", errors="replace")
                    )
                    err_key, is_auth = classify_ffmpeg_error(stderr_text)
                    self.stream_error.emit(err_key, is_auth)
        except FileNotFoundError:
            if not self._stop_event.is_set():
                self.stream_error.emit("rtsp_ffmpeg_missing", False)
        except Exception:
            if not self._stop_event.is_set():
                self.stream_error.emit("rtsp_err_generic", False)
        finally:
            if timeout_timer:
                timeout_timer.cancel()
            self._terminate_process()
            if proc is not None:
                for stream_pipe in (proc.stdout, proc.stderr):
                    if stream_pipe is not None:
                        try:
                            stream_pipe.close()
                        except Exception:
                            pass
            with self._proc_lock:
                self._process = None
            self._rtsp_url = ""
            self.stream_stopped.emit()


class DeviceComboBox(QComboBox):
    """ComboBox that opens reliably on a single click anywhere on the widget."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._left_pressed = False

    def mousePressEvent(self, event):
        if event.button() == MOUSE_LEFT_BUTTON:
            self._left_pressed = True
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == MOUSE_LEFT_BUTTON and self._left_pressed:
            self._left_pressed = False
            pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
            event.accept()
            if self.rect().contains(pos):
                if self.view().isVisible():
                    self.hidePopup()
                else:
                    self.showPopup()
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event):
        # Ignore wheel over the closed selector so hovering doesn't accidentally switch cameras;
        # wheel scrolling inside the opened popup goes directly to QListView.
        event.ignore()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setPen(QColor("#9FB0C0"))
        arrow_rect = QRect(self.width() - 22, 0, 20, self.height())
        painter.drawText(arrow_rect, ALIGN_CENTER, "▾")
        painter.end()


class RtspPreviewDialog(QDialog):
    """Minimal VLC-style RTSP preview window with Sub Stream / Main Stream toggle."""

    def __init__(
        self,
        ip: str,
        model: str = "",
        initial_password: str = "",
        lang: str = "en",
        devices=None,
        parent=None,
    ):
        super().__init__(parent)
        self.ip = ip.strip()
        self.model = model.strip()
        self.current_lang = lang if lang in ("en", "es") else "en"
        self.current_stream = STREAM_SUB
        self._stream_thread = None
        self._stream_gen = 0
        self._last_image = None
        self._is_live = False
        self._status_notice_until = 0.0

        self.setMinimumSize(680, 400)
        self.resize(900, 540)
        self.setStyleSheet("""
            QDialog {
                background: #0E1116;
                color: #E5EAF0;
            }
            QWidget#CredBar {
                background: #18222D;
                border-bottom: 1px solid #283645;
            }
            QWidget#ControlBar {
                background: #18222D;
                border-top: 1px solid #283645;
            }
            QLabel {
                color: #D5DEE7;
                font-family: 'Inter', 'Ubuntu', 'Segoe UI', sans-serif;
                font-size: 12px;
                background: transparent;
            }
            QLabel#VideoCanvas {
                background: #0B0E12;
                color: #8E9DAA;
                font-size: 13px;
            }
            QLabel#StreamStatus {
                color: #9FB0C0;
                font-size: 12px;
            }
            QLineEdit {
                background: #0E151D;
                color: #F5F7FA;
                border: 1px solid #354657;
                border-radius: 5px;
                padding: 5px 8px;
                font-size: 12px;
            }
            QLineEdit:focus {
                border-color: #C83B46;
            }
            QPushButton {
                background: #243342;
                color: #E5EAF0;
                border: 1px solid #384B5E;
                border-radius: 5px;
                padding: 6px 12px;
                font-size: 12px;
                font-weight: 500;
            }
            QPushButton:hover {
                background: #2F4255;
                border-color: #50667C;
            }
            QPushButton:pressed {
                background: #1B2733;
            }
            QPushButton:disabled {
                color: #6B7B8B;
                background: #1B242E;
                border-color: #253240;
            }
            QPushButton[activeStream="true"] {
                background: #C83B46;
                color: white;
                border: 1px solid #C83B46;
                font-weight: bold;
            }
            QPushButton[activeStream="true"]:hover {
                background: #B1313D;
                border-color: #B1313D;
            }
            QPushButton#BtnConnect {
                background: #C83B46;
                color: white;
                border: 1px solid #C83B46;
                font-weight: bold;
            }
            QPushButton#BtnConnect:hover {
                background: #B1313D;
            }
            QComboBox {
                combobox-popup: 0;
                background: #243342;
                color: #E5EAF0;
                border: 1px solid #384B5E;
                border-radius: 5px;
                padding: 5px 24px 5px 10px;
                font-size: 12px;
            }
            QComboBox:hover {
                background: #2F4255;
                border-color: #50667C;
            }
            QComboBox:focus {
                border-color: #C83B46;
            }
            QComboBox::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 22px;
                border: none;
            }
            QComboBox::down-arrow {
                image: none;
                border: none;
                width: 0px;
                height: 0px;
            }
            QComboBox QAbstractItemView {
                background: #18222D;
                color: #E5EAF0;
                border: 1px solid #384B5E;
                selection-background-color: #C83B46;
                selection-color: white;
                outline: none;
                padding: 4px;
            }
            QComboBox QAbstractItemView::item {
                min-height: 22px;
                padding: 2px 8px;
            }
            QScrollBar:vertical {
                background: #131B24;
                width: 10px;
                margin: 2px 0;
                border-radius: 4px;
            }
            QScrollBar::handle:vertical {
                background: #3B4F63;
                min-height: 24px;
                border-radius: 4px;
            }
            QScrollBar::handle:vertical:hover {
                background: #536D87;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Compact inline credentials bar (auto-hides once video is live)
        self.cred_bar = QWidget()
        self.cred_bar.setObjectName("CredBar")
        cred_layout = QHBoxLayout(self.cred_bar)
        cred_layout.setContentsMargins(12, 8, 12, 8)
        cred_layout.setSpacing(8)

        self.lbl_user = QLabel()
        self.txt_user = QLineEdit("admin")
        self.txt_user.setMaximumWidth(120)
        self.txt_user.returnPressed.connect(self.start_stream)

        self.lbl_pass = QLabel()
        self.txt_password = QLineEdit()
        self.txt_password.setEchoMode(ECHO_PASSWORD)
        self.txt_password.setMinimumWidth(160)
        self.txt_password.returnPressed.connect(self.start_stream)

        self.btn_connect = QPushButton()
        self.btn_connect.setObjectName("BtnConnect")
        self.btn_connect.clicked.connect(self.start_stream)

        cred_layout.addWidget(self.lbl_user)
        cred_layout.addWidget(self.txt_user)
        cred_layout.addWidget(self.lbl_pass)
        cred_layout.addWidget(self.txt_password, 1)
        cred_layout.addWidget(self.btn_connect)
        layout.addWidget(self.cred_bar)

        # Main dark video canvas (like VLC)
        self.video_label = QLabel()
        self.video_label.setObjectName("VideoCanvas")
        self.video_label.setAlignment(ALIGN_CENTER)
        self.video_label.setSizePolicy(QSizePolicy(SIZE_IGNORED, SIZE_IGNORED))
        self.video_label.setMinimumSize(320, 200)
        layout.addWidget(self.video_label, 1)

        # Minimal bottom control bar
        self.control_bar = QWidget(self)
        self.control_bar.setObjectName("ControlBar")
        ctrl_layout = QHBoxLayout(self.control_bar)
        ctrl_layout.setContentsMargins(12, 8, 12, 8)
        ctrl_layout.setSpacing(8)

        # Parent DeviceComboBox to control_bar so it inherits `combobox-popup: 0`
        # before Qt builds its popup container (ensuring 1-click open + scrollbar).
        self.cmb_device = DeviceComboBox(self.control_bar)
        self.cmb_device.setMinimumWidth(160)
        self.cmb_device.setMaximumWidth(260)
        self.cmb_device.setMaxVisibleItems(10)
        device_view = QListView(self.cmb_device)
        device_view.setVerticalScrollBarPolicy(SCROLLBAR_AS_NEEDED)
        device_view.setMinimumWidth(260)
        self.cmb_device.setView(device_view)
        self.cmb_device.currentIndexChanged.connect(self._on_device_changed)

        self.btn_sub_stream = QPushButton()
        self.btn_sub_stream.clicked.connect(lambda: self.switch_stream(STREAM_SUB))
        self.btn_main_stream = QPushButton()
        self.btn_main_stream.clicked.connect(lambda: self.switch_stream(STREAM_MAIN))

        self.btn_snapshot = QPushButton()
        self.btn_snapshot.setEnabled(False)
        self.btn_snapshot.clicked.connect(self.save_snapshot)

        self.lbl_status = QLabel()
        self.lbl_status.setObjectName("StreamStatus")

        self.btn_auth = QPushButton()
        self.btn_auth.clicked.connect(self._toggle_cred_bar)

        self.btn_play_stop = QPushButton()
        self.btn_play_stop.clicked.connect(self.toggle_play_stop)

        ctrl_layout.addWidget(self.cmb_device)
        ctrl_layout.addWidget(self.btn_sub_stream)
        ctrl_layout.addWidget(self.btn_main_stream)
        ctrl_layout.addWidget(self.btn_snapshot)
        ctrl_layout.addSpacing(6)
        ctrl_layout.addWidget(self.lbl_status, 1)
        ctrl_layout.addWidget(self.btn_auth)
        ctrl_layout.addWidget(self.btn_play_stop)
        layout.addWidget(self.control_bar)

        for btn in (
            self.btn_connect,
            self.btn_sub_stream,
            self.btn_main_stream,
            self.btn_snapshot,
            self.btn_auth,
            self.btn_play_stop,
        ):
            btn.setAutoDefault(False)
            btn.setDefault(False)

        self.set_devices(devices)
        self._update_stream_buttons()
        self.retranslate_ui()

        if initial_password:
            self.txt_password.setText(initial_password)
            QTimer.singleShot(0, self.start_stream)
        else:
            self.video_label.setText(self.t("rtsp_enter_credentials"))
            self.txt_password.setFocus()

    def t(self, key: str, **kwargs) -> str:
        return t(key, lang=self.current_lang, **kwargs)

    def retranslate_ui(self):
        target = f"{self.model} ({self.ip})" if self.model else self.ip
        self.setWindowTitle(self.t("rtsp_window_title", target=target))
        self.lbl_user.setText(self.t("rtsp_user"))
        self.lbl_pass.setText(self.t("rtsp_password"))
        self.txt_password.setPlaceholderText(self.t("enter_password"))
        self.btn_connect.setText(self.t("rtsp_connect"))
        self.btn_sub_stream.setText(self.t("rtsp_sub_stream"))
        self.btn_main_stream.setText(self.t("rtsp_main_stream"))
        self.btn_snapshot.setText(self.t("rtsp_snapshot"))
        self.btn_snapshot.setToolTip(self.t("rtsp_snapshot_tooltip"))
        self.cmb_device.setToolTip(self.t("rtsp_device_tooltip"))
        self.btn_auth.setText(self.t("rtsp_credentials_btn"))
        self._update_play_stop_label()

    def set_devices(self, devices):
        """Populate the device dropdown without interrupting an active stream."""
        entries = normalize_preview_devices(devices, self.ip, self.model)
        self.cmb_device.blockSignals(True)
        try:
            self.cmb_device.clear()
            selected_idx = 0
            for idx, entry in enumerate(entries):
                ip_val = entry["ip"]
                model_val = entry["model"]
                label = f"{ip_val} · {model_val}" if model_val else ip_val
                self.cmb_device.addItem(label, (ip_val, model_val))
                if ip_val == self.ip:
                    selected_idx = idx
                    if model_val and not self.model:
                        self.model = model_val
            if self.cmb_device.count() > 0:
                self.cmb_device.setCurrentIndex(selected_idx)
        finally:
            self.cmb_device.blockSignals(False)

    def _on_device_changed(self, index: int):
        data = self.cmb_device.itemData(index)
        if not data:
            return
        new_ip, new_model = data
        if new_ip == self.ip:
            return
        was_active = self._is_live or (self._stream_thread is not None and self._stream_thread.isRunning())
        self.ip = new_ip
        self.model = new_model
        self.retranslate_ui()
        if was_active or self.txt_password.text():
            self.start_stream()
        else:
            self.stop_stream()
            self._last_image = None
            self.btn_snapshot.setEnabled(False)
            self.video_label.setPixmap(QPixmap())
            self.video_label.setText(self.t("rtsp_enter_credentials"))

    def save_snapshot(self) -> str:
        """Save the current live video frame to an image file."""
        if self._last_image is None or self._last_image.isNull():
            return ""
        captured = self._last_image.copy()
        suggested = default_snapshot_filename(self.ip)
        filename, selected_filter = QFileDialog.getSaveFileName(
            self,
            self.t("rtsp_snapshot_dialog_title"),
            suggested,
            self.t("rtsp_snapshot_filter"),
        )
        if not filename:
            return ""
        root, ext = os.path.splitext(filename)
        if not ext:
            ext = ".png" if "png" in (selected_filter or "").lower() else ".jpg"
            filename = root + ext

        if captured.save(filename):
            self._status_notice_until = time.monotonic() + 3.0
            self.lbl_status.setText(
                self.t("rtsp_snapshot_saved", filename=os.path.basename(filename))
            )
            return filename

        self._status_notice_until = time.monotonic() + 3.0
        self.lbl_status.setText(self.t("rtsp_snapshot_error"))
        return ""

    def _update_play_stop_label(self):
        running = self._stream_thread is not None and self._stream_thread.isRunning()
        self.btn_play_stop.setText(self.t("rtsp_stop") if running else self.t("rtsp_reconnect"))

    def _update_stream_buttons(self):
        self.btn_sub_stream.setProperty(
            "activeStream", "true" if self.current_stream == STREAM_SUB else "false"
        )
        self.btn_main_stream.setProperty(
            "activeStream", "true" if self.current_stream == STREAM_MAIN else "false"
        )
        for btn in (self.btn_sub_stream, self.btn_main_stream):
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _toggle_cred_bar(self):
        visible = not self.cred_bar.isVisible()
        self.cred_bar.setVisible(visible)
        if visible:
            self.txt_password.setFocus()
            self.txt_password.selectAll()

    def switch_stream(self, stream: str):
        """Switch between Sub Stream (102) and Main Stream (101)."""
        if stream not in (STREAM_SUB, STREAM_MAIN):
            return
        if stream == self.current_stream and self._stream_thread and self._stream_thread.isRunning():
            return
        self.current_stream = stream
        self._update_stream_buttons()
        if self._is_live or (self._stream_thread and self._stream_thread.isRunning()) or self.txt_password.text():
            self.start_stream()

    def toggle_play_stop(self):
        if self._stream_thread and self._stream_thread.isRunning():
            self.stop_stream()
            self.lbl_status.setText(self.t("rtsp_stopped"))
        else:
            self.start_stream()

    def start_stream(self):
        """Start (or restart) the RTSP live stream for the active channel."""
        self.stop_stream()

        ffmpeg_path = find_ffmpeg()
        if not ffmpeg_path:
            self.video_label.setPixmap(QPixmap())
            self.video_label.setText(self.t("rtsp_ffmpeg_missing"))
            self.lbl_status.setText(self.t("rtsp_ffmpeg_missing_short"))
            self._update_play_stop_label()
            return

        try:
            rtsp_url = build_rtsp_url(
                ip=self.ip,
                username=self.txt_user.text(),
                password=self.txt_password.text(),
                stream=self.current_stream,
            )
        except ValueError:
            self.video_label.setPixmap(QPixmap())
            self.video_label.setText(self.t("invalid_ip_msg"))
            self.lbl_status.setText(self.t("invalid_ip_title"))
            return

        self._is_live = False
        self._last_image = None
        self._status_notice_until = 0.0
        self.btn_snapshot.setEnabled(False)
        stream_name = (
            self.t("rtsp_main_stream") if self.current_stream == STREAM_MAIN else self.t("rtsp_sub_stream")
        )
        self.video_label.setPixmap(QPixmap())
        self.video_label.setText(self.t("rtsp_connecting", stream=stream_name))
        self.lbl_status.setText(self.t("rtsp_connecting", stream=stream_name))

        worker = RtspStreamThread(ffmpeg_path, rtsp_url, stream=self.current_stream)
        self._stream_gen += 1
        gen = self._stream_gen
        worker.frame_ready.connect(lambda img, g=gen: self._on_frame(img, g))
        worker.stream_error.connect(lambda key, is_auth, g=gen: self._on_error(key, is_auth, g))
        worker.stream_stopped.connect(lambda g=gen: self._on_stopped(g))
        self._stream_thread = worker
        self._update_play_stop_label()
        worker.start()

    def stop_stream(self):
        """Stop any running FFmpeg stream thread cleanly."""
        self._stream_gen += 1
        worker = self._stream_thread
        self._stream_thread = None
        self._is_live = False
        if worker is not None:
            try:
                worker.blockSignals(True)
            except Exception:
                pass
            worker.stop()
            if worker.isRunning():
                worker.wait(1500)
        self._update_play_stop_label()

    def _render_last_frame(self):
        if self._last_image is None or self._last_image.isNull():
            return
        target_size = self.video_label.size()
        if target_size.width() <= 0 or target_size.height() <= 0:
            return
        pixmap = QPixmap.fromImage(self._last_image).scaled(
            target_size, KEEP_ASPECT_RATIO, SMOOTH_TRANSFORMATION
        )
        self.video_label.setPixmap(pixmap)

    def _on_frame(self, image: QImage, gen=None):
        if gen is not None and gen != self._stream_gen:
            return
        if not self._is_live:
            self._is_live = True
            self.cred_bar.hide()
        self._last_image = image
        self.btn_snapshot.setEnabled(True)
        self._render_last_frame()
        if time.monotonic() >= self._status_notice_until:
            stream_name = (
                self.t("rtsp_main_stream")
                if self.current_stream == STREAM_MAIN
                else self.t("rtsp_sub_stream")
            )
            self.lbl_status.setText(f"{stream_name} · {image.width()}×{image.height()}")

    def _on_error(self, error_key: str, is_auth_error: bool, gen=None):
        if gen is not None and gen != self._stream_gen:
            return
        self._is_live = False
        self._last_image = None
        self.btn_snapshot.setEnabled(False)
        msg = self.t(error_key)
        self.video_label.setPixmap(QPixmap())
        self.video_label.setText(msg)
        self.lbl_status.setText(msg)
        self.lbl_status.setToolTip(msg)
        if is_auth_error:
            self.cred_bar.show()
            self.txt_password.setFocus()
            self.txt_password.selectAll()

    def _on_stopped(self, gen=None):
        if gen is not None and gen != self._stream_gen:
            return
        self._update_play_stop_label()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._render_last_frame()

    def done(self, result):
        self.stop_stream()
        self.txt_password.clear()
        super().done(result)

    def closeEvent(self, event):
        self.stop_stream()
        self.txt_password.clear()
        super().closeEvent(event)
