# 采集：按关键词发现内容（小红书/抖音）

时间：2026-12-19 20:18–20:20
目的：负责人要求"按关键词自动发现美甲内容"，否则实时采集只能靠手工贴链接，不可用。

## 实现

| 位置 | 变化 |
|---|---|
| `nail_media/tool/crawler/mediacrawler_runner.py` | 新增 `search()`：`--type search --keywords <kw> --start 1 --crawler_max_notes_count N --get_media true --save_data_option jsonl`；与 detail 共用 `_base_command()` / `_import()`，避免两份命令漂移 |
| `nail_media/task/orchestrator.py` | `execute()` 按任务推断 `detail` / `search`，两种都要先过登录校验 |
| `nail_media/service/collection/sessions.py` | 新增模式 `search`（属于 `LIVE_MODES`，不免登录）；`task_mode()` 在"有关键词、无导入目录"时判定为 search |
| 接口 | 保存时：有 `specified_ids` → `mode=detail`；小红书/抖音仅有关键词 → `mode=search`；关键词与导入目录同时填写 → 422 |
| 前端 | 小红书/抖音采集方式三选一：关键词发现 / 实时采集（指定内容）/ 本地导入；列表新增"采集方式"列 |

## 真实运行（沙箱，非真实素材库）

命令：`search({"platform":"xiaohongshu","keyword":"美甲","limit":3}, "/tmp/nail-search-sandbox")`

| 项 | 结果 |
|---|---|
| 耗时 | 95.1 秒 |
| 状态 | `success` |
| 导入 post / image / video | 3 / 6 / 6 |
| 错误 | 无 |
| 落库位置 | `/tmp/nail-search-sandbox`（沙箱，11 MB），真实库未写入 |

抓到的内容（标题）确认与美甲相关：
`是谁还没涂到复古红🩸` / `碎钻 美女感紫豹💜` / `水水润润 水光碎钻星`

真实库校验：`image_tags` 最新写入时间为 04:32（本次运行 20:18 之后无新增），
`integrity_check=ok`；本次沙箱运行没有写入真实素材库。

## 已知限制（已写进界面与文档）

1. 小红书搜索按"页"返回 20 条，上游会把 `CRAWLER_MAX_NOTES_COUNT` 抬到 20，
   所以**实际抓取条数可能大于导入条数**（导入受任务 `limit` 限制，≤20）。
2. 抖音 `search` 同样可跑，但当前抖音登录态已失效，未做真实运行验证。
3. 关键词搜索依赖登录态；未登录时任务返回 `blocked` + 诊断码 `login`，不会静默跳过。
4. 内容相关性由平台搜索决定，我们只做 URL/ID 校验与去重，没有额外语义过滤。

## 补充：点"立即执行"会弹出浏览器（2026-12-19 20:25）

负责人反馈：点"立即执行"弹出新浏览器窗口（Chrome 顶部提示"自动测试软件正在控制 Chrome"）。

原因：MediaCrawler 的 `HEADLESS = False` / `CDP_HEADLESS = False` 且 `ENABLE_CDP_MODE = True`，
默认用真实 Chrome（CDP）跑；我们的命令行原本固定 `--headless false`，所以每次都弹窗。

处理：默认改为后台静默（`--headless true`），任务表新增"运行时显示浏览器"开关
（默认关；排查风控/验证码时手动打开 → `--headless false`）。登录引导仍然可见浏览器
（扫码必须看得见），只影响 detail/search 的采集运行。

真实验证（沙箱 `/tmp/nail-headless-test`）：`--headless true` + 关键词"美甲" limit 2
→ `Xhs Crawler finished`，生成 `search_contents_2026-12-19.jsonl`，无浏览器窗口弹出。

顺带修了一个测试污染问题：`test_collection_live_task` 之前用真实素材库根目录，
本机真有采集任务在跑时会撞上生产锁（409），现在改用独立临时根目录（`NAIL_MEDIA_ROOT`）。

## 负责人真实运行（2026-12-19 20:21–20:33）

任务 `xhs-import`（改成了关键词发现：`冬季美甲,圣诞美甲,最新款式`，limit 10）：

| 项 | 结果 |
|---|---|
| 采集 | `success`，posts 10 / images 26 / videos 19 / duplicates 0 / errors 0 |
| 耗时 | 20:21:47 开始，20:33:43 结束（约 12 分钟） |
| 加工 | frames 1.5s / cluster 0.5s / **primary_tags 94.6s** / recommendation 0s / index 5.2s，全部 success |

发现的缺陷：中途重启了接口，`local-job.json` 里的进程句柄丢失，`GET /api/jobs` 一直返回
`state=unknown`（任务其实已经成功）。已修：进程存活 → running；已退出 → 从
`collection-history.jsonl` 取本次运行（按 `started` 对齐）的结论；采集类没有历史时如实报
`finished`（"已结束（结果见采集历史）"），不猜成功。同时复用僵尸进程判定（`ps -o stat=`）。
