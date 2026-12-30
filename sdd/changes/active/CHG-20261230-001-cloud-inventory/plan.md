# 方案 — CHG-20261230-001-cloud-inventory

## 影响分析
- 新增：
  - `nail_media/service/cloud/cloud_inventory.py`：本地全量素材读取、全量对账纯函数、清理候选筛选。
  - `frontend/src/views/CloudInventory.vue`：独立「云端对账」页面。
  - `frontend/tests/CloudInventory.spec.ts`、`tests/test_cloud_inventory.py`。
  - `sdd/changes/active/CHG-20261230-001-cloud-inventory/`（变更集与证据）。
- 修改：
  - `nail_media/api/routers/cloud.py`：新增 `GET /api/cloud/inventory`、`POST /api/cloud/inventory/cleanup`（OpenAPI 75→77；复用 `DeleteConfig/delete_keys`、`run_manifest_sync`）。
  - `scripts/delete_non_finished_from_cloud.py`：改为复用 `cloud_inventory` 中共享纯函数，保持既有 CLI 行为与输出不变。
  - `frontend/src/composables/useWorkspace.ts`：`pages` 增加 `'云端对账'`（`.vue` 中作为独立顶层菜单渲染）。
  - `frontend/src/App.vue`：挂载 `CloudInventory`，支持刷新键与页面刷新事件。
  - `sdd/specs/domains/asset-management/spec.md`、`sdd/specs/index.json`：注册 `CLOUDINV-BR-001..004` 与源/测试路径。
  - `tests/test_package_layout.py`、`tests/test_editing_{api,publication,regression}.py`：契约操作数 75→77。
- 数据库：无新表/迁移；只读 `catalog.sqlite3`、`config/works-source.json`、云端 `meta/deleted_marks.json`。
- 回滚：删除新增文件并还原上述修改；云端清理结果需按备份/历史对象恢复（当前未执行真实云端清理）。

## 技术方案
### 后端纯函数（cloud_inventory）
- `load_local_content_types(db_path)`：沿用旧 CLI 逻辑（manual_tags 优先于 AI v2 标签，缺失=unknown），供 CLI 兼容。
- `load_local_assets(db_path)`：在全量本地素材（含仅人工标签记录）上补充有效 `has_face`（人工覆盖 AI）与 `local_deleted`（`asset_deletion_marks`）。
- `build_inventory(local_assets, remote_keys, works, deleted_marks, prefix)`：
  - 解析 `nails/<64hex>.<ext>` 原图 key，`nails/derivatives/`、`meta/`、非法 key 只计 `cloud_ignored_keys`；
  - 用 `source_shas_of_work` 计算作品引用，用 `shas_from_deleted_marks` 计算云端删除标记；
  - 生成条目：`status ∈ {both_and_in_works, both_not_in_works, local_only, cloud_only}`，清理原因 `non_finished / face_detected / local_deleted / cloud_marked_deleted`；仅 `local_exists && cloud_present && reasons` 为 `cleanup_candidate`；仅云端 `remote_only` 永不候选。
- `select_cleanup_targets(items, requested_shas)`：基于服务端 inventory 重新筛候选；未指定则返回全部候选；请求中非候选 sha（成品、仅云端、derivative key 等）进入拒绝列表；只返回候选的 cloud_keys。

### API
- `GET /api/cloud/inventory`：
  - 未配置凭证：返回 `configured=false`、`hint`、`items=[]` 与本地汇总（不伪造云端状态）；不返回任何凭证。
  - 已配置：`list_remote_keys('nails/')` + `load_local_assets` + `load_source_works` + `fetch_deleted_marks`，返回 `summary/items/prefix/hint`；底层读取异常返回中文 502/503 提示。
- `POST /api/cloud/inventory/cleanup`（`InventoryCleanupInput`: `shas`、`dry_run=True`、`confirm_authorized=False`、`limit=0..5000`）：
  - 未配置凭证 → 400；真实清理先 `ctx.block_in_demo('云端清理')` → `ctx.check_write(request)` → 未显式授权 403；
  - 重新计算 inventory 与候选，限制 `limit` 内 keys，`DeleteConfig(prefix_whitelist='nails/', limit=0)` 受控删除；dry-run 不调用删除接口；
  - 成功条目的 key 交给 `_inventory_manifest_sync`：dry-run 用 `run_manifest_sync(dry_run=True)` 仅预览；真实先判断是否命中 `works-source.json`，命中才剔除并重发 `meta/works.json`；失败条目不参与作品剔除；
  - 响应：`selected/selected_keys/would_delete/deleted/skipped/rejected/failed/manifest_sync`，不修改本地 DB/删除标记。

### 前端
- `useWorkspace.ts` 顶层 `pages` 增加 `'云端对账'`；`App.vue` 渲染独立 `CloudInventory`（不放入 `Media.vue`），刷新按钮对当前页递增 `cloudInventoryRefresh`。
- `CloudInventory.vue`：
  - 统计卡片：本地素材、云端原图、两边都有、只在本地、只在云端、不合格候选、云端已标记删除；内容类型分布中文摘要。
  - 筛选（全部/不合格候选/两边都有/只在本地/只在云端/已上作品清单）与素材编号搜索；表格列：素材编号、本地内容类型（中文标签+来源）、对比结果（中文标签）、作品清单、本地/云端删除标记、清理建议（中文原因）。
  - 操作：全选不合格候选/清空选择；预览清理（dry-run）；确认清理（需勾选「我已确认有权删除这些云端图片」+ `ElMessageBox.confirm` 二次确认，提示云端图片清理不可撤销）；展示清理/跳过/失败/拒绝与作品清单联动结果；真实清理后重新加载对账。
  - 未配置凭证、加载中、空数据、加载/清理失败均有中文提示；不展示原始响应文本/JSON。

## UI 验收清单（ui-standards）
- UI-001/003：汇总用指标卡，数据用 `el-table` + `el-tag`，状态/内容类型/清理原因全部映射中文；空数据明确显示「暂无对账数据」，加载中显示「正在加载云端对账…」。
- UI-004：清理结果展示预览/实际状态、删除数量、跳过/失败/拒绝数量、作品清单联动剔除与剩余数量；区分预览与真实完成，不将未完成展示为成功。
- UI-006..010：只展示对账需要的业务字段（素材编号、内容类型、对比结果、清单/标记状态、清理建议）；不展示原始 JSON、日志、凭证、模型参数等技术字段；删除 danger 操作有授权复选框与二次确认。
- 字段映射：`finished→美甲成品`、`process→过程图`、`product→商品图`、`unrelated→无关图片`、`unknown→未知`；`manual/ai/missing→人工标签/AI 标签/无标签`；状态与原因见组件 `*_LABELS`。
- 例外：无原始 JSON/日志展示区；错误只展示后端中文 `detail` 或兜底中文提示。

## 风险
- 真实 COS 读取/删除未在本机执行（缺生产凭证与授权），仅通过 fake client 验证契约与流程。
- 本地素材数量大时一次返回全部条目，表格需 `max-height` 滚动；后续如规模继续增长可加分页。
- 清理会同步剔除作品清单并重发 works.json，真实操作前需确认已备份/可回滚云端对象。
