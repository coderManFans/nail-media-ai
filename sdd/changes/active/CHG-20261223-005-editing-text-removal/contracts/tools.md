# 工具契约（CHG-20261223-005 扩展）

## `text_removal` 去除图片文字（EDIT1-BR-012）

- 资源类别 `cpu`，超时 60s；`mode` auto|region；`padding` 0-64（默认 8）；`radius` 1-15（默认 4）；
  `min_confidence` 0-1（默认 0.3）。
- `mode=auto`：本机 Vision OCR 识别到的**全部**文字框（置信度 >= min_confidence）做 OpenCV Telea 修复，
  包含教程字幕/文案；无文字 -> SKIPPED；OCR 不可用 -> MODEL_UNAVAILABLE（提示改用手动区域）。
- `mode=region`：手动像素矩形 x/y/width/height，必填；越界或 >60% 画面 -> INVALID_PARAMS。
- 输出无损 PNG，保留尺寸/alpha/ICC；不修改原图；每个 recipe 最多出现一次。
- 与 `watermark_removal` 独立：去水印只认水印关键词（避免误删字幕）；去除文字按用户意图删除全部文字。
