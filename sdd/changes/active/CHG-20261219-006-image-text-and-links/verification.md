# 验证记录

执行时间：2026-12-19　结论：**工程验收 PASS（真实库回填完成）；截图验收由负责人执行**

## 已执行

| 命令 / 动作 | 结果 |
|---|---|
| `python -m pytest -q` | **561 passed**（新增 13：OCR schema/后端/回填、访问链接 6） |
| `npx vitest run` | **39 passed**（新增 6：图片文字、无文字、OCR 不可用、来源链接、访问地址） |
| `npx vue-tsc --noEmit` | 无错误 |
| `npm run build` | 成功 |
| `python sdd/scripts/validate.py --collected` | errors 0 |
| 真实打标（沙箱 5 张） | processed 5 / failed 0 / text_source=vision 5；46.3 秒 |
| 真实回填（生产库） | 404 张：filled 201 / empty 203 / unavailable 0 / errors 0；21.1 秒；pending 0 |
| 生产库完整性 | `integrity_check=ok`；`manual_tags` 25 条未变 |
| `/api/assets` 来源链接 | 返回 `source_url`（真实抖音帖子地址） |

## 验收条件对照

| 编号 | 结论 | 依据 |
|---|---|---|
| AC-1 文字写入且无字为空串 | PASS | 真实 5 张 + 回填 404 张；空串 203 |
| AC-2 不新增模型调用 | PASS | 文字改由本地 OCR（0.05 秒/张），VLM 调用次数仍是 1 次/张 |
| AC-3 规范化与截断 | PASS | `test_text_is_normalised_and_single_line` / `test_text_is_truncated_to_the_limit` |
| AC-4 素材记录来源链接 | PASS | `test_import_records_source_url_per_asset` + 真实库 API 返回 |
| AC-5 采集事件含访问地址 | PASS | `test_collection_event_records_access_url` |
| AC-6 存量回填 | PASS | 真实库 404 张回填完成，pending 0 |
| AC-7 界面文案 | PASS（单测） | `AssetDialog.spec.ts` 3 例；**负责人截图验收未执行** |

## 未执行（NOT_RUN）

| 项 | 原因 |
|---|---|
| 负责人界面截图验收 | 需人工确认视觉呈现 |
| 非 macOS 环境 OCR | 本机只有 macOS；`unavailable` 分支由单测覆盖 |
| 文字参与检索/筛选 | 本次不在范围内 |
