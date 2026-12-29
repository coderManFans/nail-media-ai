# 验证证据

## 工程验证（已执行）

| 命令 | 结果 |
|---|---|
| `python -m pytest -q tests/test_tiktok_browser_search.py` | 16 passed（假浏览器，不联网） |
| `python -m pytest -q tests/test_tiktok_task_routing.py` | 7 passed（未登录不开浏览器、风控映射、清单不访问平台） |
| `python -m pytest -q tests/test_tiktok_login_wiring.py` | 3 passed |
| `python -m pytest -q tests/test_collection_live_task.py` | 14 passed（TikTok 两条路径的 API 校验） |
| `npx vitest run` | 17 passed（Collection.spec 含 TikTok 两条路径） |
| `python -m pytest -q` | 640 passed |
| `python sdd/scripts/validate.py --collected` | errors 0 |

## 真实平台验证（待登录账号）

- 未登录实测（本机，2026-12-19），两种页面形态都遇到，并已分别处理：
  1. 普通上下文：标题 `Log in | TikTok`，正文含 `Log in to search for popular content` → `login_required`；
  2. 持久化 profile（未登录）：只渲染出 `Top | Users | Videos | LIVE | Photo`（正文 27 字符），
     既没有结果也没有登录墙 → 新增 `unrendered`，不允许报成"没有新增素材"。
  结论：未登录时确实拿不到结果；`unrendered` 与 `login_required` 都被映射为需要人处理，不会伪装成空结果。
- 已登录实测（2026-12-20）：从日常 Chrome 导入 `sessionid` 等 24 个 TikTok cookie 后，
  `search("nail art", 5)` → `{"status":"ok","found":5,"scrolled":3,"seconds":11.4}`；
  整任务运行 → 搜索 3 条 / 下载 3 条 / 抽帧成功 / 聚类成功 / 打标 1 条转复核、0 失败，
  库内 `video_assets` 40→43、`crawler_assets` 408→426。详见 `evidence/tiktok-keyword-search.md`。
- 冷却实测：同一天第二次执行被拦下（691 秒剩余），提示"这不是任务配置问题"，且不再算作业失败。

## 本轮顺带修掉的真实缺陷

1. `TagsV2.style_evidence` 用 `Field(max_length=6)` 限制 dict 键数：模型给第 7 个款式写依据，
   整条标签判校验失败 → 素材算失败。改为不限键数、单条依据超长截断；"每个款式必须有依据"规则不变。
2. `postprocess` 阶段失败只记 `status=failed`，原因丢失。现在记录
   `processed/success/review/failed/error_count/error_samples`。
3. 冷却闸门拦下时作业退出码为 1（界面显示"执行失败"）。现在退出码 0，状态为 `blocked/cooldown`。

## 已知风险

- TikTok 风控是三个平台里最严的：即使有登录态，也可能出现验证码或空结果。
- 只取搜索页首屏 + 滚动，不保证覆盖全部结果；`limit` 只是上限。
- 未做账号级并发控制（沿用全局单工作者 + 冷却/日上限）。
