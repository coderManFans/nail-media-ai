# 需求：去除图片文字（EDIT1-BR-012）

来源：用户 2026-12-23「看看能不能再加一个工具，去除图片文字，有些图片上有文案的能把文字去掉吗」。

## 解释与边界

- 与 `watermark_removal` 的区别：去水印自动模式只删平台/账号水印关键词（避免误删字幕）；
  `text_removal` 面向"整张图上的文案/教程字幕都要去掉"的场景——自动模式删除 OCR 识别到的**全部文字框**
  （可按最低置信度过滤）。
- 参数：`mode` auto|region；`x/y/width/height`（手动区域必填）；`padding` 0-64 默认 8；
  `radius` 1-15 默认 4；`min_confidence` 0-1 默认 0.3（自动模式只删置信度不低于它的文字框）。
- 自动模式：本机 macOS Vision OCR 文字框 → 过滤置信度 → 外扩 padding → mask 膨胀 → OpenCV Telea 修复；
  未识别到文字 → 该步 SKIPPED（不改图不失败）；OCR 不可用 → MODEL_UNAVAILABLE（提示改用手动区域）。
- 手动区域模式：不调用 OCR，按给定矩形修复；越界或面积超过画面 60% → INVALID_PARAMS。
- 输出无损 PNG，保留 alpha/ICC；不修改原图；成品需人工审核（APPROVED）后才能发布。
- 限制：修复式（Telea）非生成式；复杂纹理/人像/花纹背景上的文字去除可能留痕或发糊，需人工验收；
  极小/旋转/艺术字可能 OCR 不到，可用手动区域补。

## 验收条件

1. `text_removal` 注册进工具注册表与 recipe schema（契约同步），最多一次；能力接口可见且本机可用；
2. 参数校验（mode 枚举、region 必填与边界、padding/radius/min_confidence 范围）；
3. 自动模式删除所有满足置信度的文字框（包括画面中央字幕），未达阈值/非文字区域像素保持不变；
4. 无文字 → SKIPPED 且 artifact 不变；OCR 不可用 → MODEL_UNAVAILABLE；
5. 手动区域只改指定矩形；越界/超过 60% 拒绝；alpha 保留；可取消；
6. 真实图片烟测有记录；人工观感验收标记 BLOCKED。

## 影响范围

工具/注册表/契约/前端步骤参数与文案/测试/文档；不新增 API 路径、不改数据库与发布删除逻辑。
