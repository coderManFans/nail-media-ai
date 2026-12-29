# 抖音关键词采集：设计与实测（2026-12-19）

前置：负责人已用手机号+验证码登录抖音，`GET /api/collection/sessions` 显示
`douyin: session_present=true`（检测的是 `sessionid/sessionid_ss` 是否存在，不读值）。

## 设计

抖音与小红书共用同一套 `search` 模式（`nail_media/tool/crawler/mediacrawler_runner.search`），
差异只在平台码与页面容量：

| 项 | 抖音 | 小红书 |
|---|---|---|
| 平台码 | `dy` | `xhs` |
| 每页条数（上游写死） | 10 | 20 |
| 搜索结果内容 | 视频 + 图文混合 | 图文 + 视频混合 |
| 需要登录 | 是 | 是 |
| 入库条数 | 任务 `limit`（≤20） | 同 |

链路：

```
任务(keyword, limit)
 → 登录校验（sessions.require_login）
 → uv run main.py --platform dy --type search --keywords <kw> --save_data_option jsonl
 → 下载到临时目录（root 内，运行结束删除）
 → import_batch 解析 search_contents_*.jsonl：图片直接入库，视频入库并登记视频源
 → postprocess: frames（视频抽帧）→ cluster → primary_tags（排空全部待打标）
```

关键设计点：

1. **默认勾选视频抽帧**：抖音以视频为主，不抽帧就没有可打标的图片。新任务默认
   `postprocess = ['frames','cluster','primary_tags']`。
2. **入库条数与下载量解耦**：上游按页抓（dy 10 条/页），会下载整页素材，而入库只取前 `limit` 条；
   界面已注明，避免"我只要 3 条怎么下了 14 条"的误解。
3. **headless 默认**：采集不弹浏览器；只有"运行时显示浏览器"打开时才可见。
4. **失败可见**：搜索被风控时上游返回空/无 `data`，我们得到 `empty_or_filtered` 或 `partial`，
   并给出 `login` / `image_invalid` 等诊断码，不会静默算成功。

## 实测（沙箱 `/tmp/nail-dy-search`，真实库未写）

命令等价于：`search({"platform":"douyin","keyword":"美甲","limit":3})`

| 项 | 结果 |
|---|---|
| 耗时 | 53.8 秒 |
| 状态 | `success` |
| 入库 | posts 3 / images 13 / videos 2 / duplicates 0 / errors 0 |
| 抓到内容 | "冬天的白月光…秋冬显白美甲"、"bling碎钻彩色美甲"、"美拉德色系-长甲篇" |
| 加工 | frames 0.66s（15 素材 → 26 图片）→ cluster 0.18s → primary_tags 269s（26 张，约 10.4s/张） |
| 加工后 | crawler_assets 26，有标签 26，待打标 0 |

## 已知限制

1. 抖音搜索按页返回 10 条，`--crawler_max_notes_count` 会被上游抬到 10；抓取量 ≥ 入库量。
2. 关键词 3 个（逗号分隔）意味着 3 页 ≈ 30 条素材下载，入库仍按 `limit`；素材多时耗时会明显变长。
3. 抽帧 + 打标是串行在同一个作业里跑（约 10s/张），作业期间持有生产锁；
   需要更快可以缩小关键词数量或 `limit`。
4. 抖音的搜索风控比小红书严格，连续多次运行可能返回空结果；此时状态是
   `empty_or_filtered`（没有新增素材），不是成功采集。
