# media-editing
状态：DRAFT / 第一期规则已注册（实现中，未验收）
目标范围：美甲素材加工（原图 → 派生成品 → 人工审核 → 受控发布）。默认关闭，不影响既有采集、打标、V3 识别与互动同步。
当前实现线索见索引；存在代码不等于验收通过。规则下的测试节点是已验证的执行证据，规则状态随证据更新，未列证据的条款视为未验收。

变更集：`sdd/changes/active/CHG-20261223-001-media-editing`（第一期 E01–E09）；
`CHG-20261223-004-editing-extra-tools`（第一期扩展：去水印与背景虚化 E10–E11）；
`CHG-20261223-005-editing-text-removal`（第一期扩展：去除图片文字 E12）；
`CHG-20261223-006-approved-derivatives-list`（素材列表只读筛选已批准成品 E13）；
`CHG-20261223-007-media-view-toggle`（素材列表列表/卡片视图切换与互斥展示 E14）；
`CHG-20261224-001-media-cloud-ops-dialog`（素材列表云端操作改为弹框展示 E15）。
编号约定：沿用随包原始编号 `EDIT1-BR-00n`（第一期）与 `EDIT2-BR-00n`（第二期，已注册）。
原 validator 的规则 ID 正则 `^\s*-\s+([A-Z]+-[A-Z]+-\d{3})\b` 不接受首段含数字；
经用户 2026-12-23 决策"保留原编号"，已把 `sdd/scripts/validate.py` 的两处正则扩展为
`[A-Z][A-Z0-9]*-[A-Z]+-\d{3}`（向后兼容全部既有规则 ID）。

## 稳定规则（第一期）
- EDIT1-BR-001 注册 media-editing 领域、规则与变更集，记录实际 HEAD、现有 HTTP 操作、数据库结构与测试基线；基线可重复校验，既有操作不得因本期改动消失。
  - 证据：`tests/test_editing_baseline.py::test_domain_and_rules_are_registered_in_index`、
    `tests/test_editing_baseline.py::test_existing_http_operations_are_all_still_registered`
- EDIT1-BR-002 迁移与仓储：迁移前备份、单事务、可重复执行、版本分配互斥、claim fence 与分页查询。
- EDIT1-BR-003 工具与 schema：实现统一工具协议，校验参数边界、EXIF 方向、输出哈希；可选依赖缺失时明确拒绝而非降级伪造。
- EDIT1-BR-004 超分 adapter：本地模型能力探测、真实 smoke、资源限制；模型不可用时以 `MODEL_UNAVAILABLE` 阻断。
- EDIT1-BR-005 任务运行时：复用生产锁、持久 claim、协作式取消、过期租约恢复、失败分类重试上限、派生文件原子提交。
- EDIT1-BR-006 API 与审核：注册 `/api/editing` 路由，写保护、审核状态机、派生图读取隔离、更新 HTTP 契约基线。
- EDIT1-BR-007 发布与删除兼容：以原图 sha 为稳定身份，发布 journal、锁、dry-run 预演、回滚与删除保护。
- EDIT1-BR-008 工作台：编辑、原图/成品对比、任务进度、人工审核与发布预演界面。
- EDIT1-BR-009 验收与交付：默认关闭开关，既有测试回归、真实模型实测、用户真机验收与 PR。

- EDIT1-BR-010 去水印工具：`watermark_removal` 注册进工具契约与工作台；auto 模式用本机 Vision OCR 定位水印关键词/边缘短文字并用 OpenCV Telea 修复，region 模式修复手动像素区域；无匹配 SKIPPED，区域过大或越界拒绝，OCR 不可用明确 MODEL_UNAVAILABLE；不改原图、不伪造成功。
- EDIT1-BR-011 背景虚化工具：`background_blur` 注册进工具契约与工作台；用本机 Vision 前景遮罩保持主体清晰、背景高斯虚化（强度/边缘过渡可调）；无主体或全图主体 SKIPPED，系统不支持遮罩时 MODEL_UNAVAILABLE；不改尺寸、不静默降级。

- EDIT1-BR-012 去除图片文字工具：`text_removal` 注册进工具契约与工作台；auto 模式用本机 Vision OCR 删除全部达到置信度阈值的文字框（含教程字幕/文案，区别于去水印的仅关键词策略），region 模式修复手动像素区域；无文字 SKIPPED，区域过大/越界拒绝，OCR 不可用明确 MODEL_UNAVAILABLE；不改原图、不伪造成功。

- EDIT1-BR-013 素材列表筛选已批准成品：素材管理可切换「原始素材 / 加工成品（仅 feature flag 开启时）」；加工成品视图只读列出 `review_status=APPROVED` 的成品（不复制原图、不改工作 ID、不发布云端），展示中文结构化字段并提供原图/成品对比；后端 `GET /api/editing/derivatives` 只读分页，支持 review_status/source_sha 过滤与参数校验，功能关闭返回 503。

