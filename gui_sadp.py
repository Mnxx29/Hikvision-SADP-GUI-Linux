import sys
import subprocess
import csv
import tempfile
import xml.etree.ElementTree as ET
import webbrowser
import ipaddress
import os
import shutil
import threading
from xml.sax.saxutils import escape
from qt_compat import (
    CHECK_CHECKED,
    CHECK_UNCHECKED,
    CUSTOM_CONTEXT_MENU,
    ECHO_PASSWORD,
    FRAME_HLINE,
    FRAME_NO_FRAME,
    FRAME_STYLED_PANEL,
    FRAME_SUNKEN,
    HEADER_FIXED,
    HEADER_INTERACTIVE,
    ITEM_IS_EDITABLE,
    ITEM_IS_ENABLED,
    ITEM_IS_SELECTABLE,
    ITEM_IS_USER_CHECKABLE,
    MSG_NO,
    MSG_YES,
    SELECT_ROWS,
    SHORTCUT_WIDGET_CONTEXT,
    SORT_ASCENDING,
    TOOLBUTTON_INSTANT_POPUP,
    QAction,
    QActionGroup,
    QApplication,
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QIcon,
    QKeySequence,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSettings,
    QShortcut,
    QTableWidget,
    QTableWidgetItem,
    QThread,
    QTimer,
    QToolButton,
    QVBoxLayout,
    QWidget,
    Qt,
    enum_value,
    pyqtSignal,
)

from i18n import t, translate_device_type, traducir_tipo_dispositivo
from rtsp_preview import RtspPreviewDialog
from sadp_operations import (CSV_FIELDS, normalize_mac, parse_update_response,
                             parse_command_response, validate_network_settings)


class SortableItem(QTableWidgetItem):
    """QTableWidgetItem que soporta clave de ordenación personalizada."""
    def __init__(self, text: str, sort_key=None):
        super().__init__(text)
        self.setFlags(self.flags() & ~ITEM_IS_EDITABLE)
        self.sort_key = sort_key if sort_key is not None else text

    def __lt__(self, other):
        try:
            # Comparar por la clave de ordenación si existe
            return self.sort_key < other.sort_key
        except Exception:
            return super().__lt__(other)


def obtener_binario_path() -> str:
    """Busca el ejecutable SADP en el PATH y en rutas conocidas del sistema."""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    for candidate in (
        os.path.join(script_dir, 'sadp-linux-amd64'),
        '/opt/hikvision-sadp/sadp-linux-amd64',
        os.path.expanduser('~/.local/bin/sadp/sadp-linux-amd64'),
    ):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return shutil.which('sadp-linux-amd64') or shutil.which('sadp') or ""


class ModifyThread(QThread):
    """Thread para enviar la orden de modificación de red por SADP sin congelar la GUI"""
    result = pyqtSignal(bool, str)
    
    def __init__(self, binario_path: str, current_ip: str, mac: str, password: str, 
                  new_ip: str, mask: str, gateway: str, port: str, dhcp: bool, lang='en'):
        super().__init__()
        self.binario_path = binario_path
        self.current_ip = current_ip if current_ip else "0.0.0.0"
        self.mac = mac
        self.password = password
        self.new_ip = new_ip
        self.mask = mask if mask else "255.255.255.0"
        self.gateway = gateway
        self.port = str(port) if port else "8000"
        self.dhcp = "true" if dhcp else "false"
        self.lang = lang

    def run(self):
        try:
            cmd = [
                self.binario_path,
                "send",
                self.current_ip,
                "update",
                "--mac", self.mac,
                "--password", escape(self.password),
                "--ip", self.new_ip,
                "--mask", self.mask,
                "--gateway", self.gateway,
                "--port", self.port,
                f"--dhcp={self.dhcp}", "--timeout", "10s"
            ]
            
            resultado = subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)
            output = (resultado.stdout + "\n" + resultado.stderr).strip()
            
            # An uncertain result must not automatically resend a state-changing command.
            success, key = parse_update_response(output, resultado.returncode, self.mac)
            self.result.emit(success, t(key, lang=self.lang))
        except subprocess.TimeoutExpired:
            self.result.emit(False, t('command_no_response', lang=self.lang))
        except Exception:
            self.result.emit(False, t('command_failed', lang=self.lang))
        finally:
            self.password = ''


class UnbindThread(QThread):
    """Thread para desvincular el dispositivo de Hik-Connect/Ezviz sin congelar la GUI"""
    result = pyqtSignal(bool, str)
    
    def __init__(self, binario_path: str, current_ip: str, mac: str, password: str, lang='en'):
        super().__init__()
        self.binario_path = binario_path
        self.current_ip = current_ip if current_ip else "0.0.0.0"
        self.mac = mac
        self.password = password
        self.lang = lang

    def run(self):
        try:
            cmd = [
                self.binario_path,
                "send",
                self.current_ip,
                "ezvizunbind",
                "--mac", self.mac,
                "--password", escape(self.password), "--timeout", "10s"
            ]
            resultado = subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)
            output = (resultado.stdout + "\n" + resultado.stderr).strip()
            
            success, key = parse_command_response(output, resultado.returncode, 'ezvizunbind', self.mac)
            self.result.emit(success, t('unbind_success_msg' if success else key, lang=self.lang))
        except subprocess.TimeoutExpired:
            self.result.emit(False, t('command_no_response', lang=self.lang))
        except Exception:
            self.result.emit(False, t('command_failed', lang=self.lang))
        finally:
            self.password = ''


class ScanThread(QThread):
    """Scan without privileges; a successful empty scan is a normal result."""
    error = pyqtSignal(str)
    devices = pyqtSignal(list)
    device_found = pyqtSignal(dict)

    def __init__(self, lang='en'):
        super().__init__()
        self.lang = lang
        self._stop_event = threading.Event()

    def cancel(self):
        self._stop_event.set()
        self.requestInterruption()

    def _on_device(self, device):
        if not self._stop_event.is_set():
            self.device_found.emit(device)

    def run(self):
        try:
            from sadp_discover import discover
            try:
                devices = discover(
                    timeout=12,
                    debug=False,
                    on_device=self._on_device,
                    stop_event=self._stop_event,
                )
            except Exception as native_error:
                if self._stop_event.is_set():
                    return
                print(f'[SADP] Native discovery failed: {native_error}; trying the helper')
                devices = self._fallback()
            if self._stop_event.is_set():
                return
            self.devices.emit(devices)
        except Exception as error:
            if self._stop_event.is_set():
                return
            print(f'[SADP] Discovery failed: {error}')
            self.error.emit(t('scan_error', lang=self.lang))
        # QThread emits its own finished signal after run actually returns.

    def _fallback(self):
        binary = obtener_binario_path()
        if not binary:
            raise RuntimeError('SADP helper not installed')
        from sadp_discover import parse_response
        with tempfile.TemporaryDirectory(prefix='sadp-discovery-') as directory:
            output = os.path.join(directory, 'devices.xml')
            # The helper mixes progress logs into stdout; use its XML output file.
            subprocess.run([binary, 'discover:sadp', '--xml', '--output', output,
                            '--timeout', '10s'], capture_output=True, text=True,
                           timeout=15, check=True)
            root = ET.parse(output).getroot()
            if root.tag != 'SADPDeviceList':
                raise ValueError('Unexpected helper discovery output')
            devices = []
            # XMLName on the pinned helper's Device struct serializes each
            # child as ProbeMatch, despite the list field's Device tag.
            for node in root:
                if node.tag not in ('ProbeMatch', 'Device'):
                    continue
                node.tag = 'ProbeMatch'
                device = parse_response(ET.tostring(node), ('0.0.0.0', 37020))
                if device:
                    devices.append(device)
            return devices


APP_ID = "sadp-gui"
APP_NAME = "SADP for Linux"


