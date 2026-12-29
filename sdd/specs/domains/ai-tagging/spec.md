# ai-tagging
状态：DRAFT / 未完整审计
目标范围：结构化标签、证据、置信度及模型异常。
当前实现线索见索引；存在代码不等于验收通过。待补充稳定规则ID、验收场景、实际行为差异及验证证据。

## V0.3.1 目标规则（待验证）
- TAG-BR-001 人工新建缺省手部，AI按视觉判断手足或未知；矛盾进入复核，保护人工标签。

- TAG-BR-002 美甲部位判定必须先看解剖结构：手指/手掌/指关节/手腕/手臂 → hand，脚趾/脚掌/脚跟/脚背 → foot，
  手足同时可见 → both。单根手指特写同样判 hand（手部素材远多于足部），只有完全看不到手指且明显为甲片/产品图才判 unknown。
  禁止仅凭甲型、颜色、款式、装饰或常见习惯默认 foot。
  当结论与自身视觉证据矛盾（例：证据写"两只手"但结论为 foot）时，按解剖证据纠正并记录 `nail_part_original` 与
  `nail_part_source=evidence_correction`，同时保留 `nail_part_evidence_conflict` 复核原因，不得静默改数据。

- TAG-BR-003 图片文字（打标时同步识别）：
  - 打标流程必须为每张图片产出 `text` 字段，内容是图片中**真实可见**的文字（水印、店名/账号、
    教程字幕、款式名、话题标签、价格等），并记录 `text_source`。
  - 识别必须使用本地 OCR（跨平台 Provider，见 TAG-BR-010：macOS 用 Apple Vision，Docker/Linux 用 RapidOCR），
    **不得**让视觉大模型"顺便猜字"：实测 7B 模型对教程字幕漏抄约 40% 且可能补全不存在的文字。
    `text_source` 只能是 `vision` / `rapidocr`（`tesseract` 为历史兼容）或 `unavailable`。
  - "没有文字"与"没识别"必须区分：OCR 不可用时必须是 `text_source=unavailable` + `text=""`，
    界面显示"本机未启用文字识别"，不能显示"无可见文字"。
  - 文字只做记录与检索，**不得参与**颜色/款式/部位判定；仅允许按 TAG-BR-004 用于把误判的 finished 纠正为 process（纠正后强制复核、不提升推荐资格）。
  - 规范化：控制字符与零宽字符清除，空白合并为单空格，长度上限 300 字；OCR 异常不得中断打标。
  - 历史素材可通过 `nail_media.service.tagging.ocr_backfill` 补文字，只写 `text`/`text_source`，不改其他字段。

- TAG-BR-004 内容类型识别强化（制作过程不误判成品）：
  - 主提示词必须先判断 `content_type`，并识别操作动作（涂抹/刷胶/封层/照灯/打磨/修甲/贴钻/画线/吸磁铁）、
    施工器物（甲油瓶/玻璃瓶/瓶罐/刷子/容器/工具/打磨机/磁铁/照灯）与教程步骤文字；出现任一线索即判 `process`，
    不得仅凭甲面颜色完整、表面亮或好看判 `finished`。输出 schema 先要求内容类型/描述/视觉证据，再要求款式标签。
  - 对主模型判 `finished` 的图片追加一次聚焦复核；复核只允许把 `finished` 降级为 `process`，不得反向升级。
    复核异常不得中断打标，但必须置 `need_review=true` 并记录 `process_verification_unavailable`。
  - 图片文字（OCR）、描述或视觉证据命中明确制作过程线索时，自动把 `finished` 纠正为 `process`；
    保守处理否定分句（“没有工具/没有正在涂抹”不计入）。纠正必须保留 `content_type_original=finished`、
    `content_type_source`（`process_verification` 或 `evidence_correction`）与复核原因，清空颜色/款式/装饰/质感/甲型/甲长，
    置 `need_review=true`、`recommendation_eligible=false`，不得静默改数据或提升推荐资格。
  - 证据（草案）：`tests/test_content_type_and_upload_gate.py::test_prompt_contains_content_type_process_rules`、
    `tests/test_content_type_and_upload_gate.py::test_finished_with_ocr_step_text_corrected_to_process`、
    `tests/test_content_type_and_upload_gate.py::test_finished_description_with_operation_cues_corrected`、
    `tests/test_content_type_and_upload_gate.py::test_process_verifier_corrects_finished_to_process`、
    `tests/test_content_type_and_upload_gate.py::test_process_verifier_false_keeps_finished`、
    `tests/test_content_type_and_upload_gate.py::test_process_verifier_error_marks_review`、
    `tests/test_content_type_and_upload_gate.py::test_pipeline_applies_ocr_step_correction_and_marks_review`

