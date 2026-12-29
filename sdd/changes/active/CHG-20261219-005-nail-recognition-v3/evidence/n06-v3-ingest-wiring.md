# N06 补充：V3 接入打标主链路（`tag_pipeline --strategy v3`）

时间：2026-12-19　执行人：AI（真实推理，非单测）
模型：`qwen2.5vl:7b`（Ollama，temperature=0）
Skill：`nail-image-recognition` v0.1.0，manifest hash `7664aa50…`

## 1. 实现

| 文件 | 作用 |
|---|---|
| `nail_media/service/recognition/ingest.py` | 入库策略：只在结论明确时按字段回写甲型/甲长；未知不覆盖已有结论；人工标签不覆盖 |
| `nail_media/service/tagging/tag_pipeline.py` | 新增 `strategy` 参数（默认 `v2`，行为逐字不变）+ `--strategy v3` CLI；V3 异常不影响已写入的 V2 结果 |
| `tests/test_recognition_ingest.py` | 14 例：只改两个字段、未知不回写、人工标签保护、逐字段部分回写、v2 策略零 V3 数据、v3 失败不影响 V2、枚举单一来源 |

回写规则（`ingest.applies` + `conclusive_fields`）：
1. V2 判定必须是 `finished/process` 且部位为 hand/foot/both、`design_visibility=clear`；
2. 甲型/甲长**逐字段**判定，未知字段跳过（未知不是更好的答案）；
3. 有 `manual_tags` 的素材一律不自动覆盖；
4. 每次识别都追加 `recognition_runs`，失败也留痕。

## 2. 真实推理结果（沙箱库 `/tmp/v3-e2e-library`，真实库未被写入）

| 批次 | 图片数 | V3 自动回写 | 未知/跳过 | 耗时 |
|---|---|---|---|---|
| `--limit 3` | 3 | 0 | 3（全部未知） | 31s |
| `--limit 6` | 6 | 0 | 6（5 未知 + 1 design_not_clear） | 56s |

逐条对比（V3 vs 当前 V2 标签）：

| 素材 | V2 | V3 | 结果 |
|---|---|---|---|
| 067255cf | finished 方圆甲 / 中长甲 | 未知 / 未知 | 跳过，进队列 |
| 0764f2d0 | finished 方圆甲 / 中长甲 | 未知 / 未知 | 跳过，进队列 |
| 07b6417e | finished 尖甲 / 长甲 | 尖甲 / 未知 | 甲长未知→未回写（其余 3 张同批未知） |
| 03dea27e | process 未知 / 未知 | 未知 / 未知 | 跳过 |

**结论：接线正确，但当前模型产出不足以支撑自动回写。** 8 张真实图片中 0 张两字段同时明确；
`qwen2.5vl:7b` 对甲型/甲长普遍输出"未知"，且同一图片在提示词微调后结论会翻转（见下）。

## 3. 提示词 A/B（同一张 `1c7b3f20`，V2=尖甲/长甲）

| 提示词版本 | 输出 |
|---|---|
| 原始 | 尖甲 / 长甲（与 V2 一致） |
| 加"能判就判、不得用未知兜底" | 未知 / 未知（把信号压没了，**已废弃**） |
| 最终采用（仅补原因码自洽） | 尖甲 / 长甲，`review_reasons=[SINGLE_NAIL]` |

最终提示词只增加两条：`ratio=null → measurement_status=unavailable + MEASUREMENT_UNAVAILABLE`；
"未知必须给出对应原因码"。manifest hash 由 `cc5a8922…` 变为 `7664aa50…`。

## 4. 未做与风险

- **未在真实库启用 v3**：默认策略仍是 `v2`，真实库没有任何 v3 写入（`image_tags` 未被本工作修改）；
- 生产启用前需要：更强 VLM 或实现关键点测量（`geometry` 目前只有输入契约，无检测器），
  否则甲长永远不可测，自动回写率接近 0；
- N10 准确率仍为 **BLOCKED**（D-NR-09 无独立人工真值），本次不产生任何准确率结论。
