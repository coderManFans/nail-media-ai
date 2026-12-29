# 检索

## 图片文字检索（`text` 参数）

`GET /api/search?text=圣诞` 只匹配图片里 OCR 识别出的文字，与 `q`（画面语义、向量检索）是两条路：

- 大小写、空白、常见标点不敏感；多个词用空格分隔表示 AND。
- 只有 `text_source in (vision, tesseract)` 的素材参与；没做过识别的不会被误判为"没有这些字"。
- 只传 `text` 时不加载向量模型，排序仍按标签 confidence。
- 与 `color` / `style` / `shape` / `include_unreviewed` 叠加生效。
