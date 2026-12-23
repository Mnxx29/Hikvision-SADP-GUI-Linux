"""Qt compatibility layer supporting PyQt6 (Ubuntu 24.04+) and PyQt5 (Ubuntu 22.04)."""

try:
    from PyQt6.QtWidgets import (
        QAbstractItemView,
        QApplication,
        QCheckBox,
        QComboBox,
        QDialog,
        QFileDialog,
        QFrame,
        QHBoxLayout,
        QHeaderView,
        QLabel,
        QLineEdit,
        QListView,
        QMainWindow,
        QMenu,
        QMessageBox,
        QProgressBar,
        QPushButton,
        QScrollArea,
        QSizePolicy,
        QTableWidget,
        QTableWidgetItem,
        QToolButton,
        QVBoxLayout,
        QWidget,
    )
    from PyQt6.QtCore import QRect, QSettings, QThread, QTimer, Qt, pyqtSignal
    from PyQt6.QtGui import QAction, QActionGroup, QColor, QIcon, QImage, QKeySequence, QPainter, QPixmap, QShortcut

    QT_API = "PyQt6"
    ALIGN_CENTER = Qt.AlignmentFlag.AlignCenter
    KEEP_ASPECT_RATIO = Qt.AspectRatioMode.KeepAspectRatio
    SMOOTH_TRANSFORMATION = Qt.TransformationMode.SmoothTransformation
    SIZE_EXPANDING = QSizePolicy.Policy.Expanding
    SIZE_IGNORED = QSizePolicy.Policy.Ignored
    SCROLLBAR_AS_NEEDED = Qt.ScrollBarPolicy.ScrollBarAsNeeded
    MOUSE_LEFT_BUTTON = Qt.MouseButton.LeftButton
    ITEM_IS_EDITABLE = Qt.ItemFlag.ItemIsEditable
    ITEM_IS_USER_CHECKABLE = Qt.ItemFlag.ItemIsUserCheckable
    ITEM_IS_ENABLED = Qt.ItemFlag.ItemIsEnabled
    ITEM_IS_SELECTABLE = Qt.ItemFlag.ItemIsSelectable
    CHECK_CHECKED = Qt.CheckState.Checked
    CHECK_UNCHECKED = Qt.CheckState.Unchecked
    SORT_ASCENDING = Qt.SortOrder.AscendingOrder
    CUSTOM_CONTEXT_MENU = Qt.ContextMenuPolicy.CustomContextMenu
    SHORTCUT_WIDGET_CONTEXT = Qt.ShortcutContext.WidgetShortcut
    TOOLBUTTON_INSTANT_POPUP = QToolButton.ToolButtonPopupMode.InstantPopup
    HEADER_INTERACTIVE = QHeaderView.ResizeMode.Interactive
    HEADER_FIXED = QHeaderView.ResizeMode.Fixed
    SELECT_ROWS = QAbstractItemView.SelectionBehavior.SelectRows
    FRAME_STYLED_PANEL = QFrame.Shape.StyledPanel
    FRAME_NO_FRAME = QFrame.Shape.NoFrame
    FRAME_HLINE = QFrame.Shape.HLine
    FRAME_SUNKEN = QFrame.Shadow.Sunken
    ECHO_PASSWORD = QLineEdit.EchoMode.Password
    MSG_YES = QMessageBox.StandardButton.Yes
    MSG_NO = QMessageBox.StandardButton.No
    SETTINGS_INI = QSettings.Format.IniFormat
    SETTINGS_USER = QSettings.Scope.UserScope
except ImportError:
    from PyQt5.QtWidgets import (
        QAbstractItemView,
        QAction,
        QActionGroup,
        QApplication,
        QCheckBox,
        QComboBox,
        QDialog,
        QFileDialog,
        QFrame,
        QHBoxLayout,
        QHeaderView,
        QLabel,
        QLineEdit,
        QListView,
        QMainWindow,
        QMenu,
        QMessageBox,
        QProgressBar,
        QPushButton,
        QScrollArea,
        QShortcut,
        QSizePolicy,
        QTableWidget,
        QTableWidgetItem,
        QToolButton,
        QVBoxLayout,
        QWidget,
    )
    from PyQt5.QtCore import QRect, QSettings, QThread, QTimer, Qt, pyqtSignal
    from PyQt5.QtGui import QColor, QIcon, QImage, QKeySequence, QPainter, QPixmap

    QT_API = "PyQt5"
    ALIGN_CENTER = Qt.AlignCenter
    KEEP_ASPECT_RATIO = Qt.KeepAspectRatio
    SMOOTH_TRANSFORMATION = Qt.SmoothTransformation
    SIZE_EXPANDING = QSizePolicy.Expanding
    SIZE_IGNORED = QSizePolicy.Ignored
    SCROLLBAR_AS_NEEDED = Qt.ScrollBarAsNeeded
    MOUSE_LEFT_BUTTON = Qt.LeftButton
    ITEM_IS_EDITABLE = Qt.ItemIsEditable
    ITEM_IS_USER_CHECKABLE = Qt.ItemIsUserCheckable
    ITEM_IS_ENABLED = Qt.ItemIsEnabled
    ITEM_IS_SELECTABLE = Qt.ItemIsSelectable
    CHECK_CHECKED = Qt.Checked
    CHECK_UNCHECKED = Qt.Unchecked
    SORT_ASCENDING = Qt.AscendingOrder
    CUSTOM_CONTEXT_MENU = Qt.CustomContextMenu
    SHORTCUT_WIDGET_CONTEXT = Qt.WidgetShortcut
    TOOLBUTTON_INSTANT_POPUP = QToolButton.InstantPopup
    HEADER_INTERACTIVE = QHeaderView.Interactive
    HEADER_FIXED = QHeaderView.Fixed
    SELECT_ROWS = QAbstractItemView.SelectRows
    FRAME_STYLED_PANEL = QFrame.StyledPanel
    FRAME_NO_FRAME = QFrame.NoFrame
    FRAME_HLINE = QFrame.HLine
    FRAME_SUNKEN = QFrame.Sunken
    ECHO_PASSWORD = QLineEdit.Password
    MSG_YES = QMessageBox.Yes
    MSG_NO = QMessageBox.No
    SETTINGS_INI = QSettings.IniFormat
    SETTINGS_USER = QSettings.UserScope


def enum_value(value) -> int:
    """Return the integer value of a Qt enum across PyQt5 and PyQt6."""
    return int(value.value) if hasattr(value, "value") else int(value)
