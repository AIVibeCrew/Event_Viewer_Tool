from __future__ import annotations


def create_scan_controller(qt):
    class _ScanThread(qt.QThread):
        scanFinished = qt.pyqtSignal(dict)
        scanFailed = qt.pyqtSignal(str)

        def __init__(self, *, pipeline, scan_roots, force_full_rebuild: bool):
            super().__init__()
            self._pipeline = pipeline
            self._scan_roots = list(scan_roots or [])
            self._force_full_rebuild = bool(force_full_rebuild)

        def run(self) -> None:
            try:
                data = self._pipeline.load_or_scan(
                    custom_paths=self._scan_roots,
                    force_full_rebuild=self._force_full_rebuild,
                )
                self.scanFinished.emit(dict(data or {}))
            except Exception as exc:
                self.scanFailed.emit(str(exc))

    class ScanController(qt.QObject):
        scanFinished = qt.pyqtSignal(dict)
        scanFailed = qt.pyqtSignal(str)
        scanStateChanged = qt.pyqtSignal(bool)

        def __init__(self, parent=None) -> None:
            super().__init__(parent)
            self._scan_thread = None
            self._scan_runner = None

        def is_running(self) -> bool:
            return self._scan_thread is not None

        def start_scan(self, *, pipeline, scan_roots, force_full_rebuild: bool = False) -> bool:
            """Start a background scan.

            Returns True when a new scan thread starts, or False when a scan is
            already running and the request is ignored.
            """
            if self._scan_thread is not None:
                return False
            self._scan_thread = _ScanThread(
                pipeline=pipeline,
                scan_roots=scan_roots,
                force_full_rebuild=force_full_rebuild,
            )
            self._scan_runner = self._scan_thread
            self._scan_thread.scanFinished.connect(self.scanFinished.emit)
            self._scan_thread.scanFailed.connect(self.scanFailed.emit)
            self._scan_thread.finished.connect(self._cleanup_scan_thread)
            self.scanStateChanged.emit(True)
            self._scan_thread.start()
            return True

        @qt.qt_slot()
        def _cleanup_scan_thread(self) -> None:
            if self._scan_thread is not None:
                self._scan_thread.deleteLater()
            self._scan_runner = None
            self._scan_thread = None
            self.scanStateChanged.emit(False)

    return ScanController
