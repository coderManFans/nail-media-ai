# 验证证据

## 工程验证（已执行）

| 命令 | 结果 |
|---|---|
| `python -m pytest -q tests/test_tiktok_browser_search.py` | 16 passed（假浏览器，不联网） |
| `python -m pytest -q tests/test_tiktok_task_routing.py` | 7 passed（未登录不开浏览器、风控映射、清单不访问平台） |
| `python -m pytest -q tests/test_tiktok_login_wiring.py` | 3 passed |
| `python -m pytest -q tests/test_collection_live_task.py` | 14 passed（TikTok 两条路径的 API 校验） |
| `npx vitest run` | 17 passed（Collection.spec 含 TikTok 两条路径） |
| `python -m pytest -q` | 628 passed |
| `python sdd/scripts/validate.py --collected` | errors 0 |

## 真实平台验证（待登录账号）

- 未登录实测（本机，2026-12-19），两种页面形态都遇到，并已分别处理：
  1. 普通上下文：标题 `Log in | TikTok`，正文含 `Log in to search for popular content` → `login_required`；
  2. 持久化 profile（未登录）：只渲染出 `Top | Users | Videos | LIVE | Photo`（正文 27 字符），
     既没有结果也没有登录墙 → 新增 `unrendered`，不允许报成"没有新增素材"。
  结论：未登录时确实拿不到结果；`unrendered` 与 `login_required` 都被映射为需要人处理，不会伪装成空结果。
- 已登录实测：**NOT_RUN** —— 需要 TikTok 账号扫码一次（界面「去登录」或
  `python -m nail_media.tool.tiktok.tiktok_login`）。未执行前不写通过。

## 已知风险

- TikTok 风控是三个平台里最严的：即使有登录态，也可能出现验证码或空结果。
- 只取搜索页首屏 + 滚动，不保证覆盖全部结果；`limit` 只是上限。
- 未做账号级并发控制（沿用全局单工作者 + 冷却/日上限）。
