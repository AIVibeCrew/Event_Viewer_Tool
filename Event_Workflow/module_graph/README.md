# module_graph 책임 문서

## 구성 요소 책임

- **graph_builder.py**: 모듈 관계 그래프의 정규화 빌더. 스캔 결과를 모듈 중심 graph_index 구조로 변환합니다.
- **module_grouper.py**: 모듈 display unit 그룹화 규칙 전담. 목록/시퀀스에서 어떤 단위로 묶을지 계산합니다.
- **mermaid_modules.py**: Mermaid 문자열 생성과 모듈 상세/시퀀스/영향도 렌더링 보조를 담당합니다.
- **html_templates.py**: module_graph 전용 HTML 템플릿/정적 리소스 조각을 제공합니다.
- **ui_modules_widget.py**: ModulesPane UI 계층. 사용자 선택, 뷰 모드, detail panel, temporary graph expansion을 담당합니다.

## 책임 경계

- 그래프 구조 계산은 `graph_builder.py`
- 그룹화 규칙은 `module_grouper.py`
- Mermaid 텍스트 생성은 `mermaid_modules.py`
- 사용자 상호작용과 pane 상태는 `ui_modules_widget.py`

## 현재 메모

- `ui_modules_widget.py` 의 `_temporary_module_seed()` 는 웹 컨텍스트 메뉴 기반 임시 확장 계산용 보조 로직입니다.
- `HtmlAdapter` 는 현재 상위 `html_renderers.py` 에서 주입받으므로, 향후 공통 HTML 유틸리티 분리 시 이 디렉토리도 함께 정리해야 합니다.
