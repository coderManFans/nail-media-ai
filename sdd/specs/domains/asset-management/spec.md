# asset-management
状态：DRAFT / 规则已补（部分待验收）
目标范围：素材身份、来源及持久化；保留已入库素材。
当前实现线索见索引；存在代码不等于验收通过。规则下的测试节点是已验证的执行证据，规则状态随证据更新，未列证据的条款视为未验收。

## 稳定规则
- ASSET-BR-001 按执行批次关联新增及重复素材，保存关键词快照和采集时间；历史未知不伪造。
  - 证据：`tests/test_v031_extended.py::test_baidu_duplicate_provenance`、
    `tests/test_collection_links.py::test_import_records_source_url_per_asset`
- ASSET-BR-002 列表分页与过滤参数必须校验；非法参数返回 422，不得静默忽略。
  - 证据：`tests/test_pagination.py::test_json_rejects_invalid`、
    `tests/test_v031_extended.py::test_invalid_asset_parameters`
- ASSET-BR-003 已入库素材不因重复采集、归档合并或加工失败被删除；重复只增加观测记录。
  - 证据：`tests/test_archive_merge.py::test_merge_preserves_existing_assets`、
    `tests/test_processing_resume_assets.py::test_failed_processing_keeps_collected_assets`
- ASSET-BR-004 素材状态由标签与人工标签共同决定：人工标签优先，聚类代表图标签可被继承但必须标注为继承。
  - 证据：`tests/test_tag_inheritance.py`、`tests/test_v031_extended.py::test_manual_status_filter`
- COS-BR-001 待上传清单只纳入 `status=success` 且 `is_nail_art=true` 且 `image_quality∈{high,medium}` 的素材，并带 sha256/本地路径/目标 key/标签/来源。
  - 证据（草案）：`tests/test_cos_manifest.py::test_qualify_image_accepts_only_success_nail_high_or_medium`、`tests/test_cos_manifest.py::test_build_manifest_rows_filters_and_maps_fields`
- COS-BR-002 COS 凭证只从环境变量读取，日志与清单不得出现 secretId/secretKey。
  - 证据（草案）：`tests/test_cos_uploader.py::test_load_credentials_requires_all_fields`、`tests/test_cos_uploader.py::test_credentials_repr_hides_secrets`
- COS-BR-003 dry-run 模式不调用任何上传接口，只统计待上传数量。
  - 证据（草案）：`tests/test_cos_uploader.py::test_dry_run_makes_no_upload_calls`
- COS-BR-004 上传默认跳过云端已存在对象；失败按可配置上限重试，超限记录失败并继续其余文件。
  - 证据（草案）：`tests/test_cos_uploader.py::test_skip_existing_objects`、`tests/test_cos_uploader.py::test_retry_then_failure_recorded_and_continue`
- COS-BR-005 云端上传与小程序可见只允许内容类型为 `finished` 的美甲成品：在 COS-BR-001 基础上，
  待上传清单（`qualify_image`/`build_manifest_rows`/`load_manifest_rows`）、`/api/cloud/status`、
  `/api/cloud/upload`、`scripts/upload_to_cloud.py` 都必须要求 `content_type=finished`；
  `process`/`product`/`unrelated`/`unknown` 及缺失 `content_type` 的历史标签一律排除。
  云端作品清单发布（`scripts/publish_works.py`）必须过滤掉原图身份非 finished 的作品并报告剔除数；
  人工标签优先于 AI 标签。真实上传/发布仍需既有写保护与显式授权闸门。
  - 证据（草案）：`tests/test_content_type_and_upload_gate.py::test_qualify_image_requires_finished_content_type`、
    `tests/test_content_type_and_upload_gate.py::test_build_manifest_only_includes_finished`、
    `tests/test_content_type_and_upload_gate.py::test_load_manifest_rows_filters_process_from_sqlite`、
    `tests/test_content_type_and_upload_gate.py::test_cloud_upload_route_excludes_process_assets`、
    `tests/test_content_type_and_upload_gate.py::test_filter_finished_works_and_manual_override`、
    `tests/test_content_type_and_upload_gate.py::test_publish_works_script_excludes_non_finished`
