# HTTP 契约（新增 /api/editing）
统一 JSON；错误 detail={code,message,retryable}；写接口调用 ctx.check_write；未知字段拒绝。列表 limit 1..100 offset>=0，返回 {items,total,limit,offset}。ID 为 UUID；sha 为64位小写 hex。所有时间 UTC。
|方法路径|请求|响应/状态|
|---|---|---|
|GET /capabilities|无|200 {tools:[{id,version,available,reason}],enabled}|
|POST /recipes|{name,recipe}|201 {id,version,recipe}|
|GET /recipes|分页|200 列表|
|POST /tasks|{source_shas:[sha],recipe_id,request_key,parent_id?,force:false}|202 {id,status,runs:[id]}；同键同内容返回原任务，异内容409|
|GET /tasks|分页,status?|200 列表|
|GET /tasks/{id}|无|200 task+run+step摘要|
|POST /tasks/{id}/cancel|{}|202；终态409|
|POST /runs/{id}/retry|{request_key}|202；仅失败/取消，成功步骤校验后复用|
|GET /assets/{sha}/derivatives|分页|200 列表|
|GET /derivatives?review_status=APPROVED&source_sha=&limit=&offset=|分页/过滤|200 只读列表（含 recipe_name、publication_status；非法参数 422；功能关闭 503）|
|GET /derivatives/{id}/image|无|200 image/webp 等；只允许 repo 解析路径|
|POST /derivatives/{id}/review|{decision:APPROVED或REJECTED,reason?}|200；发布中409|
|POST /derivatives/{id}/publish|{work_id,slot,dry_run:true,confirm_authorized:false,expected_manifest_sha?}|200 preview 或 publication；真实发布必须 digest|
|POST /publications/{id}/rollback|同发布授权字段|200 preview 或结果|
422 参数/recipe无效；404 未知资源；403 写保护/授权；409 状态冲突/删除标记/资源冲突；503 feature off 或模型不可用。无任意路径、URL、命令输入。真实云操作额外授权。更新现有 HTTP 契约基线以实际 OpenAPI 为准，不硬编码旧计数。
