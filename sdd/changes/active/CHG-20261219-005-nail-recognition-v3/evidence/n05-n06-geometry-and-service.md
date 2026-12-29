# N05 / N06 证据：几何测量与端到端编排

日期：2026-12-19　Skill `nail-image-recognition@0.1.0` 哈希 `cc5a8922…`

## 1. 几何工具（N05，确定性）

`nail_media/tool/vision/geometry.py`

- 关键点：`cuticle`（甲根中点）、`smile`（微笑线中点）、`tip`（前缘中点），可选 `left/right`
- `ratio = |tip-smile| / |smile-cuticle|`，用轴向投影计算，容忍轻微旋转
- 不可测量原因码：`INVALID_KEYPOINT` / `KEYPOINT_OUT_OF_BOUNDS` / `NAIL_TOO_SMALL` / `BED_TOO_SHORT` / `SMILE_BEYOND_TIP` / `RATIO_IMPLAUSIBLE` / `SMILE_OFF_AXIS`
- `length_width_ratio()` 只作甲型辅助提示，不参与甲型决策（测试断言模块内不出现形状枚举）
- 阈值唯一来源在 geometry，`recognition_validator` 改为复用，避免两处口径漂移

测试：`tests/test_vision_geometry.py` **16 passed**（含重合点、越界、共线、比例离谱、ROI clamp、分辨率门槛）。

## 2. 素材分辨率可行性（真实库，只读）

`evidence/n05_roi_feasibility.py` 结果：

| 指标 | 值 |
|---|---|
| 素材总数 | 191 |
| 满足最小边 ≥64px | 191（100%） |
| 常见尺寸 | 1080x1920（148）、1080x1080（12） |

结论：像素规模**不是**几何测量的瓶颈；瓶颈在关键点检测与遮挡。此统计**不**说明"能拍到指甲"。

## 3. 服务编排（N06）

- `nail_media/repository/recognition_runs.py`：新增 `recognition_runs` 表（append-only，无 update/delete，重复 run_id 抛 `RunExistsError`）
- `nail_media/service/recognition/service.py`：Skill → 分析器 → 契约 → 校验 → 落库；模型/IO 失败与 `SCHEMA_INVALID` 一律记为 `failed` 并留痕；Skill 缺失抛 `RecognitionUnavailable`，**不降级**到 V2
- `nail_media/tool/llm/recognition_client.py`：本地 Ollama 适配器，多图（IMAGE_0 + 参考图），只传输不判断

测试：`tests/test_recognition_service.py` **10 passed**（成功/未知/单指/非成品/超时/非法 JSON/Skill 缺失/append-only/不改 image_tags）。

## 4. 端到端真实推理（3 张 finished，临时库副本）

`evidence/n06_end_to_end_probe.py`，每次 1–5s：

| 图片 | 状态 | 问题码 | 候选 |
|---|---|---|---|
| 067255cf | review | MEASUREMENT_REASON_MISSING, UNKNOWN_*_WITHOUT_REASON | 未知/未知, visible 10 |
| 06ef7152 | review | MEASUREMENT_REASON_MISSING, UNKNOWN_LENGTH_WITHOUT_REASON | 尖甲/未知, visible 1 |
| 0764f2d0 | review | MEASUREMENT_REASON_MISSING, UNKNOWN_*_WITHOUT_REASON | 未知/未知, visible 10 |

关键观察：

1. **契约有效**：3/3 都因缺少原因码/测量状态不一致被判 review，没有任何一条被自动采纳。
2. **模型合规性仍是短板**：`measurement_status=unavailable` 时不给 `MEASUREMENT_UNAVAILABLE` 原因码，未知甲长不给 `LENGTH_UNCERTAIN` —— 这类"契约违规"能被确定性规则拦住，不需要真值。
3. **无法评估准确率**：本探针不产生任何准确率/召回结论（D-NR-09）；`06ef7152` 在旧人工采纳标签里是"杏仁甲"，不能作为对错依据。
4. 初次探针曾出现 `visible_nails=0`+`SINGLE_NAIL` 的矛盾输出，已通过提示词计数纪律 + 两条新校验规则（`FINISHED_WITHOUT_VISIBLE_NAIL`、`SINGLE_NAIL_WITH_ZERO_VISIBLE`）修正。

## 5. 未执行

- 关键点检测（无模型提供 cuticle/smile/tip，几何工具目前只有输入契约）
- ROI 裁剪后的二次推理增益
- N08 接口、N09 前端、N10 真实指标（BLOCKED）
