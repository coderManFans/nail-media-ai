# 技术方案：工作台删除标记同步与永久删除

## 目标
统一两端删除语义：工作台侧删除即永久删除；小程序后台删除为带标记的软删除，工作台看到标记后可永久删除。

## 非目标
- 不改云函数 deleteWork 的删除逻辑（已在 CHG-20261222-001 完成）。
- 不执行真实云端删除/发布（需用户显式授权）。

## 数据流
1. 工作台删除：`POST /api/cloud/delete` 删云端对象 + `sync_manifest` 联动剔除权威源并重发 `meta/works.json`，小程序下次启动下架。
2. 小程序后台删除：云函数删云端图 + 剔除 works.json + 追加 `meta/deleted_marks.json`（软删除标记）。
3. 工作台拉取标记：`GET /api/cloud/deleted-marks` 从公有读直链拉标记，去重忽略无效 sha，对照权威源列出待永久删除作品。
4. 工作台永久删除：`POST /api/cloud/permanent-delete` 剔除权威源 + 重发 works.json + 清理云端残留 + 消费标记。

## 文件变更
- `nail_media/service/cloud/works_manifest.py`：新增 `consume_deleted_marks`、`works_pending_permanent_delete` 纯函数。
- `nail_media/api/routers/cloud.py`：`fetch_deleted_marks`、`put_json`、`run_permanent_delete` + 两条新路由。
- `frontend/src/views/CloudUpload.vue`：删除标记展示、待永久删除列表、永久删除入口与结果展示。
- `tests/test_workbench_permanent_delete.py`：9 个测试（纯函数 + API 契约 + 前端静态契约）。
- `sdd/specs/domains/asset-management/spec.md`：注册 PERMDEL-BR-001..004。

## 安全闸门
- 真实永久删除必须经 `ctx.check_write(request)` 与 `confirm_authorized`。
- dry-run 不写权威源、不写云端、不删对象。
- 云端残留对象只删远端仍存在的 key，限定 `nails/` 白名单。
- 凭证只从环境变量读取，响应不回传任何密钥。

## 回滚
- 权威源与 works.json 的写入为覆盖写，回滚需从 git 取回 `config/works-source.json` 并重新发布 works.json。
- 已消费的删除标记不可恢复；永久删除本身不可撤销，故前端要求二次确认。
