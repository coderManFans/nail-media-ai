# 计划：素材加工扩展工具（CHG-20261223-004）

- 基线：`baseline-001` / 治理 `1.0.0`；在 `feat/media-editing-phase1` 分支上实施。
- 规则：EDIT1-BR-010（去水印）、EDIT1-BR-011（背景虚化）；均在既有工具协议与工作台内扩展，
  不新增 API 路径、不改数据库结构、不改发布/删除逻辑。
- 工具：
  - `nail_media/tool/vision/ocr.py` 增加 `text_boxes()`（Vision 文字框，像素坐标）。
  - `nail_media/tool/vision/foreground.py` 主体遮罩适配器（Vision 前景实例遮罩，失败明确不可用）。
  - `nail_media/tool/media/editing/watermark.py`（auto 关键词 + region 矩形，OpenCV Telea 修复）。
  - `nail_media/tool/media/editing/background_blur.py`（主体清晰/背景高斯虚化 + 羽化）。
  - 注册表/契约 `contracts/recipe.schema.json` 同步，两个工具各最多一次。
- 前端：`RecipeEditor` 增加去水印/背景虚化步骤参数与中文提示，不可用原因禁用添加；`TOOL_LABELS` 增补。
- 验收：`tests/test_editing_extra_tools.py` + 全量回归 + 真实 Vision 烟测；观感人工验收标记 BLOCKED。
- 风险：去水印是修复式（Telea）非生成式，复杂纹理背景可能留痕；自动模式只认关键词（避免误删教程字幕），
  其他水印用手动区域；背景虚化依赖 macOS 14+ 前景遮罩，非 macOS 显示不可用。
