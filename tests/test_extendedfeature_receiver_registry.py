from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any, Dict, List

from client.core.extendedfeature_receiver.interfaces import (
    ExtendedFeaturePathHandler,
    ExtendedFeatureReceiver,
    SettingsTabProvider,
)
from client.core.extendedfeature_receiver.registry import ReceiverRegistry
import client.core.extendedfeature_receiver.registry as registry_module


class _RecordingReceiver(ExtendedFeatureReceiver):
    def __init__(self) -> None:
        self.payloads: List[Dict[str, Any]] = []
        self.start_calls = 0
        self.stop_calls = 0

    @property
    def feature_id(self) -> str:
        return "recording"

    @property
    def version(self) -> str:
        return "1.0.0"

    def handle_request(self, event_data: Dict[str, Any]) -> None:
        self.payloads.append(dict(event_data))

    def start(self, event_bus) -> None:
        self.start_calls += 1

    def stop(self, event_bus) -> None:
        self.stop_calls += 1


class _FastCloudReceiver(ExtendedFeatureReceiver):
    @property
    def feature_id(self) -> str:
        return "fast"

    @property
    def version(self) -> str:
        return "1.0.0"

    def handle_request(self, event_data: Dict[str, Any]) -> None:
        return None

    def resolve_cloud_paths(
        self,
        *,
        local_path: str,
        folder_name: str = "",
    ) -> List[Dict[str, Any]]:
        return [{"provider": "fast", "cloud_path": f"/fast{local_path}"}]


class _SlowCloudReceiver(ExtendedFeatureReceiver):
    @property
    def feature_id(self) -> str:
        return "slow"

    @property
    def version(self) -> str:
        return "1.0.0"

    def handle_request(self, event_data: Dict[str, Any]) -> None:
        return None

    def resolve_cloud_paths(
        self,
        *,
        local_path: str,
        folder_name: str = "",
    ) -> List[Dict[str, Any]]:
        time.sleep(0.2)
        return [{"provider": "slow", "cloud_path": f"/slow{local_path}"}]


class _TabProvider(SettingsTabProvider):
    @property
    def tab_title(self) -> str:
        return "Example"

    def create_tab_widget(self, parent=None, **kwargs) -> Any:
        return object()


class _PathHandler(ExtendedFeaturePathHandler):
    def __init__(self, provider_id: str) -> None:
        self._provider_id = provider_id

    @property
    def provider_id(self) -> str:
        return self._provider_id

    def normalize_entry(self, entry: Dict[str, Any]) -> Dict[str, Any]:
        return entry

    def derive_legacy_fields(self, cloud_path: Dict[str, Any]) -> Dict[str, Any]:
        return cloud_path


def test_safe_handle_coerces_non_dict_payload(caplog) -> None:
    receiver = _RecordingReceiver()

    receiver._safe_handle("bad-payload")

    assert receiver.payloads == [{"payload": "bad-payload"}]
    assert "Received non-dict event payload" in caplog.text


def test_register_tab_provider_ignores_duplicate_provider() -> None:
    registry = ReceiverRegistry()
    provider = _TabProvider()

    registry.register_tab_provider(provider)
    registry.register_tab_provider(provider)
    registry.register_tab_provider(_TabProvider())

    assert len(list(registry.iter_settings_tabs())) == 1


def test_register_path_handler_normalizes_provider_id(caplog) -> None:
    registry = ReceiverRegistry()

    registry.register_path_handler(_PathHandler(" dropbox "))
    registry.register_path_handler(_PathHandler(" "))

    assert registry.get_path_handler("dropbox") is not None
    assert "invalid provider id" in caplog.text.lower()


def test_start_all_is_idempotent_for_same_event_bus() -> None:
    registry = ReceiverRegistry()
    receiver = _RecordingReceiver()
    event_bus = object()
    registry.register(receiver)

    registry.start_all(event_bus)
    registry.start_all(event_bus)

    assert receiver.start_calls == 1


def test_get_file_event_adapter_only_attempts_lazy_discovery_once(monkeypatch) -> None:
    registry = ReceiverRegistry()
    calls = []

    def _fake_discover(event_bus=None) -> None:
        calls.append(event_bus)

    monkeypatch.setattr(registry, "discover_and_register", _fake_discover)

    first = registry.get_file_event_adapter()
    second = registry.get_file_event_adapter()

    assert first.adapt({"topic": "x"}) == {"topic": "x"}
    assert second.adapt({"topic": "y"}) == {"topic": "y"}
    assert calls == [None]


def test_request_cloud_paths_async_returns_partial_results_on_timeout() -> None:
    registry = ReceiverRegistry()
    registry.register(_FastCloudReceiver())
    registry.register(_SlowCloudReceiver())

    class _FakeFuture:
        def __init__(
            self,
            result: List[Dict[str, Any]] | None = None,
            *,
            done: bool = True,
        ) -> None:
            self._result = result or []
            self.cancelled = False
            self._done = done

        def done(self) -> bool:
            return self._done

        def running(self) -> bool:
            return not self._done and not self.cancelled

        def exception(self) -> None:
            return None

        def add_done_callback(self, fn) -> None:
            if self._done:
                fn(self)

        def result(self) -> List[Dict[str, Any]]:
            return list(self._result)

        def cancel(self) -> None:
            self.cancelled = True
            self._done = True

    class _FakeExecutor:
        def __init__(self, *args, **kwargs) -> None:
            self.pending_future: _FakeFuture | None = None

        def submit(self, fn, fid: str, receiver: ExtendedFeatureReceiver) -> _FakeFuture:
            if fid == "fast":
                return _FakeFuture(fn(fid, receiver))
            self.pending_future = _FakeFuture(done=False)
            return self.pending_future

        def shutdown(self, wait: bool = False, cancel_futures: bool = True) -> None:
            return None

    fake_executor = _FakeExecutor()

    def _fake_wait(futures, timeout):
        done = {future for future in futures if future is not fake_executor.pending_future}
        pending = {future for future in futures if future is fake_executor.pending_future}
        return done, pending

    original_executor = registry_module.ThreadPoolExecutor
    original_wait = registry_module.wait
    registry_module.ThreadPoolExecutor = lambda *args, **kwargs: fake_executor
    registry_module.wait = _fake_wait
    try:
        result = registry.request_cloud_paths_async(
            local_path="/docs/report.pdf",
            timeout_seconds=0.05,
        )
    finally:
        registry_module.ThreadPoolExecutor = original_executor
        registry_module.wait = original_wait

    assert result == [{"provider": "fast", "cloud_path": "/fast/docs/report.pdf"}]
    assert fake_executor.pending_future is not None
    assert fake_executor.pending_future.cancelled is True


def test_discover_and_register_skips_already_loaded_modules(monkeypatch) -> None:
    registry = ReceiverRegistry()
    calls = {"register": 0}

    def _register(target_registry: ReceiverRegistry) -> None:
        calls["register"] += 1
        target_registry.register(_RecordingReceiver())

    monkeypatch.setattr(registry_module, "_KNOWN_ESF_MODULES", ["client.extended_features.demo_feature"])
    monkeypatch.setattr(
        registry_module,
        "_discover_extendedfeature_modules",
        lambda: ["client.extended_features.demo_feature"],
    )
    monkeypatch.setattr(
        registry_module.importlib,
        "import_module",
        lambda module_path: SimpleNamespace(_register=_register),
    )

    registry.discover_and_register()
    registry.discover_and_register()

    assert calls["register"] == 1
