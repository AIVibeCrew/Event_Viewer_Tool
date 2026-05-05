# topic_refactor 책임 문서

## 구성 요소 책임

- **ui_rename_dialog.py**: Topic rename 전용 UI. 규칙 편집, preview/apply, history 탭, viewer refresh 연계를 담당합니다.
- **batch_topic_rename.py**: 실제 소스 파일 스캔과 토픽 문자열 치환 실행 로직을 담당합니다.
- **rename_repository.py**: rename rules / history 의 SQLite 영속성을 담당합니다.
- **`__init__.py`**: 패키지 진입점.

## 책임 경계

- UI 상호작용과 사용자 워크플로우는 `ui_rename_dialog.py`
- 파일 변경/preview 계산은 `batch_topic_rename.py`
- 영속성은 `rename_repository.py`

## 현재 메모

- scan root 기본값은 Event_Workflow settings.json 의 scan path 설정을 읽어와 재사용합니다.
- rename 적용 완료 후 viewer 는 전체 refresh 루프를 다시 실행하여 scan store 와 그래프 화면을 동기화합니다.
