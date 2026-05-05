# Event Workflow Viewer

이 프로그램은 이벤트 기반 워크플로우를 시각화하고 관리하기 위한 GUI 엔트리 포인트입니다.

## 🛠️ 주요 구성 요소 및 명확한 책임

### 1. MainWindow (Display & Coordination)
- **역할**: 전체 UI 레이아웃 관리와 화면 반영 조정자.
- **책임**:
  - Topics / Modules 탭을 구성하고 시각화 패널을 보유합니다.
  - `SettingsDialog` 와 pane 사이의 데이터 적용 루프를 조정합니다.
  - `_apply_scan_data()` 호출 시 `SettingsDialog.current_scan_data` 와 표시 상태를 함께 동기화합니다.

### 2. SettingsDialog (Settings Source of Truth)
- **역할**: 스캔 설정, 현재 스캔 데이터, 실행 상태의 소유자.
- **책임**:
  - `settings_repository.py` 를 통해 설정을 로드/저장합니다.
  - `scan_controller.py` 를 소비하는 settings UI 탭과 함께 스캔 파이프라인을 구성합니다.
  - 스캔 완료 시 `MainWindow` 로 결과를 전달합니다.

### 3. TopicsPane / ModulesPane (Self-Managed Display)
- **역할**: 개별 그래프 시각화 전담 패널.
- **책임**:
  - 전달된 스캔 데이터나 delta를 바탕으로 자체 렌더링을 수행합니다.
  - 사용자 선택, 컨텍스트 메뉴, 세부정보 표시를 자체 관리합니다.

### 4. Bridge (Pure Interface Intermediary)
- **역할**: JavaScript ↔ Python 이벤트 중계자.
- **책임**:
  - 웹 뷰 상호작용을 활성 pane 혹은 MainWindow 동작으로 전달합니다.
  - 비즈니스 로직을 소유하지 않고 루프백 이벤트 전달만 수행합니다.

### 5. RenameDialog (Operational Tool)
- **역할**: 토픽 이름 변경 작업 전담 도구.
- **책임**:
  - rename rules, preview/apply, history UI를 제공합니다.
  - 적용 완료 후 viewer refresh 루프를 다시 트리거합니다.

## ✅ 최근 책임 정리

- Settings 파일 저장은 SettingsDialog 내부에서 직접 흩어지지 않고 `settings_repository.py` 로 집중화되었습니다.
- Settings 스캔 실행은 UI 탭 내부 스레드가 아니라 `scan_controller.py` 로 분리되었습니다.
- Viewer loopback 테스트는 `Event_Workflow_Viewer.py` 의 bridge → pane / rename / scan-data 동기화 경로를 검증합니다.

## Test 관리
- 단위 테스트는 `tools\user_interface_tool\tests\` 에 위치하며, 각 구성 요소의 책임에 따라 분리되어 있습니다.