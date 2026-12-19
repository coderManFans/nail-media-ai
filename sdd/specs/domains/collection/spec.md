# collection
状态：DRAFT / 未完整审计
目标范围：授权采集及导入；百度图片、抖音、小红书、TikTok；不承诺所有平台关键词自动发现。
当前实现线索见索引；存在代码不等于验收通过。待补充稳定规则ID、验收场景、实际行为差异及验证证据。

## V0.3.1 目标规则（待验证）
- COL-BR-001 区分采集入口和来源域名；记录下载尝试、成功、失败及原因，单素材403不阻断其他合法素材。
- COL-BR-002 采集前置条件是**平台登录态**，不是"勾选授权确认框"：
  - 小红书、抖音必须登录（本项目通过 MediaCrawler 扫码登录，登录态位于 `browser_data/<platform>_user_data_dir`）；
  - TikTok 关键词搜索需要登录态，当前支持的"链接清单"模式不需要；
  - 百度图片为公开检索，不需要登录；
  - 未登录时 `POST /api/jobs`（kind=collection）与 `POST /api/collection/scheduler/start` 必须返回 409 并给出中文可读原因与操作建议；
  - 登录态检测只判断会话目录是否存在与更新时间，**不得读取、记录或展示任何 Cookie 内容**（`nail_media/service/collection/sessions.py`）。
