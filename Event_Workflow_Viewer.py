#!/usr/bin/env python3
"""Event_Workflow_Viewer.py – entry point for the Event Workflow Viewer GUI.

Assembles the Qt bindings namespace and launches the main window.

Contains:
  [Cache helpers] – safe JSON I/O + file-hash-based cache invalidation.
  [Scan pipeline] – TopicScanner, RuntimeLogAnalyzer, ModuleScanner orchestration.
  [create_gui_runner] – Bridge, MainWindow, and run_gui factory.

Run directly:
    python tools/user_interface_tool/Event_Workflow_Viewer.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from PyQt6.QtCore import QObject, Qt, QTimer, QUrl, pyqtSlot
from PyQt6.QtGui import QBrush, QColor, QCursor, QDesktopServices, QKeySequence, QShortcut
from PyQt6.QtWebChannel import QWebChannel
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QPushButton,
    QSplitter,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
    QDialog,
    QMenuBar,
    QTabBar,
    QTableWidget,
    QTableWidgetItem,
    QFileDialog,
    QTextEdit,
    QCompleter,
    QPlainTextEdit,
    QSizePolicy,
    QLayout,
    QColorDialog,
)

from Event_Workflow.module_graph.ui_modules_widget import create_modules_pane
from Event_Workflow.topics_graph.ui_topics_widget import create_topics_pane
from Event_Workflow.settings_widget.settings_dialog import create_settings_dialog
# ---------------------------------------------------------------------------
# Directory constants and cache paths
# ---------------------------------------------------------------------------

EW_DIR    = Path(__file__).resolve().parent / "Event_Workflow"
TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent.parent

# ---------------------------------------------------------------------------
# Qt helpers (assembled for injection into pane factories)
# ---------------------------------------------------------------------------

def _install_web_bridge(web_view: QWebEngineView, bridge: QObject) -> QWebChannel:
    channel = QWebChannel(web_view.page())
    channel.registerObject("pybridge", bridge)
    web_view.page().setWebChannel(channel)
    return channel


def _copy_text_to_clipboard(text: str) -> None:
    QApplication.clipboard().setText(text)


QT_BINDINGS = SimpleNamespace(
    QObject=QObject,
    Qt=Qt,
    QTimer=QTimer,
    QUrl=QUrl,
    qt_slot=pyqtSlot,
    QBrush=QBrush,
    QColor=QColor,
    QCursor=QCursor,
    QDesktopServices=QDesktopServices,
    QWebEngineView=QWebEngineView,
    QAbstractItemView=QAbstractItemView,
    QApplication=QApplication,
    QCheckBox=QCheckBox,
    QComboBox=QComboBox,
    QHBoxLayout=QHBoxLayout,
    QLabel=QLabel,
    QLineEdit=QLineEdit,
    QListWidget=QListWidget,
    QListWidgetItem=QListWidgetItem,
    QMainWindow=QMainWindow,
    QMenu=QMenu,
    QPushButton=QPushButton,
    QSplitter=QSplitter,
    QTabWidget=__import__("PyQt6.QtWidgets", fromlist=["QTabWidget"]).QTabWidget,
    QTextBrowser=QTextBrowser,
    QVBoxLayout=QVBoxLayout,
    QWidget=QWidget,
    QDialog=QDialog,
    QMenuBar=QMenuBar,
    QTabBar=QTabBar,
    QTableWidget=QTableWidget,
    QTableWidgetItem=QTableWidgetItem,
    QFileDialog=QFileDialog,
    QTextEdit=QTextEdit,
    QPlainTextEdit=QPlainTextEdit,
    QCompleter=QCompleter,
    QSizePolicy=QSizePolicy,
    QLayout=QLayout,
    QColorDialog=QColorDialog,
    QShortcut=QShortcut,
    QKeySequence=QKeySequence,
    pyqtSignal=__import__("PyQt6.QtCore", fromlist=["pyqtSignal"]).pyqtSignal,
    copy_text_to_clipboard=_copy_text_to_clipboard,
    install_web_bridge=_install_web_bridge,
)


# ---------------------------------------------------------------------------
# GUI factory
# ---------------------------------------------------------------------------

def create_gui_runner(qt: SimpleNamespace):
    """Create and return (Bridge, MainWindow, run_gui)."""
    TopicsPane  = create_topics_pane(qt, REPO_ROOT)
    ModulesPane = create_modules_pane(qt, REPO_ROOT)
    SettingsDialog = create_settings_dialog(qt, REPO_ROOT)
    # ------------------------------------------------------------------
    # WebChannel bridge
    # ------------------------------------------------------------------

    class Bridge(qt.QObject):
        """Relay JS bridge calls to the active pane's handler methods."""

        def __init__(self, parent: Any = None) -> None:
            super().__init__(parent)
            self._parent = parent

        @qt.qt_slot(str)
        def nodeClicked(self, payload: str) -> None:
            try:
                data = json.loads(payload)
            except Exception:
                data = {"payload": payload}
            pane = self._active_pane()
            if pane and hasattr(pane, "show_metadata"):
                pane.show_metadata(data)

        @qt.qt_slot(str)
        def nodeContextRequested(self, payload: str) -> None:
            try:
                data = json.loads(payload)
            except Exception:
                data = {"payload": payload}
            pane = self._active_pane()
            if pane and hasattr(pane, "request_node_menu"):
                pane.request_node_menu(data)

        def _active_pane(self):
            if self._parent and hasattr(self._parent, "active_pane"):
                return self._parent.active_pane()
            return None

    # ------------------------------------------------------------------
    # Tab-based MainWindow
    # ------------------------------------------------------------------

    class MainWindow(qt.QMainWindow):
        def __init__(self) -> None:
            super().__init__()
            self.setWindowTitle("Event Workflow Viewer")
            self.setGeometry(100, 100, 1600, 1000)
            self._settings_dlg = SettingsDialog(self)
            self._settings_dlg.scanFinished.connect(self._on_scan_completed)

            self._build_ui()
            self._full_refresh()

        def _build_ui(self) -> None:
            central = qt.QWidget()
            toolbar = qt.QHBoxLayout()
            outer_lyt = qt.QVBoxLayout(central)
            self._tabs = qt.QTabWidget()
            outer_lyt.setContentsMargins(0, 0, 0, 0)
            outer_lyt.setSpacing(0)
            self.setCentralWidget(central)

            menu_bar = self.menuBar()

            menu_bar.addAction("Settings", self._open_settings)
            menu_bar.addAction("Refresh", self._full_refresh)
            menu_bar.addAction("Poll Changes", self._poll_changes)

            toolbar.setContentsMargins(6, 4, 6, 4)
            toolbar.addStretch()
            outer_lyt.addLayout(toolbar)

            self._tabs.setStyleSheet(
                "QTabBar::tab { min-width: 120px; padding: 6px 14px; font-size: 13px; }"
                "QTabBar::tab:selected { background: #007acc; color: #fff; }"
                "QTabBar::tab:!selected { background: #2d2d2d; color: #ccc; }"
                "QTabWidget::pane { border: none; }"
            )
            outer_lyt.addWidget(self._tabs)

            self._bridge = Bridge(self)
            self._topics_pane  = TopicsPane(self._bridge)
            self._modules_pane = ModulesPane(self._bridge)

            self._tabs.addTab(self._topics_pane,  "🗞️ Topics")
            self._tabs.addTab(self._modules_pane, "📦 Modules")

            self._topics_channel  = qt.install_web_bridge(self._topics_pane.web_view, self._bridge)
            self._modules_channel = qt.install_web_bridge(self._modules_pane.web_view, self._bridge)

        def active_pane(self):
            idx = self._tabs.currentIndex()
            if idx == 0:
                return self._topics_pane
            return self._modules_pane

        def _full_refresh(self):
            """설정 창을 통해 캐시 로드 또는 스캔을 수행합니다."""
            self._settings_dlg.modules_tab.request_scan()
        
        @qt.qt_slot(dict)
        def _on_scan_completed(self, scan_data: dict):
            self._topics_pane.set_scan_data(scan_data)
            self._modules_pane.set_scan_data(scan_data)
            self._topics_pane.render_current()
            self._modules_pane.render_current()
        
        def _open_settings(self) -> None:
            self._settings_dlg.show()
        
        def _poll_changes(self):
             self._settings_dlg.modules_tab.request_scan()
        
    # ------------------------------------------------------------------

    def run_gui(argv: list[str] | None = None) -> int:
        app = qt.QApplication(argv or sys.argv)
        window = MainWindow()
        window.show()
        return app.exec()

    return Bridge, MainWindow, run_gui


# ---------------------------------------------------------------------------
# Module-level entry point
# ---------------------------------------------------------------------------

Bridge, MainWindow, _run_gui = create_gui_runner(QT_BINDINGS)


def run_gui() -> None:
    sys.exit(_run_gui(sys.argv))


if __name__ == "__main__":
    run_gui()
