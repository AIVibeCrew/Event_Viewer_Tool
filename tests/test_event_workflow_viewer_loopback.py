from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path


class _Signal:
    def __init__(self) -> None:
        self._callbacks = []

    def connect(self, callback) -> None:
        self._callbacks.append(callback)

    def emit(self, *args, **kwargs) -> None:
        for callback in list(self._callbacks):
            callback(*args, **kwargs)


class _SignalDescriptor:
    def __set_name__(self, owner, name) -> None:
        self._name = f"__signal_{name}"

    def __get__(self, instance, owner):
        if instance is None:
            return self
        signal = instance.__dict__.get(self._name)
        if signal is None:
            signal = _Signal()
            instance.__dict__[self._name] = signal
        return signal


def _signal_factory(*_args, **_kwargs):
    return _SignalDescriptor()


class _FakeQObject:
    def __init__(self, parent=None) -> None:
        self._parent = parent


class _FakeWidget(_FakeQObject):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._layout = None

    def setLayout(self, layout) -> None:
        self._layout = layout

    def setMinimumWidth(self, *_args) -> None:
        pass

    def setMinimumHeight(self, *_args) -> None:
        pass

    def setStyleSheet(self, *_args) -> None:
        pass

    def setContextMenuPolicy(self, *_args) -> None:
        pass

    def show(self) -> None:
        pass

    def hide(self) -> None:
        pass


class _FakeLayout:
    def __init__(self, *_args, **_kwargs) -> None:
        self.children = []

    def addWidget(self, widget, *_args) -> None:
        self.children.append(widget)

    def addLayout(self, layout, *_args) -> None:
        self.children.append(layout)

    def addStretch(self, *_args) -> None:
        pass

    def setContentsMargins(self, *_args) -> None:
        pass

    def setSpacing(self, *_args) -> None:
        pass

    def setSizeConstraint(self, *_args) -> None:
        pass


class _FakeMenuBar:
    def __init__(self) -> None:
        self.actions = []

    def addAction(self, label, callback) -> None:
        self.actions.append((label, callback))