- COS-BR-006 合格图片口径：内容类型为 `finished` 的美甲成品且 `has_face != true`；云端上传清单、
  云端状态计数与小程序作品清单都必须排除 `has_face=true` 的素材与已打删除标记的素材。
  人工标签（manual_tags）的 content_type/has_face 优先于 AI 标签并即时生效；
  真实上传/发布仍需既有写保护与显式授权闸门。
  - 证据（草案）：`tests/test_content_type_review.py::test_qualify_image_excludes_face`、
    `tests/test_content_type_review.py::test_deleted_marked_assets_excluded_from_upload_manifest`、
    `tests/test_content_type_review.py::test_review_writes_manual_tags_and_updates_cloud_eligibility`
- COS-BR-007 云端非美甲成品图片清理：脚本 `scripts/delete_non_finished_from_cloud.py` 对比本地
  catalog 的有效内容类型（manual_tags 优先于 AI 标签）与云端 `nails/` 原图对象，只保留
  `content_type=finished` 的云端图片；`process`/`product`/`unrelated`/`unknown` 以及缺少标签的本地素材
  对应的云端原图列入删除候选。脚本只匹配 `<prefix>/<64位sha>.<ext>` 原图 key，跳过 `nails/derivatives/`
  成品与其它前缀；云端存在但本地找不到对应素材的对象不删除并单独统计；dry-run 不调用删除接口，
  真实删除必须显式 `--confirm-authorized` 且凭证只从环境变量读取，失败按上限重试并报告。
  - 证据（草案）：`tests/test_delete_non_finished_cloud.py::test_load_local_content_types_manual_priority_and_missing`、
    `tests/test_delete_non_finished_cloud.py::test_select_non_finished_keys_skips_finished_derivatives_and_remote_only`、
    `tests/test_delete_non_finished_cloud.py::test_main_dry_run_lists_and_never_deletes`、
    `tests/test_delete_non_finished_cloud.py::test_main_real_delete_requires_authorization_and_deletes_only_candidates`、
    `tests/test_delete_non_finished_cloud.py::test_main_limit_and_failure_reporting`
- CLOUD-BR-001 云端上传状态接口只返回凭证是否配置与合格图数量，响应中不得出现任何密钥值。
  - 证据（草案）：`tests/test_cloud_router.py::test_status_reports_configured_without_leaking_secrets`
- CLOUD-BR-002 真实上传必须经写保护且带显式授权确认，否则拒绝；dry-run 不受授权限制且不联网。
  - 证据（草案）：`tests/test_cloud_router.py::test_upload_requires_authorization`、`tests/test_cloud_router.py::test_dry_run_allowed_without_authorization`
- CLOUD-BR-003 上传数量受 limit 限制，只处理指定条数。
  - 证据（草案）：`tests/test_cloud_router.py::test_upload_respects_limit`
- CLOUD-BR-004 云端上传菜单页可视化展示合格图数量、凭证状态与上传结果，未配置凭证时提示且不上传。
  - 证据（草案）：`tests/test_cloud_router.py::test_cloud_menu_registered_in_frontend`（前端行为另由 `frontend/tests/CloudUpload.spec.ts` 覆盖）
- DEL-BR-001 真实删除必须经写保护且带显式授权确认，否则拒绝；dry-run 不受授权限制且不联网、不删除任何对象。
  - 证据（草案）：`tests/test_cloud_delete.py::test_delete_requires_authorization`、`tests/test_cloud_delete.py::test_delete_requires_write_access`
- DEL-BR-002 删除目标限定在 nails/ 白名单前缀内，越界 key 被拒绝并记录；凭证只从环境变量读取，日志与响应不出现密钥值。
  - 证据（草案）：`tests/test_cos_delete.py::test_delete_rejects_keys_outside_whitelist`、`tests/test_cos_delete.py::test_delete_credentials_never_leak`
