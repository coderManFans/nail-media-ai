# 计划：TikTok 关键词搜索

## 目标
让 TikTok 任务可以「按关键词搜索」，同时保留原来的「视频链接清单」，两条路径互斥且都在界面上如实呈现。

## 为什么不用官方接口 / 为什么不让 yt-dlp 抓列表

| 方案 | 结论 | 证据 |
|---|---|---|
| TikTok web 搜索接口 `/api/search/item/full/` | 需要 `msToken` + `_signature`，签名一变全废 | 开源实现 Evil0ctal/Douyin_TikTok_Download_API `src/dtk/platforms/tiktok/params.py`：「`msToken` and `_signature` are not built here ... The signing layer owns them now.」 |
| yt-dlp 的 tag/列表提取器 | 上游已标记 broken | 本机实测 yt-dlp 2026.11.23：`.../tag/nailart` → `No working app info is available`，警告 `marked as broken` |
| yt-dlp 单条视频 | 可用 | 本机实测 `--simulate https://www.tiktok.com/@_/video/7106594312292453675` → rc 0，时长 24s |
| TikTok 搜索页（未登录） | 需要登录 | 本机实测标题 `Log in | TikTok`，正文 `Log in to search for popular content`，抓到 0 条视频链接 |

## 采用方案
真实浏览器 + 已登录 profile（与抖音/小红书同样的思路：让浏览器自己完成签名与指纹），只取渲染出的视频链接，
再交给现有 `run_batch`（yt-dlp 单视频下载 → 抽帧 → 打标）。风控等价于人在浏览。

## 关键设计
1. **不新增签名/接口逆向代码**：没有 `_signature`、没有 `X-Bogus`、没有 msToken 生成，避免长期维护签名的漏洞。
2. **人类节奏**：起手随机 1.5–3.0 s，滚动间隔随机 1.2–2.8 s，滚动距离随机，最多 10 次滚动，总预算 150 s。
3. **风控信号即停**：命中 `verify to continue` / `unusual traffic` / `captcha` / `请完成验证` 等立即返回
   `risk_control`，由失败策略映射为「需要安全验证」，不自动重试（`collection_admin` 对实时任务本来就不重试）。
4. **登录墙单独识别**：返回 `login_required` → 任务状态 `blocked` + 中文提示「登录已失效或未登录」。
5. **登录走我们自己的模块**：MediaCrawler 没有 TikTok，`login_runner` 增加 `PY_MODULES` 分支，
   用本仓库解释器起 `nail_media.tool.tiktok.tiktok_login`，复用同一套日志/取消/状态机制。
6. **登录态判定不变**：`sessions` 仍然只看 profile 里的 `sessionid` cookie 是否存在（不读值），
   profile 目录仍是 `browser_data/tiktok_user_data_dir`，所以界面上的登录状态与闸门零改动。
7. **离线路径不受影响**：链接清单模式不打开浏览器，`run_batch` 照旧。

## 影响范围
- 新增：`nail_media/tool/tiktok/tiktok_browser.py`、`tiktok_login.py`
- 修改：`nail_media/task/orchestrator.py`、`nail_media/service/collection/{sessions,login_runner}.py`、
  `nail_media/api/routers/collection.py`、`frontend/src/views/Collection.vue`
- 不变：`run_batch`、`tiktok_discovery`、素材/标签/搜索链路、数据库结构

## 验收
见 `acceptance.feature`；真实运行证据见 `evidence.md`。
