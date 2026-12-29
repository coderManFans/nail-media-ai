# Plan — CHG-20261224-007

1. 后端 `/api/assets` 增加 `content_type` 查询参数与 SQL 过滤，人工标签优先。
2. 前端 `useEditing.loadAssets` 固定传入 `content_type=finished`，默认状态改为全部状态，并在素材列表标题提示仅显示美甲成品。
3. 新增后端过滤测试与前端请求参数测试，更新 UI 文案断言与 HTTP 契约计数。
