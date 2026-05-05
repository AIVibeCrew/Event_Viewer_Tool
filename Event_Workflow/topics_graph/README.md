# topics_graph 책임 문서

## 구성 요소 책임

- **graph_builder.py**: 토픽 중심 graph_index 생성. publish/subscription 관계를 토픽 시각화 입력으로 정규화합니다.
- **mermaid_topics.py**: 토픽 Mermaid 다이어그램과 메타데이터 생성 책임을 가집니다.
- **html_templates.py**: topics_graph 전용 HTML 템플릿과 프론트엔드 보조 자원을 제공합니다.
- **ui_topics_widget.py**: TopicsPane UI 계층. topic grouping, selection, context menu, detail panel, rename 진입점을 담당합니다.

## 책임 경계

- 토픽 prefix grouping, pane selection 상태, 컨텍스트 메뉴는 `ui_topics_widget.py`
- 토픽 그래프 구조 계산은 `graph_builder.py`
- Mermaid/metadata 계산은 `mermaid_topics.py`
- HTML 스켈레톤은 `html_templates.py`

## 현재 메모

- 토픽 그룹 대표 key(`prefix.*`)와 실제 topic member 목록 매핑은 UI 계층에서 유지합니다.
- rename 진입은 pane 내부 임베디드 편집기가 아니라 Viewer 공용 RenameDialog 루프로 연결됩니다.
