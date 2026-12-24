# 关键词采集防风控：节奏控制与冷却闸门（2026-12-19）

负责人：抖音已登录，手动执行任务，要"尽量避开风控"。

## 一、为什么默认显示浏览器才是"更安全"

MediaCrawler 自己在 `config/base_config.py` 里写明：

- `ENABLE_CDP_MODE = True`：用你本机 Chrome 的 CDP 模式，
  "真实浏览器环境…大幅降低被风控检测的风险"；
- `CDP_HEADLESS` 注释："某些反检测功能在无头模式下可能无法正常工作"。

所以上一轮"默认无头、不弹窗"对**反检测是负优化**。现在改成：

| 场景 | 默认 |
|---|---|
| 小红书 / 抖音（社交平台） | **显示浏览器**（CDP 真浏览器） |
| 任务显式 `show_browser=false` | 后台静默 |
| 百度图片（icrawler，无浏览器） | 不涉及 |

UI 文案同步改为"社交平台建议保持显示…比无头模式更不容易被风控识别"。

## 二、翻页间隔可控（6 秒默认）

MediaCrawler 的 `CRAWLER_MAX_SLEEP_SEC` 没有命令行参数，只能改它的 `base_config.py`。
我们不去改别人的仓库，而是走 `nail_media/service/collection/paced_runner.py`：

1. 生成入口脚本到**我们自己的**运行目录 `runtime/media-library/collection-logs/_nail_media_crawl.py`
   （不落进 MediaCrawler 仓库，不会造成 git 脏文件）；
2. `uv run python <脚本>`，`cwd` 仍是 MediaCrawler、`PYTHONPATH` 指向它，用它的环境与依赖；
3. 脚本内先 `await parse_cmd()` 走它原本的参数解析，**解析完**再
   `config.CRAWLER_MAX_SLEEP_SEC = float(os.environ["NAIL_MEDIA_CRAWL_SLEEP"])`；
4. 用它的 `CrawlerFactory` 起同一个 crawler，其余行为与 `main.py` 一致。

任务字段 `sleep_seconds`（1–60，默认 6）经环境变量传入，实测日志出现
`Sleeping for 8.0 seconds after page 1`，说明真的生效。

## 三、同平台冷却闸门（默认 15 分钟）

手动执行真正的风险不是"一次抓多少"，而是"不满意就再点一次"。

- `nail_media/service/collection/pacing.py`：按平台记录上一次**真正发请求**的时间
  （`runtime/media-library/collection-logs/last-run-<platform>.json`）；
- 冷却期内 `collection_admin.run` 直接返回 `blocked/cooldown`，中文提示
  "距上次采集不足 N 分钟，为避免风控本次不执行；约 N 分钟后再点'立即执行'"；
- 闸门放在**占用任务之前**，被拦下不会把任务卡成"正在执行"；
- 本地导入 / 链接清单不参与限流（它们不访问平台）；
- 任务字段 `cooldown_minutes`（0–240，默认 15），设 0 可临时豁免排查问题。

## 四、实测

| 项 | 结果 |
|---|---|
| 新任务 | `抖音-冬季日系圣诞美甲`（keyword=冬季日系圣诞美甲, limit=10, 手动执行, sleep 8s, 冷却 30 分钟, 显示浏览器） |
| 节奏生效 | 沙箱 `圣诞美甲` limit 1：107.6 秒，日志 `Sleeping for 8.0 seconds after page 1`，1 篇 / 8 张图 / 0 视频 / success |
| 关键词命中 | `冬季日系圣诞美甲` → "圣诞预备备🎄爆闪圣诞树雪花款 #圣诞美甲"（沙箱 2 篇 / 9 张图 / 41.8 秒） |
| 临时脚本位置 | `runtime/media-library/collection-logs/_nail_media_crawl.py`，MediaCrawler 仓库无新增文件 |
| 真实库 | 未写入（全部在 /tmp 沙箱，已删除） |

## 五、限制

1. 抖音搜索按页固定 10 条，抓取量 ≥ 入库量；关键词越长命中越少，可能需要换更短的关键词。
2. 冷却只拦"同一平台的连续采集"，不同平台互不影响。
3. 显示浏览器会占用一台 Chrome 窗口（CDP 会复用你已开的 Chrome），不建议在演示时跑。

## 六、程序侧再加的三道闸（本轮）

负责人点"立即执行"后要求"从程序上降低被封控概率"，除节奏与冷却外再加：

| 措施 | 实现 | 为什么 |
|---|---|---|
| 起步随机 + 翻页抖动 | 入口脚本 0–12 秒随机起步，`asyncio.sleep` 包裹：对"翻页间隔"那次调用乘 0.8–1.8 随机倍数 | 固定 8 秒的节拍本身就是机器特征 |
| 冷却自动翻倍 | `pacing.record_outcome`：空结果/失败 strikes+1，窗口 = 15 × 2^strikes（封顶 240 分钟），成功清零 | 空结果通常意味着平台已在限流，立刻再试只会更深 |
| 每日上限 | 每平台滚动 24 小时最多 6 次真实采集（`NAIL_MEDIA_COLLECTION_DAILY_CAP`），超限 `blocked/daily_cap` | 一天里反复点才是账号被标记的主因 |
| 实时采集不自动重试 | `collection_admin` 中 `mode in (detail, search)` 时禁用重试 | 原来的"失败重试 3 次"等于连环请求，是反效果 |
| 冷却前置可见 | `GET /api/collection/sessions` 返回 `cooldown_seconds`/`cooldown_strikes`；界面把"立即执行"变灰为"冷却中"并给出原因 | 不让用户先点一次被拒，等于少发一次请求 |

本地导入 / 链接清单不参与任何限流（不访问平台）。

验证：pytest 542 passed（冷却翻倍、每日上限、24h 窗口、实时不重试、抖动脚本语法与内容）、
vitest 33 passed（冷却时按钮显示"冷却中"且点击不发请求）。
