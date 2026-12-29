# 验证记录

执行时间：2026-12-19　结论：**工程 PASS；界面截图验收待负责人确认**

## 已执行

| 命令 / 动作 | 结果 |
|---|---|
| `python -m pytest -q` | **571 passed**（新增 10 例文字检索） |
| `npx vitest run` | **41 passed**（新增 2 例：text 参数、两个输入框独立） |
| `npx vue-tsc --noEmit` | 无错误 |
| `python sdd/scripts/validate.py --collected` | errors 0 |
| 真实库检索（text/叠加/AND/不带 text） | 见 `evidence.md`，全部符合预期 |

## 验收条件对照

| 编号 | 结论 | 依据 |
|---|---|---|
| AC-1 大小写/空格不敏感 | PASS | 单测 + 真实库 `圣诞`/`小红书` |
| AC-2 多关键词 AND | PASS | `test_all_keywords_must_match` + 真实库 `圣诞 姜饼人`→2 / `小红书 圣诞`→0 |
| AC-3 与颜色/款式/甲型叠加 | PASS | 单测 + 真实库 `圣诞+粉色`→1 |
| AC-4 unavailable 不参与 | PASS | `test_unavailable_assets_never_match_text` |
| AC-5 只传 text 不触发向量模型 | PASS | 接口分支逻辑 + `test_text_only_keeps_confidence_order` |
| AC-6 界面输入框 | 待确认 | 已实现（"图片文字"独立输入框），等负责人截图验收 |

## 未执行（NOT_RUN）

| 项 | 原因 |
|---|---|
| 负责人界面截图验收 | 需人工确认 |