- EDIT1-BR-014 素材列表视图切换：素材管理同一时刻只渲染列表或卡片中的一种；工具栏提供「切换为卡片视图 / 切换为列表视图」按钮，原始素材与加工成品两个范围都支持，默认列表；卡片模式不显示依赖勾选的云端批量操作条，点击卡片可打开素材详情/加工成品对比；智能检索页保持卡片视图；不改变数据、接口与既有操作逻辑。

- EDIT1-BR-015 素材列表云端操作弹框：素材管理（原始素材范围）不再把「云端上传 / 云端删除 / 删除标记与永久删除」整块面板直接铺在列表或卡片下方；改为工具栏「云端操作」按钮打开 `el-dialog` 弹框承载现有 `CloudUpload` 组件，弹框默认关闭且关闭时不加载云端状态；弹框内功能、中文提示、二次确认与接口不变；勾选批量上传/删除条保持不变。

- EDIT1-BR-016 拼图切图与核对入库：素材加工工作台支持把多图拼接素材切成独立图片（自动识别分隔带或手动指定行列，可裁掉白边/间隔）；预览只写临时切图，不改原图、不新增素材；必须人工核对并勾选确认后，选中的切图才作为新的美甲素材写入 `images/` 与 `crawler_assets`（使用切图自身 sha256 作为素材身份，保留原图 sha/切图框/plan 来源）；重复切图按 sha 复用不重复入库；写保护/来源校验/功能开关/生产锁与既有编辑规则一致。
  - 证据：`tests/test_editing_collage_split.py::test_auto_detect_preview_splits_collage_without_touching_source`、
    `tests/test_editing_collage_split.py::test_manual_grid_trims_gutters_and_validates_parameters`、
    `tests/test_editing_collage_split.py::test_auto_detect_reports_no_grid_and_too_small_tiles`、
    `tests/test_editing_collage_split.py::test_auto_detect_does_not_split_single_photo_with_uniform_background_band`、
    `tests/test_editing_collage_split.py::test_commit_requires_review_confirmation_and_inserts_new_material_assets`、
    `tests/test_editing_collage_split.py::test_commit_rejects_changed_source_and_invalid_plan_requests`、
    `tests/test_editing_collage_split.py::test_collage_split_requires_writes_origin_and_feature_enabled`、
    `tests/test_editing_collage_split.py::test_commit_is_blocked_when_production_lock_is_held`、
    `tests/test_editing_collage_split.py::test_frontend_collage_split_ui_contract`

- EDIT1-BR-017 素材加工仅展示美甲成品：素材加工工作台调用 `GET /api/assets` 时固定附带 `content_type=finished`，默认展示全部标签状态；后端 `GET /api/assets` 支持 `content_type` 过滤（人工标签优先于 AI 标签，缺失标签按 unknown 处理，沿用删除标记与原有状态过滤），并正确返回过滤后的总数供分页使用。封面/缩略图仍只读原图，不修改素材或标签。

## 第二期（已注册，CHG-20261223-002）
- EDIT2-BR-001 本地模型能力：Ollama loopback allowlist、模型 digest、MediaPipe/rembg 探测；不可用 fail-closed，不联网、不暴露凭证/隐藏推理。
- EDIT2-BR-002 计划持久化：计划状态、输入/Skill/模型快照、确认幂等（request_key 同 key 返回同任务，变更 409）。
- EDIT2-BR-003 Skill 加载：校验 manifest、版本、digest、只读加载与运行快照，不 import/exec Skill 代码。
- EDIT2-BR-004 Agent planner：结构化输出（JSON schema + Pydantic + 注册表双校验）、上下文预算与图片限制、最多一次 JSON 修复、拒绝未知工具/字段，只产出 recipe 不执行工具。
- EDIT2-BR-005 智能构图与背景：关键点/分割能力探测与不可用阻断、smart_crop/background_remove、background_blur 前景保护、无法可靠处理时人工降级。
- EDIT2-BR-006 AI 质量评审：原图/成品对比、风险标记、结构化双校验、白名单合并且不自动批准/不改变人工审核状态。
- EDIT2-BR-007 API 与 UI：自然语言计划受理/查询/确认、模型能力状态（中文且无凭证/URL）、手工模板回退、feature flag 与写保护、默认不自动执行/发布。
- EDIT2-BR-008 真实验收：真实本地模型 smoke、样本保真、全量回归与人工审批门槛；未实测项必须标 BLOCKED/NOT_RUN。
  - 证据：`tests/test_asset_content_type_filter.py::test_assets_content_type_filter_uses_manual_priority_and_excludes_deleted`、
    `tests/test_asset_content_type_filter.py::test_assets_content_type_filter_combines_with_state_and_pagination`