class _FakeTabWidget(_FakeWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._tabs = []
        self._current_index = 0

    def addTab(self, widget, label) -> None:
        self._tabs.append((widget, label))

    def currentIndex(self) -> int:
        return self._current_index

    def setCurrentIndex(self, index: int) -> None:
        self._current_index = index

    def setStyleSheet(self, *_args) -> None:
        pass


class _FakeMainWindow(_FakeWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._menu_bar = _FakeMenuBar()
        self._central = None

    def setWindowTitle(self, *_args) -> None:
        pass

    def setGeometry(self, *_args) -> None:
        pass

    def setCentralWidget(self, widget) -> None:
        self._central = widget

    def menuBar(self):
        return self._menu_bar


class _FakeApplication:
    _clipboard_text = ""

    def __init__(self, *_args) -> None:
        pass

    @classmethod
    def clipboard(cls):
        class _Clipboard:
            def setText(self, text: str) -> None:
                _FakeApplication._clipboard_text = text

            def text(self) -> str:
                return _FakeApplication._clipboard_text

        return _Clipboard()

    def exec(self) -> int:
        return 0


class _FakeWebPage:
    def __init__(self) -> None:
        self.channel = None

    def setWebChannel(self, channel) -> None:
        self.channel = channel


class _FakeWebEngineView(_FakeWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._page = _FakeWebPage()

    def page(self):
        return self._page


class _FakeWebChannel:
    def __init__(self, *_args) -> None:
        self.registered = {}

    def registerObject(self, name, obj) -> None:
        self.registered[name] = obj


class _FakeThread(_FakeQObject):
    finished = _SignalDescriptor()

    def start(self) -> None:
        self.run()
        self.finished.emit()

    def run(self) -> None:
        pass

    def deleteLater(self) -> None:
        pass


class _FakeTimer:
    @staticmethod
    def singleShot(_ms: int, callback) -> None:
        callback()


class _FakeUrl:
    def __init__(self, *_args) -> None:
        pass


class _FakeQtNamespace:
    class ItemDataRole:
        UserRole = 32

    class SortOrder:
        AscendingOrder = 0

    class CaseSensitivity:
        CaseInsensitive = 0

    class ContextMenuPolicy:
        NoContextMenu = 0

    class ItemFlag:
        ItemIsEditable = 1

    class Orientation:
        Horizontal = 1
        Vertical = 2

    class SizeConstraint:
        SetFixedSize = 0


def _slot(*_args, **_kwargs):
    def decorator(func):
        return func
    return decorator


def _install_fake_pyqt() -> None:
    pyqt6 = types.ModuleType("PyQt6")
    qtcore = types.ModuleType("PyQt6.QtCore")
    qtgui = types.ModuleType("PyQt6.QtGui")
    qtwebchannel = types.ModuleType("PyQt6.QtWebChannel")
    qtwebengine = types.ModuleType("PyQt6.QtWebEngineWidgets")
    qtwidgets = types.ModuleType("PyQt6.QtWidgets")

    qtcore.QObject = _FakeQObject
    qtcore.Qt = _FakeQtNamespace
    qtcore.QThread = _FakeThread
    qtcore.QTimer = _FakeTimer
    qtcore.QUrl = _FakeUrl
    qtcore.pyqtSlot = _slot
    qtcore.pyqtSignal = _signal_factory

    qtgui.QBrush = type("QBrush", (), {})
    qtgui.QColor = type("QColor", (), {})
    qtgui.QCursor = type("QCursor", (), {})
    qtgui.QDesktopServices = type("QDesktopServices", (), {})
    qtgui.QKeySequence = type("QKeySequence", (), {"StandardKey": types.SimpleNamespace(Copy=1, Paste=2)})
    qtgui.QShortcut = type("QShortcut", (), {"__init__": lambda self, *_args, **_kwargs: None, "activated": _SignalDescriptor()})

    qtwebchannel.QWebChannel = _FakeWebChannel
    qtwebengine.QWebEngineView = _FakeWebEngineView

    widget_names = [
        "QAbstractItemView",
        "QCheckBox",
        "QComboBox",
        "QDialog",
        "QFileDialog",
        "QHBoxLayout",
        "QLabel",
        "QLayout",
        "QLineEdit",
        "QListWidget",
        "QListWidgetItem",
        "QMenu",
        "QMenuBar",
        "QPlainTextEdit",
        "QPushButton",
        "QSizePolicy",
        "QSplitter",
        "QTabBar",
        "QTableWidget",
        "QTableWidgetItem",
        "QTextBrowser",
        "QTextEdit",
        "QVBoxLayout",
        "QWidget",
        "QColorDialog",
        "QMessageBox",
        "QCompleter",
    ]
    for name in widget_names:
        setattr(qtwidgets, name, type(name, (_FakeWidget,), {}))
    qtwidgets.QApplication = _FakeApplication
    qtwidgets.QMainWindow = _FakeMainWindow
    qtwidgets.QWidget = _FakeWidget
    qtwidgets.QDialog = type("QDialog", (_FakeWidget,), {})
    qtwidgets.QHBoxLayout = type("QHBoxLayout", (_FakeLayout,), {})
    qtwidgets.QVBoxLayout = type("QVBoxLayout", (_FakeLayout,), {})
    qtwidgets.QSplitter = type("QSplitter", (_FakeWidget,), {"addWidget": lambda self, *_args: None, "setSizes": lambda self, *_args: None})
    qtwidgets.QTabWidget = _FakeTabWidget
    qtwidgets.QLabel = type("QLabel", (_FakeWidget,), {"__init__": lambda self, text="", parent=None: _FakeWidget.__init__(self, parent), "setText": lambda self, *_args: None})
    qtwidgets.QPushButton = type(
        "QPushButton",
        (_FakeWidget,),
        {"__init__": lambda self, *_args, **_kwargs: _FakeWidget.__init__(self), "clicked": _SignalDescriptor(), "setEnabled": lambda self, *_args: None},
    )

    sys.modules["PyQt6"] = pyqt6
    sys.modules["PyQt6.QtCore"] = qtcore
    sys.modules["PyQt6.QtGui"] = qtgui
    sys.modules["PyQt6.QtWebChannel"] = qtwebchannel
    sys.modules["PyQt6.QtWebEngineWidgets"] = qtwebengine
    sys.modules["PyQt6.QtWidgets"] = qtwidgets


def _install_fake_event_workflow_modules() -> None:
    root_pkg = types.ModuleType("Event_Workflow")
    root_pkg.__path__ = []
    sys.modules["Event_Workflow"] = root_pkg

    module_graph_pkg = types.ModuleType("Event_Workflow.module_graph")
    module_graph_pkg.__path__ = []
    topics_graph_pkg = types.ModuleType("Event_Workflow.topics_graph")
    topics_graph_pkg.__path__ = []
    settings_pkg = types.ModuleType("Event_Workflow.settings_widget")
    settings_pkg.__path__ = []
    topic_refactor_pkg = types.ModuleType("Event_Workflow.topic_refactor")
    topic_refactor_pkg.__path__ = []

    sys.modules["Event_Workflow.module_graph"] = module_graph_pkg
    sys.modules["Event_Workflow.topics_graph"] = topics_graph_pkg
    sys.modules["Event_Workflow.settings_widget"] = settings_pkg
    sys.modules["Event_Workflow.topic_refactor"] = topic_refactor_pkg

    def _fake_pane_factory(_qt, _repo_root):
        class _Pane(_FakeWidget):
            def __init__(self, bridge, parent=None) -> None:
                super().__init__(parent)
                self.bridge = bridge
                self.web_view = _FakeWebEngineView()
                self.delta_calls = []
                self.scan_data_calls = []
                self.render_count = 0
                self.metadata_calls = []
                self.menu_calls = []
                self.apply_delta_result = True

            def apply_delta(self, delta, scan_data):
                self.delta_calls.append((delta, scan_data))
                return self.apply_delta_result

            def set_scan_data(self, scan_data):
                self.scan_data_calls.append(scan_data)

            def render_current(self):
                self.render_count += 1

            def show_metadata(self, data):
                self.metadata_calls.append(data)

            def request_node_menu(self, data):
                self.menu_calls.append(data)

        return _Pane

    class _FakePipeline:
        def __init__(self) -> None:
            self.payload = {"module_graph": {"modules": {}}, "scan_state": {"mode": "cached"}}

        def reload_from_repository(self):
            return dict(self.payload)

    def _fake_settings_dialog_factory(_qt, _repo_root):
        class _SettingsDialog(_FakeWidget):
            scanFinished = _SignalDescriptor()

            def __init__(self, parent=None) -> None:
                super().__init__(parent)
                self.pipeline = _FakePipeline()
                self.current_scan_data = {}
                self.refresh_calls = []

            def _refresh_scan_status(self, scan_state, topic_health=None):
                self.refresh_calls.append((scan_state, topic_health))

            def show(self) -> None:
                pass

        return _SettingsDialog

    def _fake_rename_dialog_factory(_qt, _repo_root, _ew_dir):
        class _RenameDialog(_FakeWidget):
            renameApplied = _SignalDescriptor()

            def __init__(self, parent=None) -> None:
                super().__init__(parent)
                self.opened = []

            def open_for_topic(self, topic_expr=None):
                self.opened.append(topic_expr)

        return _RenameDialog

    module_graph_mod = types.ModuleType("Event_Workflow.module_graph.ui_modules_widget")
    module_graph_mod.create_modules_pane = _fake_pane_factory
    topics_graph_mod = types.ModuleType("Event_Workflow.topics_graph.ui_topics_widget")
    topics_graph_mod.create_topics_pane = _fake_pane_factory
    settings_dialog_mod = types.ModuleType("Event_Workflow.settings_widget.settings_dialog")
    settings_dialog_mod.create_settings_dialog = _fake_settings_dialog_factory
    rename_dialog_mod = types.ModuleType("Event_Workflow.topic_refactor.ui_rename_dialog")
    rename_dialog_mod.create_rename_dialog = _fake_rename_dialog_factory

    sys.modules["Event_Workflow.module_graph.ui_modules_widget"] = module_graph_mod
    sys.modules["Event_Workflow.topics_graph.ui_topics_widget"] = topics_graph_mod
    sys.modules["Event_Workflow.settings_widget.settings_dialog"] = settings_dialog_mod
    sys.modules["Event_Workflow.topic_refactor.ui_rename_dialog"] = rename_dialog_mod


def _load_viewer_module():
    _install_fake_pyqt()
    _install_fake_event_workflow_modules()
    module_path = Path(__file__).resolve().parents[3] / "tools" / "user_interface_tool" / "Event_Workflow_Viewer.py"
    spec = importlib.util.spec_from_file_location("test_event_workflow_viewer_module", module_path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def test_main_window_keeps_settings_dialog_scan_data_in_sync() -> None:
    viewer = _load_viewer_module()

    window = viewer.MainWindow()
    scan_data = {"delta": {"mode": "incremental"}, "module_graph": {"modules": {"client.app": {}}}}
    window._topics_pane.apply_delta_result = False
    window._modules_pane.apply_delta_result = False

    window._apply_scan_data(scan_data)

    assert window._settings_dlg.current_scan_data == scan_data
    assert window._topics_pane.scan_data_calls[-1] == scan_data
    assert window._modules_pane.scan_data_calls[-1] == scan_data
    assert window._topics_pane.render_count >= 1
    assert window._modules_pane.render_count >= 1


def test_bridge_loopback_routes_topic_actions_to_active_components() -> None:
    viewer = _load_viewer_module()

    window = viewer.MainWindow()
    bridge = window._bridge

    bridge.nodeClicked('{"topic_key":"Topics.File.Open"}')
    bridge.nodeContextRequested('{"topic_key":"Topics.File.Open"}')
    bridge.topicRenameRequested('{"topic_key":"Topics.File.Open"}')

    assert window._topics_pane.metadata_calls[-1]["topic_key"] == "Topics.File.Open"
    assert window._topics_pane.menu_calls[-1]["topic_key"] == "Topics.File.Open"
    assert window._rename_dlg.opened[-1] == "Topics.File.Open"
