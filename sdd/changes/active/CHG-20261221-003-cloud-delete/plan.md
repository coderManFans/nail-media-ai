# 计划：云端图片受控删除与工作台删除入口

## 目标
补齐「上传」的反向能力：在工作台里查看云端对象、识别孤儿、按白名单受控删除，并把删除包装成菜单里的可视化操作。让用户在本地删图后，能手工触发云端同步删除（由于小程序端是静态清单，仍需单独改清单并重新提审，本次不直接改写小程序项目）。

## 非目标
- 不执行任何真实云端删除（默认 dry-run 验证；真实删除需用户显式授权并在有凭证环境执行）
- 不直接改写小程序项目里的 `utils/cloud_works.js`（跨仓库，独立变更）
- 不新增登录/用户体系
- 不改变 CHG-001 的上传筛选规则与 CHG-002 的上传接口

## 采用方案
1. **工具层** `nail_media/tool/cloud/cos_uploader.py` 增补：
   - `CosClientProtocol` 增加 `list_keys(prefix)` 与 `delete_object(key)`。
   - `DeleteConfig`（dry_run / authorized / max_retries / retry_interval / prefix_whitelist / limit）与 `DeleteResult`（deleted / skipped / would_delete / rejected / failed）。
   - `delete_keys(keys, client, config)`：仅处理白名单前缀内的 key；dry-run 不调用删除接口；失败有限重试、超限记 failed 并继续；结果可统计。
   - `diff_orphan_keys(remote_keys, manifest_keys)`：纯函数，返回云端有而清单无的孤儿 key（差集）。
   - 真实 `_Client` 增加 `list_keys`（COS list_objects 分页取 Key）与 `delete_object`（COS delete_object）。
2. **CLI** `scripts/delete_from_cloud.py`：`--mode explicit|orphans`、`--key`（可多次）、`--dry-run`、`--confirm-authorized`、`--limit`；孤儿模式先列云端 key 再与 manifest 作差集；真实删除必须显式授权，否则退出码 2。
3. **后端路由** `nail_media/api/routers/cloud.py` 增加：
   - `GET /api/cloud/objects`：只读，返回云端 key 列表并标注是否为孤儿（与 manifest 差集）；凭证未配置时返回明确状态而非报错。
   - `POST /api/cloud/delete`：body 含 `keys`、`dry_run`、`confirm_authorized`、`limit`；真实删除走 `ctx.check_write` + 显式授权闸门；复用 delete_keys。
4. **前端** `frontend/src/views/CloudUpload.vue` 增加删除区：展示云端对象表（标注孤儿）、勾选 key、二次确认、`确认删除` 与 `预览删除` 按钮、结构化结果（已删/跳过/拒绝/失败）。沿用 UI 规范：中文、表格展示、危险操作二次确认、失败原因可见。

## 关键设计
1. 白名单前缀：删除只接受 `nails/` 前缀下的 key，防止误删桶内其他对象（DEL-BR-002）。
2. 授权闸门分层：工具层要求 `authorized=True`，路由层再叠加 `check_write` + `confirm_authorized`（纵深防御，DEL-BR-001）。
3. 差集纯函数：孤儿识别与网络解耦，可独立测试（DEL-BR-003）。
4. 可测性：路由通过 monkeypatch `cloud.list_remote_keys` / `cloud.run_delete` 注入 fake，不依赖真实凭证/网络。

## 影响范围
- 修改 `nail_media/tool/cloud/cos_uploader.py`
- 修改 `nail_media/api/routers/cloud.py`（新增 2 个 HTTP 操作，契约操作数 43→45）
- 新增 `scripts/delete_from_cloud.py`
- 修改 `tests/test_package_layout.py`（操作数断言 43→45）
- 新增 `tests/test_cloud_delete.py`、`tests/test_cos_delete.py`
- 修改 `frontend/src/views/CloudUpload.vue`、`frontend/tests/CloudUpload.spec.ts`

## 风险
- 无真实凭证与云端对象，真实删除路径无法端到端验证；只验证 status / objects / dry-run / 授权闸门 / 差集。
- 小程序端静态清单不会自动更新，删除后若不同步改清单并提审，线上仍会显示裂图；已在文档与 UI 提示中说明。
- 删除为不可逆操作，UI 强制二次确认且默认 dry-run。