- DEL-BR-003 删除失败按可配置上限重试，超限记录失败并继续；dry-run 不调用删除接口；云端集合与合格清单作差集可识别孤儿 key。
  - 证据（草案）：`tests/test_cos_delete.py::test_delete_dry_run_makes_no_delete_calls`、`tests/test_cos_delete.py::test_delete_failure_retried_then_recorded_and_continue`、`tests/test_cos_delete.py::test_diff_orphan_keys`
- DEL-BR-004 前端删除入口须对真实删除二次确认，结构化展示已删/跳过/拒绝/失败，未配置凭证或未授权时不触发真实删除。
  - 证据（草案）：`tests/test_cloud_delete.py::test_delete_menu_and_confirm_registered_in_frontend`（前端行为另由 `frontend/tests/CloudUpload.spec.ts` 覆盖）
- DYN-BR-001 云端 works.json 从权威源清单稳定生成，作品条数与字段保留，重复生成字节一致。
  - 证据（草案）：`tests/test_works_manifest.py::test_build_works_payload_preserves_fields_and_count`、`tests/test_works_manifest.py::test_build_works_payload_is_deterministic`
- DYN-BR-002 真实发布 works.json 需显式授权，dry-run 不联网不写入，凭证只从环境变量读取不进日志。
  - 证据（草案）：`tests/test_works_manifest.py::test_publish_requires_authorization`、`tests/test_works_manifest.py::test_publish_dry_run_makes_no_write`
- DYN-BR-003 删除图片按 sha 从源清单剔除作品并重新发布，sha 从图片 URL 解析，已删作品不残留。
  - 证据（草案）：`tests/test_works_manifest.py::test_remove_works_by_sha`、`tests/test_works_manifest.py::test_sha_extracted_from_image_url`
- DYN-BR-004 小程序启动拉取云端清单，成功覆盖 seed 作品且保留用户作品与互动数据，失败/离线回退本地清单。
  - 证据（草案）：`tests/test_miniapp_dynamic_manifest.py::test_store_has_cloud_refresh_with_fallback`（真机行为待验证）
- SYNC-BR-001 删除接口接受 sync_manifest 参数（默认 false 向后兼容），为 true 且删除成功后触发清单联动。
  - 证据（草案）：`tests/test_cloud_delete_sync.py::test_delete_without_sync_manifest_keeps_manifest_untouched`、`tests/test_cloud_delete_sync.py::test_delete_with_sync_manifest_reports_sync_info`
- SYNC-BR-002 清单联动受授权闸门与 dry-run 约束：真实未授权删除 403，dry-run 只返回预览数、不写源清单文件、不写云端。
  - 证据（草案）：`tests/test_cloud_delete_sync.py::test_sync_dry_run_does_not_write_source_or_cloud`、`tests/test_cloud_delete_sync.py::test_sync_real_delete_requires_authorization`
- SYNC-BR-003 清单联动只按成功删除的 key 剔除作品，failed/rejected 的作品保留，剔除数与实际删除数一致。
  - 证据（草案）：`tests/test_cloud_delete_sync.py::test_sync_only_removes_deleted_keys_not_failed_or_rejected`
- SYNC-BR-004 前端删除区提供默认勾选的「同步更新作品清单」与联动结果展示，且不含「静态清单/仍需改清单」过时文案（「无需重新提审」为正确说明，允许出现）。
  - 证据（草案）：`tests/test_cloud_delete_sync.py::test_frontend_sync_checkbox_and_result_registered`
- SRCH-BR-001 小程序搜索支持自然语言分词与同义词扩展，通用词降权，命中作品标签/描述。
  - 证据（草案）：`tests/test_miniapp_smart_search.py::test_search_module_has_tokenize_and_synonyms`、`tests/test_miniapp_smart_search.py::test_natural_language_query_hits_tag`
- SRCH-BR-002 检索按相关度加权排序：标签>分类>标题>描述，同义词命中折算。
  - 证据（草案）：`tests/test_miniapp_smart_search.py::test_weighted_scoring_tag_above_desc`
