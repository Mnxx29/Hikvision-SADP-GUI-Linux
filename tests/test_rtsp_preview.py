import os
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from qt_compat import QApplication, QImage, QSettings, SETTINGS_INI, SETTINGS_USER
    from rtsp_preview import (
        STREAM_MAIN,
        STREAM_SUB,
        RtspPreviewDialog,
        build_ffmpeg_command,
        build_rtsp_url,
        classify_ffmpeg_error,
        default_snapshot_filename,
        extract_jpeg_frames,
        normalize_preview_devices,
        redact_rtsp_credentials,
    )
    from gui_sadp import SADPGui
    HAS_QT = True
except ImportError:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PyQt6 or PyQt5 is required for rtsp_preview tests")
class RtspHelperTests(unittest.TestCase):
    def test_build_rtsp_url_encodes_credentials_and_selects_stream(self):
        sub_url = build_rtsp_url("192.168.1.64", "admin", "p@ss:w/rd#1", STREAM_SUB)
        self.assertEqual(
            sub_url,
            "rtsp://admin:p%40ss%3Aw%2Frd%231@192.168.1.64:554/Streaming/Channels/102",
        )
        main_url = build_rtsp_url("192.168.1.64", "admin", "secret", STREAM_MAIN)
        self.assertEqual(
            main_url,
            "rtsp://admin:secret@192.168.1.64:554/Streaming/Channels/101",
        )
        anon_url = build_rtsp_url("192.168.1.64", "", "", STREAM_SUB)
        self.assertEqual(anon_url, "rtsp://192.168.1.64:554/Streaming/Channels/102")

    def test_build_rtsp_url_rejects_invalid_inputs(self):
        with self.assertRaises(ValueError):
            build_rtsp_url("not-an-ip", "admin", "secret")
        with self.assertRaises(ValueError):
            build_rtsp_url("192.168.1.64", "admin", "secret", port=70000)
        with self.assertRaises(ValueError):
            build_rtsp_url("192.168.1.64", "admin", "secret", stream="hd")

    def test_redact_rtsp_credentials_hides_password(self):
        raw = "rtsp://admin:SuperSecret@192.168.1.64:554/Streaming/Channels/102: 401 Unauthorized"
        redacted = redact_rtsp_credentials(raw)
        self.assertNotIn("SuperSecret", redacted)
        self.assertIn("rtsp://***@192.168.1.64:554", redacted)

    def test_classify_ffmpeg_error(self):
        self.assertEqual(classify_ffmpeg_error("401 Unauthorized"), ("rtsp_err_auth", True))
        self.assertEqual(classify_ffmpeg_error("404 Stream Not Found"), ("rtsp_err_not_found", False))
        self.assertEqual(classify_ffmpeg_error("Connection refused"), ("rtsp_err_connect", False))
        self.assertEqual(classify_ffmpeg_error("unknown error"), ("rtsp_err_generic", False))

    def test_extract_jpeg_frames_handles_garbage_and_partial_frames(self):
        frame1 = b"\xff\xd8\xff\xe0abc\xff\xd9"
        frame2 = b"\xff\xd8\xff\xe0def\xff\xd9"
        partial = b"\xff\xd8\xff\xe0incomplete"
        buf = bytearray(b"junk" + frame1 + frame2 + partial)
        frames = extract_jpeg_frames(buf)
        self.assertEqual(frames, [frame1, frame2])
        self.assertEqual(bytes(buf), partial)

    def test_build_ffmpeg_command_uses_tcp_mjpeg_pipe(self):
        cmd = build_ffmpeg_command("/usr/bin/ffmpeg", "rtsp://192.168.1.64:554/Streaming/Channels/102", STREAM_SUB)
        self.assertEqual(cmd[0], "/usr/bin/ffmpeg")
        self.assertIn("-rtsp_transport", cmd)
        self.assertIn("tcp", cmd)
        self.assertIn("mjpeg", cmd)
        self.assertEqual(cmd[-1], "-")

    def test_normalize_preview_devices_deduplicates_and_keeps_current(self):
        devices = [
            {"ip": "192.168.1.64", "model": "Cam A"},
            {"ip": "192.168.1.64", "model": "Duplicate"},
            {"ip": "bad-ip", "model": "Ignored"},
            {"ip": "192.168.1.65", "modelo": "Cam B"},
        ]
        normalized = normalize_preview_devices(devices, "192.168.1.73", "CurrentCam")
        self.assertEqual(
            normalized,
            [
                {"ip": "192.168.1.73", "model": "CurrentCam"},
                {"ip": "192.168.1.64", "model": "Cam A"},
                {"ip": "192.168.1.65", "model": "Cam B"},
            ],
        )

    def test_default_snapshot_filename_is_safe(self):
        name = default_snapshot_filename("192.168.1.73")
        self.assertTrue(name.startswith("snapshot_192_168_1_73_"))
        self.assertTrue(name.endswith(".jpg"))


