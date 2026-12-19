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
