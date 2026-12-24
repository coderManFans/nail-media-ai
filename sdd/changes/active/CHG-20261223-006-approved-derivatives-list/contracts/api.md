# API 契约（CHG-20261223-006 扩展）

| 方法/路径 | 参数 | 响应 |
|---|---|---|
| GET /derivatives?review_status=APPROVED&source_sha=&limit=&offset= | 分页/过滤 | 200 只读列表（含 recipe_name、publication_status；非法参数 422；功能关闭 503） |
