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
  - 登录态判定以**平台会话 cookie 是否存在**为准（小红书 `web_session`、抖音 `sessionid/sessionid_ss`、TikTok 同抖音），
    只做 `length(encrypted_value) > 0` 的存在性判断；**不得读取、记录或展示任何 Cookie 值**，也不得把 cookie 名称清单写入日志或接口
    （`nail_media/service/collection/sessions.py`）。仅有 profile 目录**不等于**已登录（浏览器启动过就会留下目录）。
  - 登录可由界面直接拉起：`POST /api/collection/sessions/{platform}/login` 生成"只登录不采集"脚本交给 MediaCrawler
    的 `uv run python` 执行，脚本内必须显式设置 `config.PLATFORM`（其默认值为 `xhs`，漏设会把登录态写进错误 profile）；
    `DELETE` 同路径取消；进程结束后回收子进程并删除临时脚本（避免僵尸进程导致"永远显示登录中"）。

- COL-BR-003 关键词发现（小红书/抖音）：
  - 任务只填 `keyword` 且无 `input` 时判定为 `search` 模式，保存为 `mode="search"`；与本地导入、指定内容互斥。
  - 执行必须已登录（`session_present`），未登录返回 409/`blocked`，不得静默跳过。
  - 抖音按页 10 条、小红书按页 20 条抓取，`limit` 只约束入库条数；下载量可以大于入库量，界面必须说明。
  - 采集后默认执行 `frames → cluster → primary_tags`（抖音以视频为主，不抽帧就没有可打标图片），
    打标需排空当前全部待打标素材（单轮上限 400）。
- COL-BR-004 采集节奏与风控：
  - 每个访问平台的任务都带 `sleep_seconds`（1–60，默认 6），实际生效于 MediaCrawler 的翻页间隔；
    实现方式为 `paced_runner` 生成的入口脚本，脚本必须写在本地运行目录，不得写入 MediaCrawler 仓库。
  - 同一平台在 `cooldown_minutes`（默认 15，0 豁免）内只允许一次真实采集；被拦下返回 `blocked` + `cooldown`，
    并且不得占用/污染任务执行状态。本地导入与链接清单不受限流。
  - 社交平台默认显示浏览器（CDP 真浏览器），因为无头模式会削弱上游的反检测能力；任务可显式关闭。
  - 节奏必须是随机化的：起步 0–12 秒随机等待，翻页间隔在 0.8–1.8 倍之间抖动，避免固定节拍。
  - 连续空结果/失败会把冷却翻倍（15→30→60→120，封顶 240 分钟），成功一次清零；另外每平台每 24 小时
    最多 6 次真实采集（可配置），超限返回 `blocked/daily_cap`。
  - 实时采集失败不得自动重试（自动重试等于连环请求），重试只能由人在冷却结束后发起。
  - 冷却状态必须在执行前暴露给界面（`cooldown_seconds`/`cooldown_strikes`），界面据此禁用"立即执行"。

- COL-BR-005 采集必须记录访问链接：
  - 小红书/抖音导入的每个素材都要记录其来源帖子链接（写入 `collection_asset_events.source_url`，
    与 `imported_posts.payload.source_url` 一致）。
  - 采集历史事件记录本次访问地址 `access_url`：关键词任务为平台搜索页，指定内容任务为帖子链接列表。
  - `/api/assets` 必须返回 `source_url`，界面可点击打开原帖；没有链接时不得展示伪造或空壳链接。

- COL-BR-006 TikTok 关键词搜索（真实浏览器，不逆向签名）：
  - TikTok 的 web 搜索接口需要 `msToken` + `_signature`，yt-dlp 的列表/标签提取器已被上游标记
    `broken`（`No working app info is available`）；因此不得用签名逆向或列表接口作为实现基础。
  - 实现方式：用已登录的真实浏览器打开 `https://www.tiktok.com/search?q=<关键词>`，只读取渲染出的
    `/@user/video/<id>` 链接并去重，再交给现有 `run_batch`（yt-dlp 单视频下载）。
  - 节奏必须随机化并限量：起手 1.5–3.0 s，滚动间隔 1.2–2.8 s，滚动距离随机，滚动次数与总时长有上限。
  - 命中风控特征（`verify to continue` / `unusual traffic` / `captcha` / `请完成验证` 等）立即停止，
    结果记为 `verification`（需要安全验证），不得自动重试、不得继续滚动。
  - 命中登录墙（`Log in to search for popular content`）返回 `blocked/login`，不得当成"没有结果"。
  - 页面既没有结果也没有登录墙（空壳页，正文 < 400 字符）返回 `unrendered`，映射为
    `verification`，不得报成"没有新增素材"。
  - 搜索只负责发现链接；下载、抽帧、打标必须复用既有链路，不得为 TikTok 另建一套。

- COL-BR-007 TikTok 的登录与两条采集路径：
  - TikTok 有两种合法路径且互斥：关键词搜索（需要登录）与视频链接清单（离线，不需要登录）。
    只填关键词 → `mode="search"`；填了 JSON 清单 → `link_list`。
  - TikTok 登录由本仓库的 Playwright 模块完成（MediaCrawler 没有 TikTok 实现），
    登录态判定仍只看 profile 里 `sessionid`/`sessionid_ss` 是否存在，不读取其值。
  - 未登录时不得开浏览器：登录校验必须发生在启动浏览器之前。
  - 允许一次性从本机日常 Chrome 导入 TikTok 会话（只读 Chrome cookie 库 + macOS 钥匙串，
    只导 TikTok 域名白名单，会话文件权限 0600，不打印任何 cookie 值）；导入不得修改 Chrome 的文件。
