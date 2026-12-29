# V3：几何测量与多图降级（REC-BR-004 / REC-BR-005）

环境：macOS arm64 / Python 3.12.13 / Ollama `qwen2.5vl:7b`（127.0.0.1:11434）
时间：2026-12-20

## 1. 多图能力（真实探测）

```
capabilities.probe("qwen2.5vl:7b", images=[005b6c97c73b…, 009432b22d0d…])
→ {"model": "qwen2.5vl:7b", "accepted": true, "answer": {"both_seen": true}}
   耗时 12.1 秒
```

结论：`qwen2.5vl:7b` 能同时接收两张图，登记表里的默认支持成立。
登记表之外（未验证的模型名）一律按"不支持"处理 → 降级为文字规则，并写入
`MULTI_IMAGE_UNSUPPORTED` 标记；可用 `NAIL_MEDIA_MULTI_IMAGE_MODELS` 覆盖。

## 2. 几何测量（真实图片，确定性关键点）

`measurement.measure(None, image_path=<图>, detector=keypoints.detect)`，5 张真实库图：

| 图 | 结果 | ratio | 原因 | 耗时 |
|---|---|---|---|---|
| 005b6c97c73b | 不可测量 | — | `ORIENTATION_AMBIGUOUS` | 0.51 s |
| 009432b22d0d | 不可测量 | — | `ORIENTATION_AMBIGUOUS` | 0.46 s |
| 00a25393c8b5 | 可测量 | 0.5871 | measured | 0.44 s |
| 0257947ab332 | 可测量 | 2.0280 | measured | 0.44 s |
| 0342d3043b2e | 不可测量 | — | `ORIENTATION_AMBIGUOUS` | 0.31 s |

2/5 可测量，不可测量的全部给出稳定原因码（不猜）。与既有 detector 结论
（可测量率 32.5%）方向一致。

## 3. 服务编排（真实模型，两个开关对比）

同一张图 `00a25393c8b5…`，模型 `qwen2.5vl:7b`：

| 场景 | status | ratio | measurement_status | flags |
|---|---|---|---|---|
| 默认（测量关闭） | success | null | unavailable | `MEASUREMENT_UNAVAILABLE:NO_KEYPOINTS` |
| `NAIL_MEDIA_V3_MEASUREMENT=1` | success | **0.5871** | measured | — |

关键点：默认场景里模型自己写的 `ratio`/`measurement_status` **被丢弃**
（模型没有量尺），并且这条丢弃会以 `MODEL_RATIO_IGNORED` 记入 `recognition_runs.flags`。

## 4. 未做 / 已知风险

- 方向判断（`ORIENTATION_AMBIGUOUS`）仍是主要不可测量原因，影响面比关键点定位更大；
  要提高可测量率必须解决方向判定，不是调阈值。
- 生产默认不启用检测器（可测量率低），因此"可测量"只在显式开启时出现；
  这也是 REC-BR-004 的安全默认：宁可不可测量，也不给编出来的比例。
- `REC-BR-001/002/003/006/007` 仍未 verified：它们依赖独立人工真值（N10），不是代码问题。
