# 任务（T01–T03）

## T01 检索逻辑
- `nail_media/service/search/visual_search.py`：`search(..., image_text=None)`，规范化 + 全关键词命中。
- 测试：`tests/test_text_search.py::test_text_filter_matches_case_and_spacing_insensitively`、
  `::test_all_keywords_must_match`、`::test_text_combines_with_color_and_style`、
  `::test_unavailable_text_is_not_searchable`、`::test_text_only_keeps_confidence_order`

## T02 接口
- `nail_media/api/routers/search.py` + `nail_media/api/context.py`：`text` 参数透传（≤60 字），
  只传 text 时不需要向量模型。
- 测试：`tests/test_text_search.py::test_api_accepts_text_filter`、`::test_api_rejects_overlong_text`

## T03 界面
- `frontend/src/views/Media.vue` + `useWorkspace.search()`：新增"图片文字"输入框。
- 测试：`frontend/tests/Media.spec.ts` 追加（请求带 text；两个输入框文案不同）

验收：AC-1..AC-6