- SRCH-BR-003 多关键词全命中优先、部分命中回退，空查询/纯通用词返回全部。
  - 证据（草案）：`tests/test_miniapp_smart_search.py::test_multi_keyword_and_fallback`、`tests/test_miniapp_smart_search.py::test_empty_query_returns_all`
- SRCH-BR-004 检索模块纯函数化并接入首页，随云端动态清单覆盖新作品，不依赖网络。
  - 证据（草案）：`tests/test_miniapp_smart_search.py::test_search_wired_into_index_page`
- DELCLOUD-BR-001 云函数 deleteWork 删除 nails/ 白名单对象（sha 为 64 位 hex、合法扩展名），校验管理口令，源码不含 COS 密钥硬编码。
  - 实现口径（2026-12-23 对齐现状）：小程序端改为自建 COS 桶，云函数用 `cos-nodejs-sdk-v5` 直写，
    凭证由部署注入的 `creds.js` 提供（源码只读 `C.secretId`/`C.secretKey`，无字面量密钥）。
  - 证据（草案）：`tests/test_admin_cloud_delete.py::test_cloud_function_uses_temp_credentials_no_secret`、`tests/test_admin_cloud_delete.py::test_cloud_function_rejects_non_nails_key`
- DELCLOUD-BR-002 删除时从 meta/works.json 剔除对应作品并覆盖上传，同时向 meta/deleted_marks.json 追加含 sha 与时间的删除记录。
  - 证据（草案）：`tests/test_admin_cloud_delete.py::test_cloud_function_removes_work_and_appends_mark`
- DELCLOUD-BR-003 小程序本地打标已删 sha，refreshWorksFromCloud 合并时按标记过滤，防止云端清单复活已删作品；admin 删除调云函数并区分成功/失败提示。
  - 证据（草案）：`tests/test_admin_cloud_delete.py::test_store_filters_deleted_sha_on_refresh`、`tests/test_admin_cloud_delete.py::test_admin_delete_calls_cloud_function`
- DELCLOUD-BR-004 工作台可拉取 meta/deleted_marks.json 剔除权威源 config/works-source.json 中已删作品，dry-run 默认不写。
  - 证据（草案）：`tests/test_admin_cloud_delete.py::test_workbench_sync_removes_marked_works`、`tests/test_admin_cloud_delete.py::test_workbench_sync_dry_run_no_write`
- PERMDEL-BR-001 工作台删除视为永久删除：真实删除经写保护与显式授权，删云端对象后联动剔除权威源并重发 works.json，小程序下次启动即下架，免重新提审。
  - 证据（草案）：`tests/test_cloud_delete_sync.py::test_sync_real_delete_requires_authorization`、`tests/test_cloud_delete_sync.py::test_sync_only_removes_deleted_keys_not_failed_or_rejected`
- PERMDEL-BR-002 工作台从公有读直链拉取云端删除标记，去重并忽略无效 sha，标出权威源中尚未永久删除的作品。
  - 证据（草案）：`tests/test_workbench_permanent_delete.py::test_deleted_marks_endpoint_returns_pending`、`tests/test_workbench_permanent_delete.py::test_pending_works_only_matches_authoritative_source`
- PERMDEL-BR-003 永久删除须经写保护与显式授权；dry-run 只预览不写；真实执行剔除权威源、重发 works.json、清理云端残留对象并消费已处理标记。
  - 证据（草案）：`tests/test_workbench_permanent_delete.py::test_permanent_delete_dry_run_does_not_write`、`tests/test_workbench_permanent_delete.py::test_permanent_delete_requires_authorization`、`tests/test_workbench_permanent_delete.py::test_permanent_delete_real_writes_and_deletes`
- PERMDEL-BR-004 前端展示删除标记与待永久删除作品，真实永久删除须二次确认，并结构化展示剔除数、消费标记数与云端残留清理数。
  - 证据（草案）：`tests/test_workbench_permanent_delete.py::test_frontend_permanent_delete_ui_registered`
