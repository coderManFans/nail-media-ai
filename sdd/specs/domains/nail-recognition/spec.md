# nail-recognition

状态：DRAFT / 部分实施（N01–N09 已实现并有工程验证；N10 真实准确率 BLOCKED：缺独立人工真值；V3 默认关闭，`--strategy v3` 为选项）
目标范围：美甲视觉识别（甲型、甲长）专项识别链路的准确率整改；不替换现有 V2 全字段识别。

## 与现有 V2 的边界
- V2（`TagsV2` + `tag_pipeline` v2）继续作为全字段识别与展示投影，行为不变。
- V3 只新增"甲型/甲长"专项候选与评测，不改写已有人工标签、不覆盖已验收的历史 `image_tags`。
- 未通过评测前，不得把 V3 结果作为生产展示值。

## 规则
- REC-BR-001 非清晰成品（`content_type` 非 `finished` 或 `design_visibility` 非 `clear`）不得输出甲型/甲长，必须为"未知"；手足分别识别，不强制统一。
- REC-BR-002 甲型以轮廓为主证据：前缘形状、两角、侧边收窄、末端平直度；装饰、颜色、款式、光泽不得决定甲型。甲床长度不等于延长甲长度。
- REC-BR-003 至少一个可辨识指甲才允许非"未知"；只有单指证据必须标记 `SINGLE_NAIL` 进入审核；多指明显不一致必须标记 `MIXED`，不得自动入库为统一类别。
- REC-BR-004 几何测量只接受可靠定位的关键点；关键点缺失、遮挡或透视严重时返回"不可测量"，
  不得由模型自评置信度推导真实概率或伪造关键点。
  - 实现口径：`service/recognition/measurement.py` 是唯一入口；模型返回的 `ratio`/
    `measurement_status` 一律覆盖（模型没有量尺），覆盖行为记为 `MODEL_RATIO_IGNORED`。
  - 不可测量时必须写入稳定原因码（`NO_KEYPOINTS` / `ORIENTATION_AMBIGUOUS` / `SMILE_NOT_VISIBLE` /
    `DETECTOR_ERROR` / `KEYPOINT_OUT_OF_BOUNDS`），并保证审核原因含 `MEASUREMENT_UNAVAILABLE`。
  - 自动关键点检测默认关闭（实测可测量率 32.5%），仅在 `NAIL_MEDIA_V3_MEASUREMENT=1` 时启用。
- REC-BR-005 参考图作为有序多模态输入，目标图与参考图必须明确编号与类别；须先验证模型是否支持多图，不支持时降级为文字规则并记录降级原因。
  - 实现口径：`service/recognition/capabilities.py` 维护已验证支持多图的模型清单
    （可用 `NAIL_MEDIA_MULTI_IMAGE_MODELS` 覆盖），参考图最多 4 张。
  - 未登记模型即按"不支持"处理：参考图不发送、提示词追加"参考图不可用（降级）"说明，
    并在 `recognition_runs.flags` 记录 `MULTI_IMAGE_UNSUPPORTED`。
- REC-BR-006 Agent Skill 必须以固定版本与内容哈希运行；卸载 Skill 不得删除业务工具；Skill 缺失时 V3 必须显式失败或使用显式配置的 V2，禁止静默降级。
- REC-BR-007 人工标签优先：候选结果不得覆盖人工标签；评测真值只能来自独立人工标注，不得使用 AI 自身标签或模型自评置信度作为准确率依据。

## 评测与准入（待人工确认）
- 指标：甲型、甲长各按类报告样本数、召回率与混淆矩阵；同时报告"含未知的全量准确率"和"已回答准确率"，未知计入全量准确率分母。
- 门禁目标（候选）：可判定样本准确率 ≥90%，含未知 ≥85%，覆盖率 ≥85%；稀有类别样本不足时不得宣称通过。
- 切分：按近重复组整组进入 dev / locked，测试集不得用于参考图选择或调参。

## 已知实现线索
- 现有 V2 提示词与规范化：`nail_media/tool/llm/ollama_client.py`、`nail_media/model/tag_schema.py`。
- 现有字典枚举：`nail_media/repository/tag_dictionary.py`（甲型 8 类），甲长无字典记录。
- 本阶段新增工具：`nail_media/tool/vision/perceptual.py`（感知哈希/近重复分组）、`nail_media/tool/vision/dataset_export.py`（评测集导出）。