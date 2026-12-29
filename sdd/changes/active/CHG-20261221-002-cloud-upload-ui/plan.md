# 计划：工作台新增云端上传菜单页

## 目标
把 CHG-001 的 COS 上传能力从命令行包装成工作台菜单里的可视化页面，用户不必敲命令即可查看待传清单、预览 dry-run 并触发上传。

## 非目标
- 不执行真实云上传（环境未开通、无凭证，无法验证）
- 不改造小程序端代码（独立变更）
- 不新增登录/用户体系
- 不改变 CHG-001 的筛选规则与上传器逻辑，只复用

## 采用方案
1. **后端路由** `nail_media/api/routers/cloud.py`：
   - `GET /api/cloud/status`：返回 `{configured, eligible_count}`；凭证只判定是否齐全，绝不回传密钥值。
   - `POST /api/cloud/upload`：body 含 `dry_run`、`confirm_authorized`、`limit`；
     `check_write(request)` 做写保护；真实上传要求 `confirm_authorized=true`（否则 403）；
     dry-run 要求 `confirm_authorized` 可省略；limit 限制处理条数；复用 export_manifest + cos_uploader。
2. **前端菜单页** `frontend/src/views/CloudUpload.vue`：
   - 顶部展示凭证状态（已配置/未配置 + 提示）与合格图数量；
   - 「预览（dry-run）」按钮与「开始上传」按钮（需勾选授权确认）；
   - 结果区展示 would_upload / uploaded / skipped / failed。
   - 在 `useWorkspace.ts` 的 `pages` 加入「云端上传」，App.vue 引入并挂载。
3. **注册路由**：application.py 的 ROUTERS 加入 cloud。

## 关键设计
1. 凭证零泄露：状态接口只回布尔，密钥永不进 HTTP 响应（延续 COS-BR-002 / CON-004）。
2. 写保护复用：上传 POST 走 `ctx.check_write(request)`，与现有写操作一致。
3. 授权闸门：真实上传必须显式 `confirm_authorized`，防误传未授权素材（延续 CHG-001 的授权前置）。
4. 可测性：路由通过 `app.dependency_overrides` 或直接调用注入 fake 上传函数，不依赖真实凭证/网络。

## 影响范围
- 新增 `nail_media/api/routers/cloud.py`
- 修改 `nail_media/api/application.py`（注册路由）
- 新增 `tests/test_cloud_router.py`
- 新增 `frontend/src/views/CloudUpload.vue`、`frontend/tests/CloudUpload.spec.ts`
- 修改 `frontend/src/composables/useWorkspace.ts`、`frontend/src/App.vue`

## 风险
- 云开发环境未开通、无凭证，真实上传路径无法端到端验证；只验证 status 与 dry-run 与授权闸门。
- 前端 dist 为预构建产物，需重新 build 才能在只读托管下生效。
