# Unified collection

## Platform login (required before live collection)

Live collection needs a logged-in platform session, not an "authorization" checkbox.
The session lives in MediaCrawler's `browser_data/<platform>_user_data_dir`
(`LOGIN_TYPE=qrcode`). In the app, open 采集任务 → 平台登录 → 去登录: the backend writes a
login-only script into the MediaCrawler project, runs it with `uv run python`, waits for the
QR scan, then deletes the script. Nothing is collected by that script.

| Platform | Live collection | Login-free modes |
| --- | --- | --- |
| 小红书 | required | local import (`import`) |
| 抖音 | required | local import (`import`) |
| TikTok | required for keyword search | link list (`link_list`) |
| 百度图片 | not required | — |

`GET /api/collection/sessions` reports `requires_login / logged_in / session_present / mode / login_running`.
`POST /api/jobs` (kind=collection) and `POST /api/collection/scheduler/start` answer 409 when a live
task's platform is not logged in.

Login state is decided by the presence of the platform's session cookie in the Chrome profile
(`web_session` for 小红书, `sessionid`/`sessionid_ss` for 抖音 and TikTok), testing only whether the
stored value is non-empty. Cookie values are never read, logged or returned — and an existing profile
directory alone is not treated as a login, because launching the browser once already creates one.
`POST /api/collection/sessions/{platform}/login` starts the QR login and
`DELETE` on the same path cancels it.

Run existing offline tasks:
```bash
python -m nail_media.task.orchestrator --once --confirm-authorized
```

Optional hourly metadata synchronization:
```bash
python -m nail_media.task.orchestrator --confirm-authorized --sync-checkout ../nail-media-data --confirm-authorized-private
```

For authorized MediaCrawler detail collection, add a task to a local copy of config/collection.json (keep it in config/ so relative paths work):
```json
{"id":"dy-detail-local","platform":"douyin","mode":"detail","project":"../../MediaCrawler","specified_ids":["YOUR_AUTHORIZED_VIDEO_ID"],"limit":1,"interval_hours":24,"enabled":true}
```

Use --config config/collection.local.json. Keep local identifiers and access tokens out of Git. Use the existing MediaCrawler browser login; interactive QR login may be required. The adapter runs detail mode only because the upstream search limit was not reliable in local testing. No automatic keyword search is implemented by this adapter. Run one worker per catalog. Failed subprocess output directories are temporary and removed; retry collection if needed. Sync runs after a cycle, not concurrently, with a 120-second retry delay on failure. Use --once for a single cycle.

## Collection modes

A task collects in exactly one of three ways; the mode follows the fields, there is no separate switch:

| Mode | Fields | Login | What it does |
| --- | --- | --- | --- |
| `live` (实时采集) | 小红书/抖音: `specified_ids` (links or IDs) → saved as `mode: "detail"` | required | MediaCrawler opens the browser and fetches those notes/videos |
| `search` (关键词发现) | 小红书/抖音: `keyword` only → saved as `mode: "search"` | required | MediaCrawler searches the keyword, downloads matching media, imports the first `limit` posts |
| `import` (本地导入) | `input`: directory of already-exported files | not required | imports existing files only |
| `link_list` | TikTok `input`: JSON list of video links + `keyword` | not required | batch download from the list |
| 百度 | `keyword` | not required | public image search |

After a collection run the 加工 stage **drains the backlog**: it clusters first (`cluster` is added
automatically when only `primary_tags` is selected) and then tags every untagged representative, up to
`TAG_DRAIN_CAP` (400) images per run, retrying previously failed images. Partial collections
(`partial`, e.g. some 403s) still run the processing stages as long as something was collected, so new
assets never sit untagged. New tasks default to `postprocess: ["cluster", "primary_tags"]`.

素材管理 still shows "还有 N 张未打标签（下次采集后会自动补齐）" with a 现在补打 button
(`POST /api/jobs {"kind":"tags","limit":N}`) for the rare case a run was interrupted. Duplicates
inherit their cluster representative's tags (`status=inherited`) instead of looking untagged.

Runs are headless by default: no browser window appears. Tick the task's 运行时显示浏览器
(`show_browser`) only when a captcha or risk check needs a human, which passes `--headless false`.
The QR login path always shows the browser on purpose.

`keyword` and `input` are mutually exclusive for 小红书/抖音: a keyword means discovery, a directory
means import. Xiaohongshu returns a fixed 20-post page, so the upstream count is raised to 20 while the
imported amount is still capped by `limit`.

A live task never carries `input`, and a detail task cannot be switched back to import from the UI
(422 "实时采集任务必须保留指定的链接或 ID") - that combination would look configured while
collecting nothing. `project` is optional: the MediaCrawler directory is resolved by
`sessions.project_dir()` (task → `NAIL_MEDIA_CRAWLER_PROJECT` → repo sibling directory).

Keyword search (`search` mode) is implemented for 小红书 and 抖音 through MediaCrawler's search mode.
Verified on 2026-12-19 against sandbox roots: 小红书 keyword 美甲 → 3 posts / 6 images / 6 videos in
95 s; 抖音 keyword 美甲 → 3 posts / 13 images / 2 videos in 54 s, then frames 15→26 images and tagging
drained to zero pending.

Every imported asset records the post it came from (`collection_asset_events.source_url`, falling back to
`imported_posts.payload.source_url`), and each collection event records the address that was actually
visited (`access_url`: the platform search URL for keyword runs, the post links for detail runs).
`/api/assets` returns `source_url` and the asset dialog links to it.

Anti-risk controls for real platform runs:

- **Pacing**: tasks carry `sleep_seconds` (1–60, default 6) which sets MediaCrawler's
  `CRAWLER_MAX_SLEEP_SEC`. We do this through `paced_runner`: a small entry script written into
  `runtime/media-library/collection-logs/` (never into the MediaCrawler repo) that parses the same CLI
  arguments, then overrides the sleep before starting the crawler.
- **Cooldown**: `pacing.py` records when a platform was last actually contacted and blocks a second run
  inside the window (task field `cooldown_minutes`, default 15, `0` waives it). The gate runs before the
  task is claimed, so a blocked attempt never leaves the task "running".
- **Jitter and a randomised start**: the paced entry script waits a random 0–12 s before starting and
  scales every page sleep by 0.8–1.8×, so runs do not look like a fixed 8 s metronome.
- **Escalating cooldown**: consecutive empty/failed runs double the window (15 → 30 → 60 → 120, capped at
  240 min); one success resets it. Empty results usually mean the platform is already throttling.
- **Daily cap**: at most 6 real runs per platform per rolling 24 h (`NAIL_MEDIA_COLLECTION_DAILY_CAP`).
- **No auto-retry for platform tasks**: live/search runs are attempted once. Re-clicking is the behaviour
  that gets accounts flagged, so retries are left to a human after the cooldown expires.
- **Cooldown is visible up front**: `GET /api/collection/sessions` exposes `cooldown_seconds` /
  `cooldown_strikes`, and the UI greys 立即执行 out to "冷却中" with the reason, instead of letting the
  user click into a rejection.
- **Visible browser by default** on social platforms: MediaCrawler's own config states that CDP with the
  local Chrome has "大幅降低被风控检测的风险" and that some anti-detection features do not work headless.

Douyin is video-first, so new tasks default to `postprocess ["frames","cluster","primary_tags"]`:
videos are turned into frames before tagging. Both platforms page upstream (抖音 10, 小红书 20 per page)
and download the whole page while `limit` only caps how many posts are imported. 立即执行 on a live or search task answers 409 while the
platform is not logged in.