- TAG-BR-005 内容类型识别复核：
  - 识别复核页提供「内容类型复核」页签与队列，支持按待复核/全部/五种内容类型/含人脸/已人工复核筛选，
    并展示合格数、待复核数、含人脸数与已人工复核数。
  - 每条记录的识别依据必须结构化展示素材描述、视觉判断依据、图片文字（`text` 与 `text_source`；
    “本机未启用文字识别”与“无可见文字”必须区分）、是否有人脸与复核原因；不得展示原始 JSON。
  - 人工判定内容类型（finished/process/product/unrelated/unknown）与是否有人脸写入 `manual_tags`，
    人工标签优先于 AI 标签，保留原有 `text`/`text_source`/描述等字段；提交受写保护与来源校验约束，
    非法参数 422、缺失素材 404、生产锁冲突 409，并立即影响合格/上传/作品清单。
  - 证据（草案）：`tests/test_content_type_review.py::test_queue_review_shows_recognition_basis_with_image_text`、
    `tests/test_content_type_review.py::test_queue_filters_and_validation`、
    `tests/test_content_type_review.py::test_review_writes_manual_tags_and_updates_cloud_eligibility`、
    `tests/test_content_type_review.py::test_review_requires_write_origin_and_valid_payload`、
    `tests/test_content_type_review.py::test_frontend_content_type_review_ui_contract`
- TAG-BR-006 是否有人脸标识：
  - 标签新增 `has_face`（布尔，历史 payload 缺省 false）；打标时用本地人脸检测 Provider（见 TAG-BR-010：
    macOS Apple Vision，Docker/Linux OpenCV YuNet）判断并记录 `has_face_source`（`vision` / `opencv_yunet`）；
    不可用时明确 `has_face_source=unavailable` 且追加 `face_verification_unavailable`、`need_review=true`、
    `recommendation_eligible=false`，绝不假装无人脸放行；prompt/schema 必须要求模型判定是否有人脸，
    只认真实人脸，不把手/指甲图案当人脸。
  - `has_face=true` 时 `recommendation_eligible=false`，且不得计入合格图片；历史标签可用 `face_backfill`
    回填 `has_face`/`has_face_source`，回填不得修改人工标签、content_type 与颜色/款式等字段。
  - 证据（草案）：`tests/test_content_type_review.py::test_prompt_requires_has_face_judgement`、
    `tests/test_content_type_review.py::test_pipeline_sets_has_face_flag`、
    `tests/test_content_type_review.py::test_face_detector_reports_unavailable_without_vision`、
    `tests/test_content_type_review.py::test_face_backfill_updates_existing_tags_only`
- TAG-BR-007 内容类型自动纠偏与复核队列聚焦：
  - 对未合格的 AI 标签（status=review/failed、非人工标签），当内容类型为 finished 且描述/视觉依据/图片文字
    命中明确制作过程证据（进行中的涂抹/刷胶/照灯/打磨/施工操作、教程步骤、直接持工具操作等）时，
    自动按 TAG-BR-004 纠偏规则改为 process，记录 `content_type_original=finished`、
    `content_type_source=auto_content_type` 与复核原因，清空成品专属标签，不得提升推荐资格；
    仅背景出现工具或手拿杯子的成品展示不得误判；人工标签、已合格素材、ocr/text 等只读字段不得改写。
  - 「内容类型复核」页的待复核队列只展示确实无法判断内容类型的素材（content_type 缺失或 unknown）；
    内容类型明确但款式/质量/人脸等原因待复核的素材不在该页逐个要求用户修改，仍可通过内容类型/含人脸筛选查看；
    页面需说明内容类型自动纠正，并展示已自动纠偏数量。
  - 证据（草案）：`tests/test_content_type_review.py::test_queue_review_shows_recognition_basis_with_image_text`、
    `tests/test_content_type_review.py::test_queue_only_lists_unknown_content_type_and_reports_auto_correction`、
    `tests/test_content_type_review.py::test_strong_process_cues_requires_explicit_process_evidence`、
    `tests/test_content_type_review.py::test_backfill_auto_corrects_only_determinable_unqualified_ai_tags`、
    `tests/test_content_type_review.py::test_frontend_content_type_review_ui_contract`