- ASSETCLOUD-BR-001 云端上传支持按 sha 列表上传单条/批量，指定时只上传这些素材且保持请求顺序、未知 sha 忽略；不传时保持全量 + limit 的既有行为。
  - 证据（草案）：`tests/test_asset_cloud_actions.py::test_upload_with_shas_only_uploads_selected`、`tests/test_asset_cloud_actions.py::test_upload_without_shas_keeps_full_list`
- ASSETCLOUD-BR-002 按 sha 删除素材须同时覆盖云端与小程序端：删 nails/ 云端对象、从权威源剔除并重发 works.json、追加 deleted_marks 标记（小程序按 sha 过滤防复活）。
  - 证据（草案）：`tests/test_asset_cloud_actions.py::test_run_delete_assets_real_writes_both_sides`、`tests/test_asset_cloud_actions.py::test_delete_assets_real`
- ASSETCLOUD-BR-003 素材删除须受 dry-run 与写保护 + 显式授权闸门约束：dry-run 不写任何端，真实未授权返回 403，空 sha 返回 400。
  - 证据（草案）：`tests/test_asset_cloud_actions.py::test_delete_assets_dry_run_no_write`、`tests/test_asset_cloud_actions.py::test_delete_assets_requires_authorization`
- ASSETCLOUD-BR-004 云端上传能力并入素材管理页（移除独立菜单）；列表支持勾选批量上传/删除与单条操作，详情弹窗支持单条上传与删除（删云端+小程序端），均需二次确认。
  - 证据（草案）：`tests/test_asset_cloud_actions.py::test_frontend_cloud_actions_registered`、`tests/test_cloud_router.py::test_cloud_menu_registered_in_frontend`
- CLOUDINV-BR-001 新增独立顶层菜单「云端对账」（不嵌在素材管理/素材加工页面内）；页面默认加载全量对比结果，用中文指标卡、表格和标签展示中文状态/原因，不展示原始 JSON/日志；未配置 COS 凭证时显示明确提示且不伪造云端状态；加载/空数据/失败状态明确。
  - 证据：`tests/test_cloud_inventory.py::test_frontend_inventory_is_standalone_menu_not_nested`、`tests/test_cloud_inventory.py::test_frontend_inventory_labels_and_cleanup_flow_contract`、`frontend/tests/CloudInventory.spec.ts`
- CLOUDINV-BR-002 `GET /api/cloud/inventory` 只读对比全部本地素材（crawler_assets + AI/人工标签 + 本地删除标记，人工优先）与云端 `nails/` 原图、`config/works-source.json`、`meta/deleted_marks.json`；返回本地素材总数/内容类型分布、云端原图数、两边都有/只在本地/只在云端、作品清单引用数、云端已标记删除数与忽略的 derivative/meta/非法 key 数；响应不泄露凭证或底层地址。
  - 证据：`tests/test_cloud_inventory.py::test_load_local_assets_manual_priority_face_and_deleted`、`tests/test_cloud_inventory.py::test_build_inventory_covers_all_local_assets_and_cloud_marks`、`tests/test_cloud_inventory.py::test_inventory_unconfigured_returns_hint_without_fake_cloud_state`、`tests/test_cloud_inventory.py::test_inventory_returns_full_comparison_and_no_secrets`
- CLOUDINV-BR-003 清理候选仅限本地与云端原图都存在且（非 finished / has_face=true / 本地已标记删除 / 云端已标记删除）的素材；合格成品、仅本地、仅云端（本地无记录）与 `nails/derivatives/` 等衍生对象不进入默认清理候选；服务端只接受重算候选的清理目标，非候选 sha/key 被拒绝。
  - 证据：`tests/test_cloud_inventory.py::test_build_inventory_covers_all_local_assets_and_cloud_marks`、`tests/test_cloud_inventory.py::test_select_cleanup_targets_only_allows_candidates`、`tests/test_cloud_inventory.py::test_frontend_inventory_labels_and_cleanup_flow_contract`