@unittest.skipUnless(HAS_QT, "PyQt6 or PyQt5 is required for RTSP GUI tests")
class RtspDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.settings_dir = tempfile.TemporaryDirectory()
        QSettings.setDefaultFormat(SETTINGS_INI)
        QSettings.setPath(SETTINGS_INI, SETTINGS_USER, cls.settings_dir.name)
        cls.app = QApplication.instance() or QApplication([])

    @classmethod
    def tearDownClass(cls):
        cls.settings_dir.cleanup()

    def test_missing_ffmpeg_shows_install_hint(self):
        dlg = RtspPreviewDialog("192.168.1.64", model="DS-2CD2143", lang="en")
        try:
            with patch("rtsp_preview.find_ffmpeg", return_value=""):
                dlg.start_stream()
            self.assertIn("sudo apt install ffmpeg", dlg.video_label.text())
        finally:
            dlg.close()

    def test_stream_switch_restarts_with_main_stream_url(self):
        started_urls = []

        class FakeWorker:
            def __init__(self, ffmpeg_path, rtsp_url, stream=STREAM_SUB, connect_timeout=12.0):
                started_urls.append((rtsp_url, stream))
                self.running = False
                self.frame_ready = _DummySignal()
                self.stream_error = _DummySignal()
                self.stream_stopped = _DummySignal()

            def start(self):
                self.running = True

            def stop(self):
                self.running = False

            def isRunning(self):
                return self.running

            def wait(self, _ms=0):
                return True

            def blockSignals(self, _flag):
                pass

        dlg = RtspPreviewDialog("192.168.1.64", lang="en")
        try:
            dlg.txt_password.setText("secret")
            with patch("rtsp_preview.find_ffmpeg", return_value="/usr/bin/ffmpeg"), \
                    patch("rtsp_preview.RtspStreamThread", FakeWorker):
                dlg.start_stream()
                dlg.switch_stream(STREAM_MAIN)
                dlg.switch_stream(STREAM_SUB)
            self.assertEqual([s for _, s in started_urls], [STREAM_SUB, STREAM_MAIN, STREAM_SUB])
            self.assertTrue(started_urls[0][0].endswith("/Streaming/Channels/102"))
            self.assertTrue(started_urls[1][0].endswith("/Streaming/Channels/101"))
        finally:
            dlg.close()

    def test_first_frame_hides_credentials_bar_and_auth_error_reshows_it(self):
        dlg = RtspPreviewDialog("192.168.1.64", lang="es")
        try:
            dlg.show()
            self.assertTrue(dlg.cred_bar.isVisible())
            fmt = QImage.Format_RGB32 if hasattr(QImage, "Format_RGB32") else QImage.Format.Format_RGB32
            img = QImage(320, 180, fmt)
            dlg._on_frame(img)
            self.assertFalse(dlg.cred_bar.isVisible())
            self.assertIn("320×180", dlg.lbl_status.text())

            dlg._on_error("rtsp_err_auth", True)
            self.assertTrue(dlg.cred_bar.isVisible())

            # Stale frames/errors from a previous stream generation must be ignored
            stale_gen = dlg._stream_gen - 1
            dlg._on_frame(img, stale_gen)
            self.assertTrue(dlg.cred_bar.isVisible())
        finally:
            dlg.close()

    def test_main_window_opens_and_cleans_up_preview_dialog(self):
        win = SADPGui()
        devices = [
            {
                "ip": "192.168.1.64",
                "mac": "aa:bb:cc:dd:ee:ff",
                "nombre": "DS-2CD2143",
                "tipo": "141938",
                "serial": "DS-TEST-1",
                "estado": "Active",
                "puerto": "8000",
            },
            {
                "ip": "192.168.1.73",
                "mac": "aa:bb:cc:dd:ee:00",
                "nombre": "DS-2CD3056",
                "tipo": "147568",
                "serial": "DS-TEST-2",
                "estado": "Active",
                "puerto": "8000",
            },
        ]
        try:
            win.mostrar_dispositivos(devices)
            win.seleccionar_fila(0, 1)
            self.assertTrue(win.btn_preview.isEnabled())
            dlg = win.abrir_vista_previa()
            self.assertIsNotNone(dlg)
            self.assertIn(dlg, win._preview_dialogs)
            self.assertEqual(dlg.ip, "192.168.1.64")
            self.assertEqual(dlg.cmb_device.count(), 2)
        finally:
            win.close()
        self.assertEqual(win._preview_dialogs, [])

    def test_snapshot_saves_frame_and_shows_confirmation(self):
        dlg = RtspPreviewDialog("192.168.1.73", model="DS-2CD3056", lang="es")
        try:
            self.assertFalse(dlg.btn_snapshot.isEnabled())
            fmt = QImage.Format_RGB32 if hasattr(QImage, "Format_RGB32") else QImage.Format.Format_RGB32
            img = QImage(320, 180, fmt)
            img.fill(0xFF112233)
            dlg._on_frame(img)
            self.assertTrue(dlg.btn_snapshot.isEnabled())

            with tempfile.TemporaryDirectory() as folder:
                target_no_ext = os.path.join(folder, "mi_captura")
                with patch(
                    "rtsp_preview.QFileDialog.getSaveFileName",
                    return_value=(target_no_ext, "Imagen PNG (*.png)"),
                ):
                    saved = dlg.save_snapshot()
                self.assertTrue(saved.endswith(".png"))
                self.assertTrue(os.path.isfile(saved))
                self.assertGreater(os.path.getsize(saved), 0)
                self.assertIn("mi_captura.png", dlg.lbl_status.text())
        finally:
            dlg.close()

    def test_device_dropdown_switches_camera_and_reconnects(self):
        started = []

        class FakeWorker:
            def __init__(self, ffmpeg_path, rtsp_url, stream=STREAM_SUB, connect_timeout=12.0):
                started.append(rtsp_url)
                self.running = False
                self.frame_ready = _DummySignal()
                self.stream_error = _DummySignal()
                self.stream_stopped = _DummySignal()

            def start(self):
                self.running = True

            def stop(self):
                self.running = False

            def isRunning(self):
                return self.running

            def wait(self, _ms=0):
                return True

            def blockSignals(self, _flag):
                pass

        devices = [
            {"ip": "192.168.1.64", "model": "Cam 1"},
            {"ip": "192.168.1.73", "model": "Cam 2"},
        ]
        dlg = RtspPreviewDialog("192.168.1.64", model="Cam 1", lang="en", devices=devices)
        try:
            self.assertIn("combobox-popup: 0;", dlg.styleSheet())
            self.assertEqual(dlg.cmb_device.maxVisibleItems(), 10)
            many_devices = [{"ip": f"192.168.10.{i}", "model": f"Cam {i}"} for i in range(1, 35)]
            dlg.set_devices(many_devices)
            dlg.show()
            self.app.processEvents()
            dlg.cmb_device.showPopup()
            self.app.processEvents()
            view = dlg.cmb_device.view()
            popup = view.window()
            self.assertLessEqual(popup.height(), 320)
            self.assertLessEqual(popup.height() - view.height(), 16)
            self.assertGreater(view.verticalScrollBar().maximum(), 0)
            self.assertTrue(view.verticalScrollBar().isVisible())
            dlg.cmb_device.hidePopup()
            dlg.set_devices(devices)
            dlg.txt_password.setText("secret")
            with patch("rtsp_preview.find_ffmpeg", return_value="/usr/bin/ffmpeg"), \
                    patch("rtsp_preview.RtspStreamThread", FakeWorker):
                dlg.start_stream()
                dlg.cmb_device.setCurrentIndex(1)
            self.assertEqual(dlg.ip, "192.168.1.73")
            self.assertEqual(dlg.model, "Cam 2")
            self.assertIn("192.168.1.73", dlg.windowTitle())
            self.assertEqual(len(started), 2)
            self.assertIn("@192.168.1.64:554/", started[0])
            self.assertIn("@192.168.1.73:554/", started[1])
        finally:
            dlg.close()


class _DummySignal:
    def connect(self, _slot):
        pass