def configure_application(app):
    """Match the desktop entry before Qt creates a native window (Wayland/X11)."""
    app.setApplicationName(APP_ID)
    app.setApplicationDisplayName(APP_NAME)
    app.setDesktopFileName(APP_ID)
    script_dir = os.path.dirname(os.path.abspath(__file__))
    for path in (os.path.join(script_dir, "hikvision-sadp.png"),
                 os.path.join(script_dir, "assets", "hikvision-sadp.png"),
                 "/usr/share/pixmaps/hikvision-sadp.png"):
        if os.path.isfile(path):
            app.setWindowIcon(QIcon(path))
            break


class SADPGui(QMainWindow):
    def __init__(self, auto_scan: bool = False):
        super().__init__()
        configure_application(QApplication.instance())
        self.setGeometry(100, 100, 1120, 700)
        self.setMinimumSize(960, 600)
        self.scan_thread = None
        self._operation_busy = False
        self._preview_dialogs = []
        self.settings = QSettings("sadp", "sadp-gui-v2")

        self.setWindowIcon(QApplication.windowIcon())

        # Cargar idioma preferido (inglés por defecto desde la raíz)
        self.current_lang = str(self.settings.value("appLanguage", "en"))
        if self.current_lang not in ("en", "es"):
            self.current_lang = "en"
        
        # A compact utility workspace with the camera icon's charcoal/red palette.
        self.setStyleSheet("""
            QMainWindow { background: #F4F6F8; }
            QLabel, QCheckBox, QLineEdit, QPushButton, QToolButton, QMenu, QTableWidget {
                font-family: 'Inter', 'Ubuntu', 'Segoe UI', sans-serif;
                font-size: 12px; color: #243342;
            }
            QLabel#BrandTitle { font-size: 20px; font-weight: bold; color: #18222D; }
            QLabel#BrandSubtitle { font-size: 11px; color: #657484; }
            QLabel#DeviceCount { background: #E8EDF1; border-radius: 8px; padding: 9px 12px; }
            QLabel#ScanStatus { color: #657484; padding: 2px 0; }
            QLineEdit {
                background: white; border: 1px solid #CED6DE; border-radius: 6px;
                padding: 7px 9px; selection-background-color: #FBE8EB;
                selection-color: #922E38;
            }
            QLineEdit:focus { border-color: #C83B46; }
            QLineEdit:disabled { background: #EDF0F3; color: #87929F; border-color: #E1E6EB; }
            QCheckBox { spacing: 6px; }
            QPushButton { border-radius: 6px; padding: 8px 14px; }
            QPushButton.btn-primary { background: #C83B46; color: white; border: 1px solid #C83B46; font-weight: bold; }
            QPushButton.btn-primary:hover { background: #B1313D; border-color: #B1313D; }
            QPushButton.btn-primary:pressed { background: #922E38; }
            QPushButton.btn-primary:disabled { background: #E8C6CA; color: #FAF3F4; border-color: #E8C6CA; }
            QPushButton.btn-outline, QToolButton {
                background: white; border: 1px solid #CED6DE; border-radius: 6px;
            }
            QPushButton.btn-outline:hover, QToolButton:hover { background: #EAF0F4; border-color: #A8B5C1; }
            QPushButton.btn-outline:pressed { background: #DFE6ED; }
            QPushButton.btn-outline:disabled { color: #A7B1BC; border-color: #E1E6EB; }
            QToolButton { font-size: 22px; padding: 0; }
            QToolButton::menu-indicator { image: none; width: 0; }
            QMenu { background: white; border: 1px solid #CED6DE; padding: 6px; }
            QMenu::item { padding: 8px 26px; border-radius: 4px; }
            QMenu::item:selected { background: #FBE8EB; color: #922E38; }
            QMenu::indicator { width: 14px; height: 14px; }
            QTableWidget {
                background: white; alternate-background-color: #F7F9FB;
                border: 1px solid #DCE3E9; border-radius: 6px;
                gridline-color: #EDF1F4; color: #243342;
            }
            QHeaderView::section {
                background: #243342; color: #F5F7FA; font-weight: bold;
                font-size: 11px; padding: 9px 6px; border: none;
                border-right: 1px solid #344554;
            }
            QTableWidget::item { padding: 3px; }
            QTableWidget::item:selected { background: #FBE8EB; color: #922E38; }
            QProgressBar { border: none; border-radius: 3px; background: #E5EAF0; max-height: 5px; }
            QProgressBar::chunk { background: #C83B46; border-radius: 3px; }
            QMessageBox, QDialog { background: #F4F6F8; color: #243342; }
            QMessageBox QLabel, QDialog QLabel { color: #18222D; background: transparent; }
            QMessageBox QPushButton, QDialog QPushButton {
                background: white; color: #243342;
                border: 1px solid #CED6DE; border-radius: 6px;
                padding: 6px 16px; min-width: 72px;
            }
            QMessageBox QPushButton:hover, QDialog QPushButton:hover {
                background: #EAF0F4; border-color: #A8B5C1;
            }
            QMessageBox QPushButton:pressed, QDialog QPushButton:pressed {
                background: #DFE6ED;
            }
        """)

        # Main Layout Horizontal (Lado Izquierdo = Tabla, Lado Derecho = Parámetros de Red)
        self.main_widget = QWidget()
        self.setCentralWidget(self.main_widget)
        self.main_h_layout = QHBoxLayout(self.main_widget)
        self.main_h_layout.setContentsMargins(15, 15, 15, 15)
        self.main_h_layout.setSpacing(15)

        # ==========================================
        # --- COLUMNA IZQUIERDA (Dashboard + Tabla) ---
        # ==========================================
        self.left_widget = QWidget()
        self.left_layout = QVBoxLayout(self.left_widget)
        self.left_layout.setContentsMargins(0, 0, 0, 0)
        self.left_layout.setSpacing(10)

        # Brand and quiet preferences are separate from device actions.
        self.brand_layout = QHBoxLayout()
        self.brand_layout.setSpacing(12)
        self.brand_icon = QLabel()
        self.brand_icon.setPixmap(self.windowIcon().pixmap(44, 44))
        self.brand_icon.setFixedSize(44, 44)
        self.brand_layout.addWidget(self.brand_icon)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(2)
        self.lbl_brand = QLabel(APP_NAME)
        self.lbl_brand.setObjectName("BrandTitle")
        self.lbl_subtitle = QLabel()
        self.lbl_subtitle.setObjectName("BrandSubtitle")
        brand_text.addWidget(self.lbl_brand)
        brand_text.addWidget(self.lbl_subtitle)
        self.brand_layout.addLayout(brand_text)
        self.brand_layout.addStretch()
        self.lbl_count = QLabel()
        self.lbl_count.setObjectName("DeviceCount")
        self.brand_layout.addWidget(self.lbl_count)

        self.btn_settings = QToolButton()
        self.btn_settings.setText("⋯")
        self.btn_settings.setFixedSize(36, 36)
        self.btn_settings.setPopupMode(TOOLBUTTON_INSTANT_POPUP)
        self.settings_menu = QMenu(self)
        self.language_menu = self.settings_menu.addMenu("")
        self.language_menu.setMinimumWidth(180)
        self.language_group = QActionGroup(self)
        self.language_actions = {}
        for code, label in (("en", "English"), ("es", "Español")):
            action = QAction(label, self)
            action.setCheckable(True)
            action.setData(code)
            self.language_group.addAction(action)
            self.language_menu.addAction(action)
            action.triggered.connect(lambda checked, lang=code: self.cambiar_idioma(lang))
            self.language_actions[code] = action
        self.btn_settings.setMenu(self.settings_menu)
        self.brand_layout.addWidget(self.btn_settings)
        self.left_layout.addLayout(self.brand_layout)

        self.top_layout = QHBoxLayout()
        self.top_layout.setSpacing(8)
        self.btn_scan = QPushButton()
        self.btn_scan.setProperty("class", "btn-primary")
        self.btn_scan.setMinimumHeight(36)
        self.btn_scan.clicked.connect(self.ejecutar_escaneo)
        self.top_layout.addWidget(self.btn_scan)

        self.txt_filter = QLineEdit()
        self.txt_filter.setMinimumWidth(90)
        self.txt_filter.setMaximumWidth(320)
        self.txt_filter.setMinimumHeight(22)
        self.txt_filter.setClearButtonEnabled(True)
        self.txt_filter.textChanged.connect(self.filtrar_tabla)
        self.top_layout.addWidget(self.txt_filter, 1)
        self.top_layout.addStretch()

        self.btn_preview = QPushButton()
        self.btn_preview.setProperty("class", "btn-outline")
        self.btn_preview.setMinimumHeight(36)
        self.btn_preview.setEnabled(False)
        self.btn_preview.clicked.connect(lambda _checked=False: self.abrir_vista_previa())
        self.top_layout.addWidget(self.btn_preview)

        self.btn_export = QPushButton()
        self.btn_export.setProperty("class", "btn-outline")
        self.btn_export.setMinimumHeight(36)
        self.btn_export.setEnabled(False)
        self.btn_export.clicked.connect(self.exportar_csv)
        self.top_layout.addWidget(self.btn_export)

        self.btn_unbind = QPushButton()
        self.btn_unbind.setProperty("class", "btn-outline")
        self.btn_unbind.setMinimumHeight(36)
        self.btn_unbind.setEnabled(False)
        self.btn_unbind.clicked.connect(self.desvincular_dispositivo)
        self.top_layout.addWidget(self.btn_unbind)

        self.btn_toggle_panel = QPushButton()
        self.btn_toggle_panel.setProperty("class", "btn-outline")
        self.btn_toggle_panel.setMinimumHeight(36)
        self.btn_toggle_panel.clicked.connect(self.toggle_panel)
        self.top_layout.addWidget(self.btn_toggle_panel)
        self.left_layout.addLayout(self.top_layout)

        # 2. Barra de progreso
        self.progress_bar = QProgressBar()
        self.progress_bar.setMaximum(0)  # Modo indeterminado
        self.progress_bar.setVisible(False)
        self.left_layout.addWidget(self.progress_bar)

        # 3. Etiqueta de estado
        self.status_label = QLabel()
        self.status_label.setObjectName("ScanStatus")
        self.left_layout.addWidget(self.status_label)

        # 4. Tabla de dispositivos (8 columnas)
        self.tabla = QTableWidget()
        self.tabla.setColumnCount(8)
        self.tabla.setAlternatingRowColors(True)
        self.tabla.setWordWrap(False)
        self.tabla.verticalHeader().setDefaultSectionSize(33)
        
        header = self.tabla.horizontalHeader()
        header.setSectionResizeMode(HEADER_INTERACTIVE)
        header.setStretchLastSection(True)
        for column, width in enumerate((35, 140, 148, 160, 160, 100, 80, 210)):
            self.tabla.setColumnWidth(column, width)
        header.setSectionResizeMode(0, HEADER_FIXED)
        self.tabla.setColumnWidth(0, 35)
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(True)
        
        self.tabla.setSelectionBehavior(SELECT_ROWS)
        self.tabla.setContextMenuPolicy(CUSTOM_CONTEXT_MENU)
        self.tabla.customContextMenuRequested.connect(self.mostrar_menu_tabla)
        self.tabla.cellClicked.connect(self.seleccionar_fila)
        self.tabla.cellDoubleClicked.connect(self.doble_clic_celda)
        self.tabla.cellChanged.connect(self.modelo_celda_cambiada)
        
        # Restaurar estado del encabezado si existe
        try:
            state = self.settings.value("headerStateV4")
            if state is not None:
                header.restoreState(state)
        except Exception:
            pass

        # Older saved headers used Stretch, which compressed addresses when the
        # network panel opened. Keep wider saved widths/order and readable minima.
        header.setSectionResizeMode(HEADER_INTERACTIVE)
        header.setSectionResizeMode(0, HEADER_FIXED)
        self.tabla.setColumnWidth(0, 35)
        header.setStretchLastSection(True)
        for column, width in enumerate((35, 140, 148, 160, 160, 100, 80, 210)):
            if header.sectionSize(column) < width:
                header.resizeSection(column, width)

        # Restaurar columna/orden de ordenación
        try:
            sort_col = self.settings.value("sortColumnV4")
            sort_order = self.settings.value("sortOrderV4")
            if sort_col is not None:
                sort_col = int(sort_col)
                sort_order = int(sort_order) if sort_order is not None else enum_value(SORT_ASCENDING)
                self.tabla.sortItems(sort_col, Qt.SortOrder(sort_order))
        except Exception:
            pass

        header.sectionMoved.connect(self.save_header_state)
        header.sectionResized.connect(self.save_header_state)
        header.sortIndicatorChanged.connect(self.save_sort_indicator)
        self.tabla.setSortingEnabled(True)
        self.left_layout.addWidget(self.tabla)

        # ==========================================
        # --- COLUMNA DERECHA (Panel Modificar - Desplegable) ---
        # ==========================================
        self.panel_modificar = QFrame()
        self.panel_modificar.setFrameShape(FRAME_STYLED_PANEL)
        self.panel_modificar.setObjectName("PanelModificar")
        self.panel_modificar.setStyleSheet("""
            #PanelModificar {
                background-color: #F9FAFB;
                border-left: 1px solid #E5E7EB;
                border-radius: 4px;
            }
        """)
        
        self.right_layout = QVBoxLayout(self.panel_modificar)
        self.right_layout.setContentsMargins(10, 10, 10, 10)
        self.right_layout.setSpacing(10)

        # Cabecera del Panel (Título + Botón Cerrar)
        panel_header = QHBoxLayout()
        self.lbl_panel_title = QLabel()
        self.lbl_panel_title.setStyleSheet("font-weight: bold; font-size: 13px; color: #111827;")
        panel_header.addWidget(self.lbl_panel_title)
        
        panel_header.addStretch()
        
        btn_close_panel = QPushButton("✕")
        btn_close_panel.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                border: none;
                font-size: 14px;
                color: #9CA3AF;
                font-weight: bold;
            }
            QPushButton:hover {
                color: #EF4444;
            }
        """)
        btn_close_panel.clicked.connect(self.panel_modificar.hide)
        btn_close_panel.clicked.connect(lambda: self.btn_toggle_panel.setText(self.t("modify_network")))
        panel_header.addWidget(btn_close_panel)
        
        self.right_layout.addLayout(panel_header)

        # Scroll Area para que todos los campos entren cómodamente
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(FRAME_NO_FRAME)
        scroll_area.setStyleSheet("background-color: transparent;")
        
        scroll_widget = QWidget()
        scroll_widget.setStyleSheet("background-color: transparent;")
        self.scroll_layout = QVBoxLayout(scroll_widget)
        self.scroll_layout.setContentsMargins(0, 5, 0, 5)
        self.scroll_layout.setSpacing(10)

        # Checkboxes (DHCP / Hik-Connect)
        self.chk_dhcp = QCheckBox()
        self.chk_dhcp.setEnabled(False)
        self.chk_dhcp.stateChanged.connect(self.toggle_dhcp_fields)
        self.scroll_layout.addWidget(self.chk_dhcp)
        
        self.chk_hik = QCheckBox()
        self.chk_hik.setEnabled(False)
        self.scroll_layout.addWidget(self.chk_hik)

        # Campos de texto individuales
        self.lbl_model = QLabel()
        self.scroll_layout.addWidget(self.lbl_model)
        self.txt_model = QLineEdit()
        self.txt_model.setEnabled(False)
        self.txt_model.textChanged.connect(self.guardar_modelo_panel)
        self.scroll_layout.addWidget(self.txt_model)

        self.lbl_serial = QLabel()
        self.scroll_layout.addWidget(self.lbl_serial)
        self.txt_serial = QLineEdit()
        self.txt_serial.setReadOnly(True)
        self.scroll_layout.addWidget(self.txt_serial)

        self.lbl_ip = QLabel()
        self.scroll_layout.addWidget(self.lbl_ip)
        self.txt_ip = QLineEdit()
        self.txt_ip.setEnabled(False)
        self.scroll_layout.addWidget(self.txt_ip)

        self.lbl_port = QLabel()
        self.scroll_layout.addWidget(self.lbl_port)
        self.txt_port = QLineEdit()
        self.txt_port.setEnabled(False)
        self.scroll_layout.addWidget(self.txt_port)

        self.lbl_sdk_port = QLabel()
        self.scroll_layout.addWidget(self.lbl_sdk_port)
        self.txt_sdk_port = QLineEdit()
        self.txt_sdk_port.setEnabled(False)
        self.scroll_layout.addWidget(self.txt_sdk_port)

        self.lbl_subnet = QLabel()
        self.scroll_layout.addWidget(self.lbl_subnet)
        self.txt_subnet = QLineEdit()
        self.txt_subnet.setEnabled(False)
        self.scroll_layout.addWidget(self.txt_subnet)

        self.lbl_gateway = QLabel()
        self.scroll_layout.addWidget(self.lbl_gateway)
        self.txt_gateway = QLineEdit()
        self.txt_gateway.setEnabled(False)
        self.scroll_layout.addWidget(self.txt_gateway)

        self.lbl_ipv6 = QLabel()
        self.scroll_layout.addWidget(self.lbl_ipv6)
        self.txt_ipv6 = QLineEdit()
        self.txt_ipv6.setEnabled(False)
        self.scroll_layout.addWidget(self.txt_ipv6)

        self.lbl_ipv6_gw = QLabel()
        self.scroll_layout.addWidget(self.lbl_ipv6_gw)
        self.txt_ipv6_gw = QLineEdit()
        self.txt_ipv6_gw.setEnabled(False)
        self.scroll_layout.addWidget(self.txt_ipv6_gw)

        self.lbl_ipv6_prefix = QLabel()
        self.scroll_layout.addWidget(self.lbl_ipv6_prefix)
        self.txt_ipv6_prefix = QLineEdit()
        self.txt_ipv6_prefix.setEnabled(False)
        self.scroll_layout.addWidget(self.txt_ipv6_prefix)

        self.lbl_http_port = QLabel()
        self.scroll_layout.addWidget(self.lbl_http_port)
        self.txt_http_port = QLineEdit()
        self.txt_http_port.setEnabled(False)
        self.scroll_layout.addWidget(self.txt_http_port)

        # Línea divisoria para verificación de seguridad
        linea = QFrame()
        linea.setFrameShape(FRAME_HLINE)
        linea.setFrameShadow(FRAME_SUNKEN)
        linea.setStyleSheet("color: #E5E7EB;")
        self.scroll_layout.addWidget(linea)

        # Sección de Seguridad
        self.lbl_sec = QLabel()
        self.lbl_sec.setStyleSheet("font-weight: bold; color: #4B5563; margin-top: 5px;")
        self.scroll_layout.addWidget(self.lbl_sec)

        self.lbl_password = QLabel()
        self.scroll_layout.addWidget(self.lbl_password)
        self.txt_password = QLineEdit()
        self.txt_password.setEchoMode(ECHO_PASSWORD)
        self.txt_password.setEnabled(False)
        self.scroll_layout.addWidget(self.txt_password)

        # Botón Modificar
        self.btn_modify = QPushButton()
        self.btn_modify.setProperty("class", "btn-primary")
        self.btn_modify.setMinimumHeight(35)
        self.btn_modify.setEnabled(False)
        self.btn_modify.clicked.connect(self.ejecutar_modificacion)
        self.scroll_layout.addWidget(self.btn_modify)

        # Forgot Password Link
        self.lbl_forgot = QLabel()
        self.lbl_forgot.setOpenExternalLinks(False)
        self.lbl_forgot.linkActivated.connect(self.recuperar_contrasena)
        self.lbl_forgot.setStyleSheet("margin-top: 5px;")
        self.scroll_layout.addWidget(self.lbl_forgot)

        scroll_area.setWidget(scroll_widget)
        self.right_layout.addWidget(scroll_area)

        # Agregar ambas columnas al layout horizontal
        self.main_h_layout.addWidget(self.left_widget, stretch=7)
        self.main_h_layout.addWidget(self.panel_modificar, stretch=3)

        # Ocultar panel lateral por defecto (requerido por el usuario)
        self.panel_modificar.hide()

        # Dispositivos en caché
        self.dispositivos = []

        # Inicializar todos los textos en el idioma configurado (inglés por defecto)
        self.retranslate_ui()

        # Atajos de teclado para flujo rápido en terreno
        self.shortcut_scan_f5 = QShortcut(QKeySequence("F5"), self)
        self.shortcut_scan_f5.activated.connect(self.ejecutar_escaneo)
        self.shortcut_scan_ctrl_r = QShortcut(QKeySequence("Ctrl+R"), self)
        self.shortcut_scan_ctrl_r.activated.connect(self.ejecutar_escaneo)
        self.shortcut_filter = QShortcut(QKeySequence("Ctrl+F"), self)
        self.shortcut_filter.activated.connect(self._focus_filter)
        self.shortcut_copy_cell = QShortcut(QKeySequence("Ctrl+C"), self.tabla)
        self.shortcut_copy_cell.setContext(SHORTCUT_WIDGET_CONTEXT)
        self.shortcut_copy_cell.activated.connect(self.copiar_celda_actual)

        if auto_scan:
            QTimer.singleShot(0, self.ejecutar_escaneo)

    def t(self, key: str, **kwargs) -> str:
        """Helper para obtener texto traducido en el idioma activo"""
        return t(key, lang=self.current_lang, **kwargs)

    def cambiar_idioma(self, new_lang: str):
        """Cambia el idioma de la aplicación y refresca la UI inmediatamente"""
        if new_lang in self.language_actions and new_lang != self.current_lang:
            self.current_lang = new_lang
            self.settings.setValue("appLanguage", new_lang)
            self.retranslate_ui()
            for dialog in list(self._preview_dialogs):
                dialog.current_lang = new_lang
                dialog.retranslate_ui()

    def retranslate_ui(self):
        """Aplica las traducciones dinámicamente a todos los componentes de la interfaz"""
        self.setWindowTitle(self.t("app_title"))
        self.lbl_subtitle.setText(self.t("brand_subtitle"))
        self.btn_settings.setToolTip(self.t("settings"))
        self.btn_settings.setAccessibleName(self.t("settings"))
        self.language_menu.setTitle(self.t("language"))
        self.language_actions[self.current_lang].setChecked(True)
        self.lbl_count.setText(f"{self.t('total_devices')} <b style='color:#C83B46; font-size:16px;'>{len(self.dispositivos)}</b>")
        self.btn_preview.setText(self.t("preview"))
        self.btn_preview.setToolTip(self.t("preview_tooltip"))
        self.btn_unbind.setText(self.t("unbind"))
        self.btn_export.setText(self.t("export"))
        self.btn_scan.setText(self.t("refresh"))
        self.txt_filter.setPlaceholderText(self.t("filter"))

        if self.panel_modificar.isVisible():
            self.btn_toggle_panel.setText(self.t("hide_panel"))
        else:
            self.btn_toggle_panel.setText(self.t("modify_network"))

        if not self.scan_thread or not self.scan_thread.isRunning():
            if self.dispositivos:
                self.status_label.setText(self.t("found_devices", count=len(self.dispositivos)))
            else:
                self.status_label.setText(self.t("press_refresh"))

        # Encabezados de tabla
        headers = [
            self.t("col_select"),
            self.t("col_ip"),
            self.t("col_mac"),
            self.t("col_model"),
            self.t("col_type"),
            self.t("col_status"),
            self.t("col_port"),
            self.t("col_version")
        ]
        self.tabla.setHorizontalHeaderLabels(headers)

        # Actualizar columna de tipo en las filas cargadas
        self.tabla.blockSignals(True)
        for r in range(self.tabla.rowCount()):
            mac_item = self.tabla.item(r, 2)
            if mac_item:
                mac = mac_item.text().strip()
                for d in self.dispositivos:
                    if d.get('mac') == mac:
                        type_str = translate_device_type(d.get('tipo', ''), d.get('serial', ''), lang=self.current_lang)
                        self.tabla.setItem(r, 4, SortableItem(type_str, sort_key=type_str))
                        break
        self.tabla.blockSignals(False)

        # Panel lateral
        self.lbl_panel_title.setText(self.t("panel_title"))
        self.chk_dhcp.setText(self.t("enable_dhcp"))
        self.chk_hik.setText(self.t("enable_hik"))
        self.lbl_model.setText(self.t("field_model"))
        self.txt_model.setPlaceholderText(self.t("placeholder_model"))
        self.txt_model.setToolTip(self.t("tooltip_model"))
        self.lbl_serial.setText(self.t("field_serial"))
        self.txt_serial.setToolTip(self.t("tooltip_serial"))
        self.lbl_ip.setText(self.t("field_ip"))
        self.lbl_port.setText(self.t("field_port"))
        self.lbl_sdk_port.setText(self.t("field_sdk_port"))
        self.lbl_subnet.setText(self.t("field_subnet"))
        self.lbl_gateway.setText(self.t("field_gateway"))
        self.lbl_ipv6.setText(self.t("field_ipv6"))
        self.lbl_ipv6_gw.setText(self.t("field_ipv6_gw"))
        self.lbl_ipv6_prefix.setText(self.t("field_ipv6_prefix"))
        self.lbl_http_port.setText(self.t("field_http_port"))
        for widget in (self.chk_hik, self.txt_ipv6, self.txt_ipv6_gw,
                       self.txt_ipv6_prefix, self.txt_http_port):
            widget.setEnabled(False)
            widget.setToolTip(self.t('feature_pending'))
        self.txt_port.setReadOnly(True)
        self.txt_port.setToolTip(self.t('port_readonly'))
        self.lbl_sec.setText(self.t("sec_verification"))
        self.lbl_password.setText(self.t("admin_password"))
        self.txt_password.setPlaceholderText(self.t("enter_password"))
        self.btn_modify.setText(self.t("modify"))
        self.lbl_forgot.setText(f'<a href="#forgot" style="color: #C83B46; text-decoration: none; font-weight: 500;">{self.t("forgot_password")}</a>')
        for button in (self.btn_scan, self.btn_preview, self.btn_export, self.btn_unbind, self.btn_toggle_panel):
            button.setMinimumWidth(button.sizeHint().width())
        self.top_layout.invalidate()
        self.top_layout.activate()

    def toggle_panel(self):
        """Muestra u oculta el panel lateral de modificación de red"""
        if self.panel_modificar.isVisible():
            self.panel_modificar.hide()
            self.btn_toggle_panel.setText(self.t("modify_network"))
        else:
            self.panel_modificar.show()
            self.btn_toggle_panel.setText(self.t("hide_panel"))

    def toggle_dhcp_fields(self, state):
        """Habilita o deshabilita los campos de IP si DHCP está activo"""
        is_dhcp = (enum_value(state) == enum_value(CHECK_CHECKED))
        # Si DHCP está activado, los campos de IP se autodefinen por la red, por ende se desactivan
        self.txt_ip.setDisabled(is_dhcp)
        self.txt_subnet.setDisabled(is_dhcp)
        self.txt_gateway.setDisabled(is_dhcp)

    def ejecutar_escaneo(self):
        """Inicia el escaneo en un thread aparte"""
        if self._operation_busy:
            return
        if self.scan_thread and self.scan_thread.isRunning():
            QMessageBox.warning(self, self.t("scan_in_progress_title"), self.t("scan_in_progress_msg"))
            return
        
        self.tabla.setRowCount(0)
        self.dispositivos = []
        self.selected_device_mac = ''
        self.selected_device_ip = ''
        self.btn_scan.setEnabled(False)
        self.btn_preview.setEnabled(False)
        self.btn_export.setEnabled(False)
        self.btn_unbind.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.status_label.setText(self.t("scanning"))
        self.lbl_count.setText(f"{self.t('total_devices')} <b style='color:#C83B46; font-size:16px;'>0</b>")
        
        # Limpiar formulario
        self.txt_model.clear()
        self.txt_serial.clear()
        self.txt_ip.clear()
        self.txt_port.clear()
        self.txt_sdk_port.clear()
        self.txt_subnet.clear()
        self.txt_gateway.clear()
        self.txt_ipv6.clear()
        self.txt_ipv6_gw.clear()
        self.txt_ipv6_prefix.clear()
        self.txt_http_port.clear()
        self.txt_password.clear()
        self.chk_dhcp.setChecked(False)
        self.chk_hik.setChecked(False)
        
        # Deshabilitar controles del panel
        self.txt_model.setEnabled(False)
        self.txt_ip.setEnabled(False)
        self.txt_port.setEnabled(False)
        self.txt_sdk_port.setEnabled(False)
        self.txt_subnet.setEnabled(False)
        self.txt_gateway.setEnabled(False)
        self.txt_http_port.setEnabled(False)
        self.txt_ipv6.setEnabled(False)
        self.txt_ipv6_gw.setEnabled(False)
        self.txt_ipv6_prefix.setEnabled(False)
        self.chk_dhcp.setEnabled(False)
        self.chk_hik.setEnabled(False)
        self.txt_password.setEnabled(False)
        self.btn_modify.setEnabled(False)
        
        self.scan_thread = ScanThread(self.current_lang)
        self.scan_thread.device_found.connect(lambda device: self.mostrar_dispositivos([device]))
        self.scan_thread.devices.connect(self.mostrar_dispositivos)
        self.scan_thread.error.connect(self.mostrar_error)
        self.scan_thread.finished.connect(self.escaneo_finalizado)
        self.scan_thread.start()

    def mostrar_dispositivos(self, dispositivos):
        """Agrega respuestas nuevas sin esperar el fin del escaneo ni repetir MACs."""
        conocidas = {normalize_mac(disp.get('mac', '')) for disp in self.dispositivos}
        nuevos = []
        for disp in dispositivos:
            mac = normalize_mac(disp.get('mac', ''))
            if mac and mac not in conocidas:
                conocidas.add(mac)
                self.dispositivos.append(disp)
                nuevos.append(disp)
        self.lbl_count.setText(f"{self.t('total_devices')} <b style='color:#C83B46; font-size:16px;'>{len(self.dispositivos)}</b>")
        
        if not nuevos:
            if not self.dispositivos:
                self.status_label.setText(self.t("no_devices"))
            return
        
        # Desactivar señales y ordenación mientras se insertan filas
        self.tabla.blockSignals(True)
        self.tabla.setSortingEnabled(False)
        for disp in nuevos:
            row_position = self.tabla.rowCount()
            self.tabla.insertRow(row_position)
            
            # Checkbox en la columna 0 (SADP original style)
            chk_item = QTableWidgetItem()
            chk_item.setFlags(ITEM_IS_USER_CHECKABLE | ITEM_IS_ENABLED | ITEM_IS_SELECTABLE)
            chk_item.setCheckState(CHECK_UNCHECKED)
            self.tabla.setItem(row_position, 0, chk_item)

            # IP (columna 1)
            ip_text = disp.get('ip', '')
            try:
                ip_key = tuple(int(x) for x in ip_text.split('.') if x != '')
            except Exception:
                ip_key = ip_text
            self.tabla.setItem(row_position, 1, SortableItem(ip_text, sort_key=ip_key))

            # MAC (columna 2)
            mac_text = disp.get('mac', '')
            mac_key = mac_text.replace(':', '').replace('-', '').lower()
            self.tabla.setItem(row_position, 2, SortableItem(mac_text, sort_key=mac_key))

            # Modelo (columna 3) - Nombre de modelo del equipo (ej. DS-9664NI-I8)
            default_modelo = disp.get('nombre') or disp.get('tipo') or ''
            modelo_guardado = self.settings.value(f"modelo/{mac_text.upper()}", default_modelo)
            disp['modelo'] = str(modelo_guardado) if modelo_guardado is not None else default_modelo
            modelo_item = SortableItem(disp['modelo'], sort_key=disp['modelo'])
            modelo_item.setFlags(modelo_item.flags() | ITEM_IS_EDITABLE)
            self.tabla.setItem(row_position, 3, modelo_item)

            # Tipo de Dispositivo (columna 4)
            tipo_raw = disp.get('tipo', '')
            serial_raw = disp.get('serial', '')
            tipo_text = translate_device_type(tipo_raw, serial_raw, lang=self.current_lang)
            self.tabla.setItem(row_position, 4, SortableItem(tipo_text, sort_key=tipo_text))

            # Estado (columna 5)
            estado_text = disp.get('estado', '')
            self.tabla.setItem(row_position, 5, SortableItem(estado_text, sort_key=estado_text))

            # Puerto (columna 6)
            puerto_text = disp.get('puerto', '')
            try:
                puerto_key = int(puerto_text)
            except Exception:
                puerto_key = puerto_text
            self.tabla.setItem(row_position, 6, SortableItem(puerto_text, sort_key=puerto_key))

            # Version (columna 7)
            version_text = disp.get('version', '')
            self.tabla.setItem(row_position, 7, SortableItem(version_text, sort_key=version_text))
        
        # Volver a activar señales y ordenación después de insertar todas las filas
        self.tabla.blockSignals(False)
        self.tabla.setSortingEnabled(True)
        self.filtrar_tabla(self.txt_filter.text())
        self.status_label.setText(self.t("found_devices", count=len(self.dispositivos)))
        if self._preview_dialogs:
            preview_devices = self._obtener_dispositivos_preview()
            for dialog in list(self._preview_dialogs):
                dialog.set_devices(preview_devices)

    def save_header_state(self, *args):
        try:
            header = self.tabla.horizontalHeader()
            state = header.saveState()
            self.settings.setValue("headerStateV4", state)
        except Exception:
            pass

    def save_sort_indicator(self, index: int, order: Qt.SortOrder):
        try:
            self.settings.setValue("sortColumnV4", int(index))
            self.settings.setValue("sortOrderV4", enum_value(order))
        except Exception:
            pass

    def _stop_background_threads(self):
        """Cancela y detiene hilos activos para cerrar de inmediato sin errores de Qt."""
        for name in ('scan_thread', 'modify_thread', 'unbind_thread'):
            thread = getattr(self, name, None)
            if thread is None:
                continue
            try:
                thread.blockSignals(True)
            except Exception:
                pass
            if hasattr(thread, 'cancel'):
                try:
                    thread.cancel()
                except Exception:
                    pass
            try:
                thread.requestInterruption()
            except Exception:
                pass
            if thread.isRunning():
                if not thread.wait(300):
                    thread.terminate()
                    thread.wait(200)
            setattr(self, name, None)

    def closeEvent(self, event):
        # Cerrar de inmediato sin preguntar confirmación aunque haya un escaneo activo
        self.hide()
        for dialog in list(self._preview_dialogs):
            try:
                dialog.close()
            except Exception:
                pass
        self._preview_dialogs.clear()
        try:
            self.save_header_state()
        except Exception:
            pass
        self._stop_background_threads()
        event.accept()
        super().closeEvent(event)

    def modelo_celda_cambiada(self, row, column):
        """Guardar modelo cuando se edita directamente la celda de la columna Modelo (col 3)"""
        if column != 3:
            return
        mac_item = self.tabla.item(row, 2)
        modelo_item = self.tabla.item(row, 3)
        if mac_item and modelo_item:
            mac = mac_item.text().strip()
            nuevo_modelo = modelo_item.text().strip()
            if mac:
                self.settings.setValue(f"modelo/{mac.upper()}", nuevo_modelo)
                if getattr(self, 'selected_device_mac', '').upper() == mac.upper():
                    self.txt_model.blockSignals(True)
                    self.txt_model.setText(nuevo_modelo)
                    self.txt_model.blockSignals(False)

    def guardar_modelo_panel(self, nuevo_modelo):
        """Guardar modelo cuando se edita el campo 'Modelo' en el panel lateral"""
        mac = getattr(self, 'selected_device_mac', '').strip()
        if not mac:
            return
        
        self.settings.setValue(f"modelo/{mac.upper()}", nuevo_modelo.strip())
        
        # Actualizar celda en la tabla
        self.tabla.blockSignals(True)
        for r in range(self.tabla.rowCount()):
            mac_item = self.tabla.item(r, 2)
            if mac_item and mac_item.text().strip().upper() == mac.upper():
                modelo_item = self.tabla.item(r, 3)
                if modelo_item:
                    modelo_item.setText(nuevo_modelo)
                break
        self.tabla.blockSignals(False)

    def mostrar_error(self, mensaje):
        """Muestra un error"""
        QMessageBox.critical(self, self.t("scan_error"), f"{mensaje}")
        self.status_label.setText(self.t("scan_error"))

    def escaneo_finalizado(self):
        """Llamado cuando el escaneo termina"""
        self.btn_scan.setEnabled(True)
        if self.dispositivos:
            self.btn_export.setEnabled(True)
            self.btn_unbind.setEnabled(True)
        self.progress_bar.setVisible(False)

    def seleccionar_fila(self, row, column):
        """Selecciona una fila, marca su checkbox y rellena el panel lateral con datos de red reales"""
        self.tabla.blockSignals(True)
        try:
            for r in range(self.tabla.rowCount()):
                item = self.tabla.item(r, 0)
                if item:
                    item.setCheckState(CHECK_UNCHECKED)
            curr_item = self.tabla.item(row, 0)
            if curr_item:
                curr_item.setCheckState(CHECK_CHECKED)
        finally:
            self.tabla.blockSignals(False)

        # Cargar datos desde la fila seleccionada
        ip = self.tabla.item(row, 1).text() if self.tabla.item(row, 1) else ""
        mac = self.tabla.item(row, 2).text() if self.tabla.item(row, 2) else ""
        modelo = self.tabla.item(row, 3).text() if self.tabla.item(row, 3) else ""
        puerto = self.tabla.item(row, 6).text() if self.tabla.item(row, 6) else "8000"

        # Guardar MAC e IP seleccionadas autoritativas
        self.selected_device_mac = mac
        self.selected_device_ip = ip

        # Buscar registro detallado en la caché de dispositivos
        disp_data = None
        for disp in self.dispositivos:
            if mac and disp.get('mac') == mac:
                disp_data = disp
                break

        serial = disp_data.get('serial', '') if disp_data else ""

        # Poblar formulario lateral
        self.txt_model.blockSignals(True)
        self.txt_model.setText(modelo)
        self.txt_model.blockSignals(False)
        self.txt_serial.setText(serial)
        self.txt_ip.setText(ip)
        
        if disp_data:
            self.txt_port.setText(disp_data.get('puerto', puerto))
            self.txt_sdk_port.setText(disp_data.get('puerto', puerto if puerto else "8000"))
            self.txt_subnet.setText(disp_data.get('subnet', "255.255.255.0"))
            self.txt_gateway.setText(disp_data.get('gateway', ""))
            self.txt_http_port.setText(disp_data.get('http_port', "80"))
            self.chk_dhcp.setChecked(disp_data.get('dhcp', '').lower() == 'true')
        else:
            self.txt_port.setText(puerto)
            self.txt_sdk_port.setText("8000")
            self.txt_subnet.setText("255.255.255.0")
            parts = ip.split('.')
            if len(parts) == 4:
                self.txt_gateway.setText(f"{parts[0]}.{parts[1]}.{parts[2]}.1")
            else:
                self.txt_gateway.setText("")
            self.txt_http_port.setText("80")
            self.chk_dhcp.setChecked(False)

        self.txt_ipv6.setText("")
        self.txt_ipv6_gw.setText("")
        self.txt_ipv6_prefix.setText("64")
        self.txt_password.clear()
        
        # Habilitar controles del formulario
        self.txt_model.setEnabled(True)
        
        # Habilitar controles del formulario
        self.txt_ip.setEnabled(True)
        self.txt_port.setEnabled(True)
        self.txt_sdk_port.setEnabled(True)
        self.txt_subnet.setEnabled(True)
        self.txt_gateway.setEnabled(True)
        self.txt_http_port.setEnabled(False)
        self.txt_ipv6.setEnabled(False)
        self.txt_ipv6_gw.setEnabled(False)
        self.txt_ipv6_prefix.setEnabled(False)
        self.chk_dhcp.setEnabled(True)
        self.chk_hik.setEnabled(False)
        self.txt_password.setEnabled(True)
        self.btn_modify.setEnabled(True)
        self.btn_unbind.setEnabled(True)
        self.btn_preview.setEnabled(self._es_ipv4_valida(ip))
        self.toggle_dhcp_fields(enum_value(self.chk_dhcp.checkState()))

    def _focus_filter(self):
        """Enfoca la barra de filtro para búsqueda rápida con Ctrl+F."""
        self.txt_filter.setFocus()
        self.txt_filter.selectAll()

    def _copiar_al_portapapeles(self, valor: str):
        """Copia texto al portapapeles y muestra confirmación breve en la barra de estado."""
        valor = (valor or "").strip()
        if not valor:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(valor)
        self.status_label.setText(self.t("copied_value", value=valor))

    def _datos_fila(self, row: int) -> dict:
        """Obtiene IP, MAC, modelo y serial de una fila de la tabla."""
        ip = self.tabla.item(row, 1).text().strip() if self.tabla.item(row, 1) else ""
        mac = self.tabla.item(row, 2).text().strip() if self.tabla.item(row, 2) else ""
        modelo = self.tabla.item(row, 3).text().strip() if self.tabla.item(row, 3) else ""
        serial = ""
        mac_norm = normalize_mac(mac)
        for disp in self.dispositivos:
            if mac_norm and normalize_mac(disp.get('mac', '')) == mac_norm:
                serial = (disp.get('serial') or '').strip()
                break
        return {'ip': ip, 'mac': mac, 'modelo': modelo, 'serial': serial}

    def _build_row_context_menu(self, row: int) -> QMenu:
        """Construye el menú contextual de clic derecho para una fila de dispositivo."""
        datos = self._datos_fila(row)
        menu = QMenu(self)

        act_ip = menu.addAction(self.t("ctx_copy_ip"))
        act_ip.setEnabled(bool(datos['ip']))
        act_ip.triggered.connect(lambda _checked=False: self._copiar_al_portapapeles(datos['ip']))

        act_mac = menu.addAction(self.t("ctx_copy_mac"))
        act_mac.setEnabled(bool(datos['mac']))
        act_mac.triggered.connect(lambda _checked=False: self._copiar_al_portapapeles(datos['mac']))

        act_serial = menu.addAction(self.t("ctx_copy_serial"))
        act_serial.setEnabled(bool(datos['serial']))
        act_serial.triggered.connect(lambda _checked=False: self._copiar_al_portapapeles(datos['serial']))

        act_model = menu.addAction(self.t("ctx_copy_model"))
        act_model.setEnabled(bool(datos['modelo']))
        act_model.triggered.connect(lambda _checked=False: self._copiar_al_portapapeles(datos['modelo']))

        resumen = " | ".join(v for v in (datos['ip'], datos['mac'], datos['modelo'], datos['serial']) if v)
        act_row = menu.addAction(self.t("ctx_copy_row"))
        act_row.setEnabled(bool(resumen))
        act_row.triggered.connect(lambda _checked=False: self._copiar_al_portapapeles(resumen))

        menu.addSeparator()

        ip_valida = self._es_ipv4_valida(datos['ip'])
        act_preview = menu.addAction(self.t("ctx_rtsp_preview"))
        act_preview.setEnabled(ip_valida)
        act_preview.triggered.connect(
            lambda _checked=False: self.abrir_vista_previa(datos['ip'], datos['modelo'])
        )

        act_open = menu.addAction(self.t("ctx_open_browser"))
        act_open.setEnabled(ip_valida)
        act_open.triggered.connect(lambda _checked=False: self._abrir_ip_en_navegador(datos['ip']))

        return menu

    def mostrar_menu_tabla(self, pos):
        """Muestra el menú contextual al hacer clic derecho sobre un dispositivo."""
        index = self.tabla.indexAt(pos)
        if not index.isValid():
            return
        row = index.row()
        self.tabla.selectRow(row)
        self.seleccionar_fila(row, index.column())
        menu = self._build_row_context_menu(row)
        menu.exec(self.tabla.viewport().mapToGlobal(pos))

    def copiar_celda_actual(self):
        """Copia el contenido de la celda activa (o la IP si está en la columna de selección)."""
        row = self.tabla.currentRow()
        if row < 0:
            return
        col = self.tabla.currentColumn()
        target_col = 1 if col <= 0 else col
        item = self.tabla.item(row, target_col)
        if item and item.text().strip():
            self._copiar_al_portapapeles(item.text().strip())

    def _es_ipv4_valida(self, ip: str) -> bool:
        if not ip:
            return False
        try:
            ipaddress.IPv4Address(ip.strip())
            return True
        except ipaddress.AddressValueError:
            return False

    def _obtener_dispositivos_preview(self) -> list:
        """Devuelve la lista actual de dispositivos visibles/descubiertos para el selector de vista previa."""
        items = []
        for row in range(self.tabla.rowCount()):
            ip_item = self.tabla.item(row, 1)
            model_item = self.tabla.item(row, 3)
            ip_val = ip_item.text().strip() if ip_item else ""
            if self._es_ipv4_valida(ip_val):
                items.append({
                    "ip": ip_val,
                    "model": model_item.text().strip() if model_item else "",
                })
        return items

    def abrir_vista_previa(self, ip: str = "", model: str = ""):
        """Abre una ventana simple de vista previa RTSP con cambio entre Sub y Main stream."""
        target_ip = (ip or getattr(self, 'selected_device_ip', '')).strip()
        if not target_ip:
            QMessageBox.warning(self, self.t("select_device_title"), self.t("select_device_msg"))
            return
        if not self._es_ipv4_valida(target_ip):
            QMessageBox.warning(self, self.t("invalid_ip_title"), self.t("invalid_ip_msg"))
            return

        target_model = (model or self.txt_model.text()).strip()
        initial_password = (
            self.txt_password.text()
            if target_ip == getattr(self, 'selected_device_ip', '').strip()
            else ""
        )

        dialog = RtspPreviewDialog(
            ip=target_ip,
            model=target_model,
            initial_password=initial_password,
            lang=self.current_lang,
            devices=self._obtener_dispositivos_preview(),
            parent=self,
        )
        self._preview_dialogs.append(dialog)
        dialog.finished.connect(
            lambda _code, d=dialog: self._preview_dialogs.remove(d) if d in self._preview_dialogs else None
        )
        dialog.show()
        return dialog

    def _abrir_ip_en_navegador(self, ip: str):
        """Abre una dirección IPv4 válida en el navegador predeterminado."""
        try:
            ipaddress.IPv4Address(ip)
        except ipaddress.AddressValueError:
            return
        url = f"http://{ip}"
        webbrowser.open(url)
        self.status_label.setText(self.t("opening_browser", url=url))

    def doble_clic_celda(self, row, column):
        """Maneja el doble clic en la IP (columna 1) para abrir en el navegador"""
        if column == 1:
            item_ip = self.tabla.item(row, column)
            if item_ip:
                self._abrir_ip_en_navegador(item_ip.text())

    def filtrar_tabla(self, texto):
        """Filtra en tiempo real los dispositivos mostrados según el texto de búsqueda"""
        texto = texto.lower().strip()
        for row in range(self.tabla.rowCount()):
            mostrar_fila = False
            if not texto:
                mostrar_fila = True
            else:
                for col in range(1, self.tabla.columnCount()):
                    item = self.tabla.item(row, col)
                    if item and texto in item.text().lower():
                        mostrar_fila = True
                        break
            self.tabla.setRowHidden(row, not mostrar_fila)

    def ejecutar_modificacion(self):
        """Ejecuta el cambio de parámetros de red vía tramas SADP UDP multicast/broadcast"""
        if self._operation_busy or (self.scan_thread and self.scan_thread.isRunning()):
            return
        mac = getattr(self, 'selected_device_mac', '').strip()
        current_ip = getattr(self, 'selected_device_ip', '').strip()
        new_ip = self.txt_ip.text().strip()
        subnet = self.txt_subnet.text().strip()
        gateway = self.txt_gateway.text().strip()
        port = self.txt_sdk_port.text().strip() or self.txt_port.text().strip() or "8000"
        dhcp = self.chk_dhcp.isChecked()
        password = self.txt_password.text()

        if not mac:
            QMessageBox.warning(self, self.t("select_device_title"), self.t("select_device_msg"))
            return

        if not password:
            QMessageBox.warning(self, self.t("password_req_title"), self.t("password_req_msg"))
            return

        invalid = validate_network_settings(new_ip, subnet, gateway, port, dhcp)
        if invalid:
            QMessageBox.warning(self, self.t('invalid_parameters_title'), self.t(invalid))
            return
        if not normalize_mac(mac):
            QMessageBox.warning(self, self.t('invalid_parameters_title'), self.t('invalid_mac_msg'))
            return

        binario_path = obtener_binario_path()
        if not binario_path:
            QMessageBox.critical(self, self.t("binary_not_found_title"), self.t("binary_not_found_msg"))
            return

        self.btn_modify.setEnabled(False)
        self._set_operation_busy(True)
        self.progress_bar.setVisible(True)
        self.status_label.setText(self.t("sending_changes", mac=mac, new_ip=new_ip))

        self.modify_thread = ModifyThread(
            binario_path=binario_path,
            current_ip=current_ip,
            mac=mac,
            password=password,
            new_ip=new_ip,
            mask=subnet,
            gateway=gateway,
            port=port,
            dhcp=dhcp,
            lang=self.current_lang
        )
        self.modify_thread.result.connect(self._modificacion_finalizada)
        self.modify_thread.start()

    def _modificacion_finalizada(self, exito: bool, mensaje: str):
        self._set_operation_busy(False)
        self.btn_modify.setEnabled(True)
        self.progress_bar.setVisible(False)
        self.txt_password.clear()
        
        if exito:
            dhcp_status = self.t("enabled") if self.chk_dhcp.isChecked() else self.t("disabled")
            QMessageBox.information(
                self,
                self.t("modify_success_title"),
                self.t("modify_success_msg", 
                       ip=self.txt_ip.text(), 
                       subnet=self.txt_subnet.text(), 
                       gateway=self.txt_gateway.text(), 
                       dhcp=dhcp_status)
            )
            self.status_label.setText(self.t("modify_success_title"))
            self.ejecutar_escaneo()
        else:
            QMessageBox.critical(self, self.t("modify_error_title"), mensaje)
            self.status_label.setText(self.t("modify_error_title"))

    def desvincular_dispositivo(self):
        """Desvincula el dispositivo de la cuenta Hik-Connect/Ezviz usando la contraseña admin"""
        if self._operation_busy or (self.scan_thread and self.scan_thread.isRunning()):
            return
        mac = getattr(self, 'selected_device_mac', '').strip()
        current_ip = getattr(self, 'selected_device_ip', '').strip()
        password = self.txt_password.text()

        if not mac:
            QMessageBox.warning(self, self.t("select_device_title"), self.t("select_device_msg"))
            return

        if not normalize_mac(mac):
            QMessageBox.warning(self, self.t('invalid_parameters_title'), self.t('invalid_mac_msg'))
            return

        if not password:
            QMessageBox.warning(self, self.t("password_req_title"), self.t("password_unbind_req_msg"))
            return

        confirmacion = QMessageBox.question(
            self,
            self.t("confirm_unbind_title"),
            self.t("confirm_unbind_msg", mac=mac),
            MSG_YES | MSG_NO
        )
        if confirmacion != MSG_YES:
            return

        binario_path = obtener_binario_path()
        if not binario_path:
            QMessageBox.critical(self, self.t("binary_not_found_title"), self.t("binary_not_found_msg"))
            return

        self.btn_unbind.setEnabled(False)
        self._set_operation_busy(True)
        self.progress_bar.setVisible(True)
        self.status_label.setText(self.t("unbinding_device", mac=mac))

        self.unbind_thread = UnbindThread(
            binario_path=binario_path,
            current_ip=current_ip,
            mac=mac,
            password=password,
            lang=self.current_lang
        )
        self.unbind_thread.result.connect(self._desvinculacion_finalizada)
        self.unbind_thread.start()

    def _desvinculacion_finalizada(self, exito: bool, mensaje: str):
        self._set_operation_busy(False)
        self.btn_unbind.setEnabled(True)
        self.progress_bar.setVisible(False)
        self.txt_password.clear()
        
        if exito:
            QMessageBox.information(self, self.t("unbind_success_title"), mensaje)
            self.status_label.setText(self.t("unbind_success_title"))
        else:
            QMessageBox.critical(self, self.t("unbind_error_title"), mensaje)
            self.status_label.setText(self.t("unbind_error_title"))

    def _set_operation_busy(self, busy):
        self._operation_busy = busy
        self.panel_modificar.setEnabled(not busy)
        self.tabla.setEnabled(not busy)
        self.btn_scan.setEnabled(not busy)
        self.btn_preview.setEnabled(
            (not busy) and self._es_ipv4_valida(getattr(self, 'selected_device_ip', ''))
        )
        self.btn_modify.setEnabled(not busy)
        self.btn_unbind.setEnabled(not busy)

    def recuperar_contrasena(self, link=None):
        """Explica el flujo local offline para recuperar contraseña"""
        QMessageBox.information(
            self,
            self.t("forgot_password_title"),
            self.t("forgot_password_msg")
        )

    def exportar_csv(self):
        """Exporta los dispositivos a un archivo CSV"""
        if not self.dispositivos:
            QMessageBox.warning(self, self.t("no_data_title"), self.t("no_data_msg"))
            return
        
        try:
            filename, _ = QFileDialog.getSaveFileName(
                self,
                self.t("export_dialog_title"),
                "hikvision_devices.csv",
                self.t("csv_filter")
            )
            if not filename:
                return

            fieldnames = CSV_FIELDS

            rows_to_write = []
            for disp in self.dispositivos:
                row = dict(disp)
                mac_raw = row.get('mac', '')
                default_mod = row.get('nombre') or row.get('tipo') or ''
                mod_val = self.settings.value(f"modelo/{mac_raw.upper()}", default_mod)
                row['modelo'] = str(mod_val) if mod_val is not None else default_mod
                # Traducir el tipo para que sea legible en el CSV
                tipo_raw = row.get('tipo', '')
                serial_raw = row.get('serial', '')
                row['tipo'] = translate_device_type(tipo_raw, serial_raw, lang=self.current_lang)
                rows_to_write.append(row)

            with open(filename, 'w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
                writer.writeheader()
                writer.writerows(rows_to_write)
            
            QMessageBox.information(
                self, 
                self.t("export_success_title"), 
                self.t("export_success_msg", count=len(rows_to_write), filename=filename)
            )
            self.status_label.setText(self.t("exported", filename=os.path.basename(filename)))
        except Exception as e:
            QMessageBox.critical(self, self.t("export_error_title"), self.t("export_error_msg", error=str(e)))



if __name__ == "__main__":
    app = QApplication(sys.argv)
    configure_application(app)
    ventana = SADPGui(auto_scan=True)
    ventana.show()
    sys.exit(app.exec())
