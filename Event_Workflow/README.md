## Event_Workflow

`Event_Workflow` 패키지는 EDA(Event-Driven Architecture) 이벤트 워크플로우를 시각화하고 분석하는 독립적인 뷰어 도구 모음입니다.

---

### 주요 파일별 책임과 역할

#### 1. `__init__.py`
- **책임**: 패키지 진입점.
- **역할**: `runtime_analyzer`, `topics_graph`, `module_graph` 접근을 외부에 노출합니다.

#### 2. `eda_scan_store.sqlite3`
- **책임**: 스캔 결과 영속화.
- **역할**: 토픽, 모듈, 의존성, 스캔 상태를 저장하는 SQLite 계층입니다.
- **조회/쓰기 경계**:
  - 저장/갱신: `settings_widget/setting/sqlite_repository.py`, `CacheManager`
  - 읽기/활용: 스캔 파이프라인, 그래프 렌더러, SettingsDialog

#### 3. `html_renderers.py`
- **책임**: 데이터 바인딩과 HTML 구조 조립.
- **역할**: topics/module graph 렌더러를 호출하여 최종 HTML 결과를 생성합니다.
- **주의**: 공통 HTML 유틸리티(`HtmlAdapter`)가 아직 함께 있어 책임 분리가 완전히 끝나지 않았습니다.

#### 4. `html_common_templates.py`
- **책임**: 공통 CSS/JS 정적 리소스 관리.
- **역할**: Mermaid 동작과 공통 스타일 문자열을 제공합니다.

#### 5. `runtime_analyzer.py`
- **책임**: EventBus DEBUG 로그 분석.
- **역할**: publish/subscription 이상 징후와 런타임 리포트를 생성합니다.

#### 6. `settings.json`
- **책임**: Event_Workflow 설정 원본.
- **역할**: scan path, classify_script, classify_info, path rules, 향후 rendering/runtime 옵션을 보관합니다.
- **저장 경계**: `settings_widget/setting/settings_repository.py` → `setting_Interact/workflow_settings.py`

#### 7. `settings_widget/`
- **책임**: 스캔 설정 UI와 저장/실행 조정 계층.
- **역할**:
  - `setting/`: UI + settings repository + scan controller + cache facade
  - `setting_Interact/`: classify/settings schema semantics

---

### 주요 시스템 엔진

#### 그래프 구조 생성 (Graph Builder)
- **대상**: `topics_graph`, `module_graph`
- **역할**: 토픽 중심/모듈 중심의 그래프 구조를 설계하고 Mermaid 코드와 세부 메타데이터를 생성합니다.

#### 분류 규칙 엔진 (Classification Engine)
- **정의 데이터**: `settings.json` (`classify_script`, `classify_info`)
- **로직 구현**: `settings_widget/setting_Interact/classifier.py`
- **스토리지/정규화**: `settings_widget/setting_Interact/workflow_settings.py`

---

### 현재 리팩토링 상태

- [x] settings UI의 설정 저장 책임을 `settings_repository.py`로 집중화.
- [x] settings UI의 스캔 실행 책임을 `scan_controller.py`로 분리.
- [x] `workflow_settings.py` 하드코딩 분류 기본값 제거 후 `settings.json` 기반 계약으로 전환.
- [ ] `html_renderers.py`의 `HtmlAdapter` 분리.
- [ ] `runtime_analyzer.py` 로그 경로 설정의 `settings.json` 이관.
- [ ] `html_common_templates.py`의 정적 JS 외부화.

---

### 추가 문서

- `settings_widget/setting/README.md` — Settings UI, repository, scan controller 책임
- `settings_widget/setting_Interact/README.md` — classifier vs workflow_settings 책임
- `module_graph/README.md` — 모듈 그래프 계층 책임
- `topics_graph/README.md` — 토픽 그래프 계층 책임
- `topic_refactor/README.md` — 토픽 이름 변경 도구 책임
- `RESPONSIBILITY_REFACTOR_REPORT.md`
- `RESPONSIBILITY_AMBIGUITY_PROPOSALS.md`