- TAG-BR-008 教程/步骤字幕强制判为制作过程：
  - 图片文字（OCR）、描述或视觉依据出现「教程、速通、划重点、手把手、教你、教学、步骤、第X步」
    等教程/步骤字幕线索时，即使模型初判 `finished`，也必须自动纠偏为 `process`，保留原值、来源与复核原因，
    不得提升推荐资格；打标后对全库重跑时必须同时保留人工标签优先。
  - 证据（草案）：`tests/test_content_type_review.py::test_finished_with_tutorial_caption_is_corrected_to_process`
- TAG-BR-009 全库重跑后款式依据恢复：
  - 打标模型漏填 `style_evidence` 但返回了款式时，用描述/视觉依据中包含该款式词的短句补全，
    否则回退到整段视觉依据/描述；补全后清理对应 `missing_style_evidence:*` 复核原因并重算
    `need_review`/`recommendation_eligible`。仍无任何视觉依据时保留复核原因；人工标签对应的 AI 行不被改写。
  - 证据（草案）：`tests/test_content_type_review.py::test_style_evidence_backfill_restores_missing_reasons_and_protects_manual`

- TAG-BR-010 跨平台视觉 Provider（OCR 与人脸检测）：
  - OCR 与人脸检测必须抽象为 Provider 接口，按环境选择实现并保持统一结果格式：
    macOS 用 Apple Vision（`vision`），Docker/Linux 用 RapidOCR（`rapidocr`）与 OpenCV YuNet（`opencv_yunet`）；
    可用 `NAIL_MEDIA_OCR_PROVIDER` / `NAIL_MEDIA_FACE_PROVIDER`（`auto|vision|rapidocr|opencv_yunet|unavailable`）覆盖，默认 `auto`。
  - 统一格式：OCR 返回 `{"text","lines","backend"}` 与像素框 `{"text","confidence","x","y","width","height"}`
    （下游水印/文字擦除/图片文字检索无需区分后端）；人脸返回 `{"has_face","faces","backend"}`。
  - 不可用语义：任何 Provider 不可用（依赖缺失、权重缺失/校验不符、推理异常、读图失败）一律返回 `backend=unavailable`，
    不得把"无法检测"当作"无文字/无人脸"：OCR 写 `text_source=unavailable` 且界面显示「本机未启用文字识别」；
    人脸按 TAG-BR-006 进入人工复核（fail-closed），保留模型 `has_face` 但不提升推荐/上传资格。
  - YuNet 权重只从 `models.vision.lock.json` 读取 sha256 校验，禁止运行时自动下载；推理前长边缩到 640px，
    置信度阈值 0.75（基于真实素材标定）。
  - 跨平台实现必须用真实图片对照验证（同一素材对比 macOS Vision 与容器 RapidOCR/YuNet），不得用 mock 或将
    "无法检测" 视为通过；对照结果记录在变更集证据中。
  - 证据（草案）：`tests/test_vision_providers.py::test_ocr_provider_selection_follows_env_and_availability`、
    `tests/test_vision_providers.py::test_rapidocr_returns_unified_lines_text_and_boxes`、
    `tests/test_vision_providers.py::test_rapidocr_engine_load_failure_degrades_to_unavailable`、
    `tests/test_vision_providers.py::test_face_provider_selection_and_unavailable_semantics`、
    `tests/test_vision_providers.py::test_yunet_detect_filters_low_scores_and_uses_unified_schema`、
    `tests/test_vision_providers.py::test_yunet_no_face_and_unreadable_image_are_distinguished`、
    `tests/test_vision_providers.py::test_yunet_downscales_large_images_before_detect`、
    `tests/test_vision_providers.py::test_yunet_model_matches_vision_lock_and_file_sha256`、
    `tests/test_vision_providers.py::test_face_unavailable_fails_closed_to_manual_review`、
    `tests/test_vision_providers.py::test_face_detector_exception_also_fails_closed`、
    `tests/test_vision_providers.py::test_rapidocr_text_source_is_stored_and_searchable`
