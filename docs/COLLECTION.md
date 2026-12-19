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
| `import` (本地导入) | `input`: directory of already-exported files | not required | imports existing files only |
| `link_list` | TikTok `input`: JSON list of video links + `keyword` | not required | batch download from the list |
| 百度 | `keyword` | not required | public image search |

A live task never carries `input`, and a detail task cannot be switched back to import from the UI
(422 "实时采集任务必须保留指定的链接或 ID") - that combination would look configured while
collecting nothing. `project` is optional: the MediaCrawler directory is resolved by
`sessions.project_dir()` (task → `NAIL_MEDIA_CRAWLER_PROJECT` → repo sibling directory).

Keyword search for 小红书/抖音 is **not** implemented: live collection requires the exact notes or
videos. 立即执行 on a live task answers 409 while the platform is not logged in.
