# TikTok 关键词搜索：真实运行证据

环境：macOS arm64 / `.venv` Python 3.12.13 / Playwright 自带 Chromium 1255 / yt-dlp 2026.11.23
时间：2026-12-19 ~ 20（本机）

## 1. 为什么不用签名或列表接口（先测后写）

| 探针 | 结果 |
|---|---|
| `yt-dlp --flat-playlist -J https://www.tiktok.com/tag/nailart` | rc 1，`entries:[null]`，`ERROR: No working app info is available`，并提示 `marked as broken` |
| `yt-dlp --simulate https://www.tiktok.com/@_/video/7106594312292453675` | rc 0，`%(id)s|%(duration)s` → `7106594312292453675|24` |
| `curl https://www.tiktok.com/search?q=nailart`（Playwright，无会话） | 标题 `Log in | TikTok`，正文 `Log in to search for popular content`，视频链接 0 |
| 同上，用持久化空 profile | 正文只有 27 字符：`Top | Users | Videos | LIVE | Photo`（空壳页） |
| 参考实现 `Evil0ctal/Douyin_TikTok_Download_API` `src/dtk/platforms/tiktok/params.py` | 搜索接口 `/api/search/item/full/` 依赖 `msToken` + `_signature`，注释写明签名由独立签名层负责 |

结论：签名路线不可维护、列表提取器已被上游标记 broken；采用"真实浏览器读渲染结果"。

## 2. 登录态：从日常 Chrome 导入（用户已登录电脑端）

- 日常 Chrome 的 Cookies 库里 `sessionid` / `sessionid_ss` / `sid_guard` 等 39 个 TikTok cookie 存在。
- `python -m nail_media.tool.tiktok.tiktok_session_import` →
  `{"status":"ok","cookies":24,"injected":24,"jar":"runtime/media-library/tiktok-session.json"}`
  （只导 TikTok 域名白名单；文件权限 0600；不打印任何 cookie 值）
- `sessions.session_present("tiktok")` → `(True, True)`，界面显示"已登录"。

## 3. 搜索结果（真实）

`tiktok_browser.search("nail art", 5, headless=False)`

```
{"status":"ok","found":5,"scrolled":3,"seconds":11.4,"detail":""}
links: 7700681419852483871 7716564412370275598 7710197759583735062
       7708163805439724818 7708016028252409102
```

## 4. 整任务运行（真实，含下载/抽帧/聚类/打标）

任务 `01e5db349b7c4733b8eb836be1da52ae`：TikTok / keyword `nail art` / limit 3 /
postprocess `frames,cluster,primary_tags` / show_browser true / sleep 6 s / cooldown 30 min

```
{"submitted":3,"downloaded":3,"skipped_existing":0,"skipped_failed":0,
 "search":{"status":"ok","found":3,"scrolled":1,"seconds":8.8},
 "status":"success",
 "processing":[{"stage":"frames","status":"success","seconds":0.831},
               {"stage":"cluster","status":"success","seconds":0.116},
               {"stage":"primary_tags","status":"failed","seconds":183.061}],
 "access_url":"https://www.tiktok.com/search?q=nail%20art"}
```

库变化：`video_assets` 40 → **43**（3 条 TikTok 视频），`crawler_assets` 408 → **426**，
`image_clusters` 401 → **418**。

### 4.1 打标失败：真实缺陷（已修）

阶段报告只留有 `failed`，没有原因。补查后得到：

```
{"image_sha":"58c98f73…","error":"ValidationError",
 "validation_errors":[{"loc":["style_evidence"],"type":"too_long"}]}
```

根因是 `TagsV2.style_evidence: dict[str,str] = Field(max_length=6)`：对 dict 来说这是
"最多 6 个键"，模型给第 7 个款式写了依据就整条校验失败、素材被算失败。
修复：去掉键数限制（真正生效的款式由 `styles` ≤6 决定），单条依据超过 200 字**截断而不判废**，
"每个款式必须有依据"的复核规则保持不变。

修复后重跑：`{"processed":1,"success":0,"review":1,"failed":0}` → 失败 0。

同时补上"阶段失败必须留原因"：`postprocess` 现在会在阶段 payload 里记录
`processed/success/review/failed/error_count/error_samples`（真实运行里就是这条救回了排查）。

## 5. 风控与节奏（真实观察）

- 同一天第二次点"立即执行"：
  `{"status":"blocked","errors":["cooldown"],"cooldown_seconds":691,
    "detail":"距上次采集不足 12 分钟内不执行；约 12 分钟后再点…这不是任务配置问题。"}`
- 该结果现在退出码为 0（冷却不是失败），界面不会显示"执行失败"。

## 6. 未完成 / 已知风险

- 只验证了 1 个关键词、3 条视频；未做多关键词连续采集。
- TikTok 风控严于抖音/小红书，验证码路径只有单元测试覆盖（假页面），没有真实命中样本。
- `unrendered` 判定的阈值（正文 < 400 字符）是基于两次真实观察的经验值，不是平台文档。
- 未验证 `sessionid` 过期后的表现（预期：登录墙 → `blocked/login`）。