- CLOUDINV-BR-004 `POST /api/cloud/inventory/cleanup` 只删除服务端重算候选的云端原图 key；dry-run 不调用删除接口且不写源文件/云端；真实清理必须通过写保护、Origin、显式授权与非演示模式校验（403），未配置凭证 400 fail-closed；失败对象不参与作品清单联动；成功删除且命中 `works-source.json` 时剔除作品并重发 `meta/works.json`，未命中不重发；不删除本地素材/不新增本地删除标记；前端危险操作需勾选授权与二次确认并展示结构化清理/清单联动结果。
  - 证据：`tests/test_cloud_inventory.py::test_inventory_cleanup_dry_run_reports_without_deleting_or_writing`、`tests/test_cloud_inventory.py::test_inventory_cleanup_real_requires_write_origin_and_authorization`、`tests/test_cloud_inventory.py::test_inventory_cleanup_demo_mode_blocks_real_delete`、`tests/test_cloud_inventory.py::test_inventory_cleanup_real_deletes_only_candidates_and_syncs_works`、`tests/test_cloud_inventory.py::test_inventory_cleanup_failure_does_not_remove_works_for_failed_sha`、`tests/test_cloud_inventory.py::test_inventory_cleanup_unconfigured_fails_closed`、`tests/test_cloud_inventory.py::test_frontend_inventory_labels_and_cleanup_flow_contract`、`frontend/tests/CloudInventory.spec.ts`
- INTERACT-BR-001 小程序互动数据匿名汇总：只按作品 id 记录点赞/喜欢/收藏/评分次数与用户标签，不含用户身份；用户标签单独存 userTags，不混入作品 tags 权威源（不与 AI 标签混用）。
  - 证据（草案）：`tests/test_interaction_sync.py::test_normalize_cloud_payload_fills_missing_fields`、`tests/test_interaction_sync.py::test_view_record_computes_avg_and_heat`（userTags 独立保留）
- INTERACT-BR-002 云函数 reportInteraction 用 wx-server-sdk 临时凭证读写 meta/interactions.json，源码不含 COS 密钥；事件白名单校验（reaction key/delta、评分 1-5、标签长度），单次上限 100 条，作品条目上限 5000。
  - 证据（草案）：`tests/test_interaction_sync.py::test_normalize_cloud_payload_filters_bad_keys`（workId 白名单）、`tests/test_interaction_sync.py::test_normalize_cloud_payload_fills_missing_fields`（字段规范化）；云函数 node 单测见 verification.md
- INTERACT-BR-003 工作台把云端互动聚合规范化后整表替换落本地 SQLite（interactions.sqlite3），过滤非法 workId、补齐缺字段、去非正值；整表替换保证与云端一致、不残留陈旧作品。
  - 证据（草案）：`tests/test_interaction_sync.py::test_repository_replace_all_clears_stale`、`tests/test_interaction_sync.py::test_run_sync_writes_local`
- INTERACT-BR-004 工作台定时任务：服务启动时立即同步一次，此后每小时一次；守护线程 + 锁防重入；工作台未启动时数据先落云端，启动即补同步。可用 NAIL_MEDIA_DISABLE_SCHEDULER=1 关闭。
  - 证据（草案）：`tests/test_interaction_sync.py::test_scheduler_handle_exists_and_runs`、`tests/test_interaction_sync.py::test_scheduler_is_idempotent_lock`
- INTERACT-BR-005 GET /api/interactions 读取本地互动库（可按 workId 过滤），返回热度（反应+收藏）、平均分与用户反馈标签；手动同步 POST /api/interactions/sync 受 dry-run 与写保护 + 显式授权闸门约束。
  - 证据（草案）：`tests/test_interaction_sync.py::test_get_interactions`、`tests/test_interaction_sync.py::test_manual_sync_real_requires_authorization`
- INTERACT-BR-006 素材详情弹窗展示用户互动热度（喜欢/不喜欢/好看/不好看/收藏/平均分）与独立的用户反馈标签区，明确标注来自小程序匿名汇总、与 AI 识别标签分开；image_sha 按 cloud_<前12位> 映射到作品 id。
  - 证据（草案）：`tests/test_interaction_sync.py::test_frontend_interaction_display_registered`
