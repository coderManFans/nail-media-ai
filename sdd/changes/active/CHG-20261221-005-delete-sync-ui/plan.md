# 计划：工作台前端删除联动作品清单

## 目标
把 CLI 已有的 `--sync-manifest` 删除联动能力暴露到工作台前端删除区。用户在前端一次删除即可完成「删云端对象 + 从权威源剔除作品 + 重发 works.json」，小程序下次启动自动生效，无需命令行、无需提审。

## 非目标
- 不执行真实云端删除/发布（默认 dry-run，用户显式授权才写）
- 不改动小程序端代码（DYN-BR 链路不变）
- 不改变 CLI `delete_from_cloud.py --sync-manifest` 的既有行为，复用同一套纯函数
- 不改动评分/收藏/互动等本地用户数据

## 采用方案
1. **后端** `nail_media/api/routers/cloud.py`：
   - `CloudDeleteInput` 增加 `sync_manifest: bool = False`（默认关闭，向后兼容）。
   - 抽出可注入函数 `run_manifest_sync(keys, *, authorized, dry_run) -> dict`：读权威源 → 按 sha 剔除 →（真实时写回源文件 + 发布 works.json）/（dry-run 仅返回预览数）。测试用 monkeypatch 替换，绝不联网。
   - `cloud_delete` 路由：仅当 `result.deleted`（真实）或 `result.would_delete`（dry-run）有值时，且 `sync_manifest=true`，计算实际受影响 key（排除 failed/rejected，尊重 limit）调用 `run_manifest_sync`，结果并入响应 `manifest_sync` 字段。
   - 授权闸门：真实删除沿用 `ctx.check_write(request)` + `confirm_authorized`（403）；dry-run 不受限。
2. **前端** `frontend/src/views/CloudUpload.vue`：
   - 删除区新增 `syncManifest` ref（默认 `true`）、`syncInfo` 状态。
   - `runDelete` 请求体带 `sync_manifest`；二次确认文案改为「同步更新云端作品清单，小程序下次打开自动生效」。
   - 结果区展示 `manifest_sync`：dry-run 显示 would_remove_works/remaining，真实显示 removed_works/remaining/发布状态。
   - 删除过时文案「静态清单」「重新提审」。

## 关键设计
1. **只删成功项**：联动只按 `deleted` key 的 sha 剔除，failed/rejected 不参与（SYNC-BR-003），避免云端对象还在却从清单消失导致「有效图被误下架」。
2. **权威源唯一**：复用 `config/works-source.json` 作为唯一权威源（DYN-BR-001），联动写回该文件后发布，与 CLI 联动共享同一份数据，避免两套源漂移。
3. **可测性**：`run_manifest_sync` 为可注入函数，测试 monkeypatch 成假实现，验证参数传递与结果并入；真实文件/网络行为由 CLI 联动的既有测试与真实 dry-run 守护。
4. **安全闸门分层**：删除闸门（DEL-BR-001）+ 发布闸门（DYN-BR-002）仍然生效，前端 sync 勾选不能绕过授权。

## 影响范围
- 修改 `nail_media/api/routers/cloud.py`
- 修改 `frontend/src/views/CloudUpload.vue`
- 修改 `sdd/specs/domains/asset-management/spec.md`（注册 SYNC-BR-001..004）
- 新增 `tests/test_cloud_delete_sync.py`
- 修改 `frontend/tests/CloudUpload.spec.ts`

## 风险
- 无真实凭证环境的端到端联动无法验证；只验证 API 参数传递与纯函数（CLI 联动已真实 dry-run 过）。
- 前端默认勾选 sync 后，用户若只想删云端对象保留清单需手动取消勾选；通过勾选框与说明文案提示。
