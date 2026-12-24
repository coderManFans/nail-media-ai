# 方案：图片文字（OCR）+ 采集访问链接

## 需求

1. 打标签的时候识别图片上的字（水印、店名、款式名、话题标签都算）。
2. 小红书/抖音采集时记录访问链接，能追溯每张素材来自哪个帖子、哪次搜索。

## 现状

| 项 | 现状 |
|---|---|
| 图片文字 | 完全没有；标签 payload 里没有任何文字字段 |
| 帖子链接 | `imported_posts.payload.source_url` 已存，但没有任何接口/界面暴露；`collection_asset_events` 只存 hostname |
| 搜索地址 | 采集历史里只有关键词，没有可点击的搜索 URL |

## 方案

### R1 图片文字：本地 OCR（macOS Vision），不用视觉模型猜字

第一版把 `text` 塞进打标 schema 让 VLM 顺便抄字，实测**不可靠**：

| 做法 | 有字图片的召回 | 说明 |
|---|---|---|
| VLM 同一次调用（字段必填） | 3/5 | 教程字幕类文字经常整段漏抄 |
| VLM 加"先抄文字"引导 | 0/3 | 提示词引导无效 |
| 专用 VLM OCR 提示 | 3/3 | 准，但要多一次 5–20 秒推理 |
| **macOS Vision OCR** | 3/3 | **0.02–0.2 秒/张、离线、确定性、不幻觉** |

最终方案：

- `nail_media/tool/vision/ocr.py`：`recognize()` 调 `VNRecognizeTextRequest`（zh-Hans + en-US，
  accurate 级别，置信度 < 0.3 丢弃，去重、合并、限 300 字）；非 macOS/缺 pyobjc 返回
  `backend="unavailable"`。
- 打标链路在算完标签后顺手做一次 OCR（`tag_pipeline._attach_text`），写入
  `image_tags.payload.text` / `text_source`；OCR 异常只记 `ocr_errors`，不影响标签。
- 提示词**保持原样**（不要求模型抄字），所以标签质量零风险。
- 历史素材：`nail_media/service/tagging/ocr_backfill.py` 只补 `text`/`text_source`，其他字段不动。
- 界面：素材详情新增"图片文字"；`text_source=unavailable` 显示"本机未启用文字识别"，
  否则没有文字显示"无可见文字"，**不展示原始 JSON**。

### R2 访问链接：记录 + 暴露

- `collection_asset_events` 增加 `source_url`（`ALTER TABLE` 幂等迁移）；导入时写入每个素材的来源帖子链接。
- 采集历史的执行详情增加 `access_url`：关键词任务记录平台搜索地址
  （抖音 `https://www.douyin.com/search/<kw>`，小红书 `https://www.xiaohongshu.com/search_result?keyword=<kw>`），
  指定内容任务记录帖子链接列表。
- `/api/assets` 返回 `source_url`（优先取事件里的，回落到 `imported_posts.payload.source_url`）。
- 界面：素材详情显示"来源链接"，可点击在新窗口打开原帖。

## 影响面

- 标签 payload 增加字段（只增不改，老数据兼容）；**不改**枚举、不改 review 规则。
- 采集事件表加一列（幂等迁移）；HTTP 契约 `/api/assets` 增加两个字段（`source_url`、`tags.text`），
  操作数不变（仍 41）。
- 不触碰：生产锁、手动标签、V2/V3 识别链、调度逻辑。

## 验收条件

| 编号 | 条件 |
|---|---|
| AC-1 | 真实图片打标后 payload 含 `text`，图中没有文字时为空串（不是 null） |
| AC-2 | 打标一次调用完成标签+文字，模型请求次数不变（用假 analyzer 断言） |
| AC-3 | `text` 超过上限被截断，换行/空白被规范化，控制字符被清除 |
| AC-4 | 小红书/抖音导入后 `collection_asset_events.source_url` 为该帖链接，且 `/api/assets` 返回 |
| AC-5 | 关键词任务的采集事件含 `access_url`，指向对应平台搜索页 |
| AC-6 | 存量素材回填：`force` 重打后原标记缺失 `text` 的素材补齐 |
| AC-7 | 无文字素材在界面显示"无可见文字"，不出现 `{}`、`null` 或原始 JSON |

## 风险

| 风险 | 处理 |
|---|---|
| 加字段导致 JSON 校验失败率上升 | 字段有默认值、单独长度上限；真实重打样本观察失败率，超过 5% 回退 |
| 模型"猜"文字 | 提示词禁止推断；空串是合法答案；不在标签统计里使用文字 |
| 强制重打覆盖已复核标签 | 只覆盖 `image_tags`（AI 标签），`manual_tags` 不受影响 |
