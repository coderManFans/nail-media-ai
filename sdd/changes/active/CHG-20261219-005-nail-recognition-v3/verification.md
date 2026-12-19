# 验证记录（N01/N02 阶段）

执行时间：2026-12-19　提交基线：`bcbc238`　结论：**结构门禁通过，业务验收 NOT_RUN**

## 已执行

| 命令 | 结果 |
|---|---|
| `python -m pytest -q` | 315 passed（含新增 8 个 N01 工具用例） |
| `python -m pytest -q tests/test_vision_dataset_export.py` | 8 passed |
| `python sdd/scripts/validate.py` | errors 0（warnings 见下） |
| 评测集导出（只读业务库） | 191 行 dataset / 191 行 predictions / 185 组 / dev 132 + locked 59 |
| 源库只读校验 | 导出前后 `catalog.sqlite3` 字节一致；`manual_tags` 17 条未变 |

## 未执行（NOT_RUN，禁止写成通过）

| 项 | 原因 |
|---|---|
| 人工盲标与仲裁 | 需人工执行，本轮只交付空标签数据集与标注规范 |
| 真实模型推理（V3 专项、多图参考） | 依赖 N03/N06 实现；本轮无 V3 代码 |
| 甲型/甲长准确率、覆盖率、混淆矩阵 | 无人工真值，无法计算 |
| ROI/关键点可行性实测 | 属 N05 |
| 前端构建/UI 验收 | 本轮无前端改动 |
| 远端 CI | 仓库当前不使用 CI |

## 警告（结构性，非阻断）

- `nail-recognition` 领域的 7 条规则状态均为 `gap`，无测试节点 → 校验器输出 `Unverified rule` 警告，属预期。
- 其他既有警告（未验证基线、6 个无规则 domain）与本变更无关。

## 数据保护确认

- 未修改 `image_tags`、`manual_tags`、`crawler_assets`、`nail_part_candidates`
- 未执行 `INSERT/UPDATE/DELETE`，导出连接使用 `mode=ro`
- 未切换生产识别策略，未改提示词，未改前端