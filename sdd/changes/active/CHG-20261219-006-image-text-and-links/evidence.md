# 证据：图片文字 + 采集访问链接（2026-12-19）

## 一、OCR 方案对比（真实推理，qwen2.5vl:7b / macOS Vision）

样本：真实素材库里的抖音图文（含教程字幕、水印、无水印三类）。

| 方案 | 有文字图片召回 | 无文字图片误报 | 单张耗时 | 结论 |
|---|---|---|---|---|
| VLM 在打标里输出 text（schema 必填） | 3/5 | 0 | 0（同一次调用） | 教程字幕整段漏抄 |
| VLM 提示词前置"先抄文字" | 0/3 | 0 | 0 | 提示无效 |
| 专用 VLM OCR 提示 | 3/3 | 0 | 5–20 秒 | 准但太慢 |
| **macOS Vision OCR** | 3/3 | 0 | **0.02–0.2 秒** | 采用 |

Vision 实际输出示例：

```
['取一点软糖胶加07这个颜色调和', '用来捏姜饼人']
['今天做这款敲可爱的姜饼人', '好适合即将到来的圣诞很有秋冬氛围']
['［羊一', '小红书小']       ← 小红书水印
['百度AI生成']                ← 平台水印
```

VLM 漏抄、Vision 抄到的两例（同一张图）：

```
VLM  : ''
Vision: '取一点软糖胶加07这个颜色调和 用来捏姜饼人'
```

## 二、打标链路接入（真实推理）

沙箱 `/tmp/ocr-final`（复制真实素材，不动生产库），5 张：

| 项 | 结果 |
|---|---|
| processed / success / review / failed | 5 / 3 / 2 / **0** |
| 耗时 | 46.3 秒（≈9.3 秒/张，与原打标持平） |
| text_source | 全部 `vision` |
| 抽到文字 | 2 张（教程字幕），3 张为空且确实无文字 |

## 三、历史素材回填（真实库）

```
pending before: 404
processed 404 | filled 201 | empty 203 | unavailable 0 | errors 0
耗时 21.1 秒（≈0.05 秒/张）
pending after: 0 | integrity_check: ok | manual_tags 25 条未变
```

## 四、采集访问链接（真实库）

- `/api/assets?limit=3` 返回：

```
review  | https://www.douyin.com/video/7716422088450036450
success | https://www.douyin.com/video/7714622553301794170
review  | https://www.douyin.com/video/7714304601919835994
```

- 新采集写入 `collection_asset_events.source_url`（导入时来自 MediaCrawler 的 `aweme_url/note_url`）。
- 采集历史事件新增 `access_url`：

```
douyin search 冬季日系圣诞美甲
→ https://www.douyin.com/search/%E5%86%AC%E5%AD%A3%E6%97%A5%E7%B3%BB%E5%9C%A3%E8%AF%9E%E7%BE%8E%E7%94%B2
```

## 五、限制

1. OCR 只在 macOS 可用；其它平台 `text_source=unavailable`，界面明确显示"本机未启用文字识别"，
   不会假装"没有文字"。
2. Vision 对极小字号或高度艺术字可能识别不全（`再切侧面做出手` 这类小字幕曾漏过），
   属于引擎能力边界，不做猜测补偿。
3. 文字目前只存不用于检索/筛选；后续若要接入检索，需单独提需求。
4. 采集链接只覆盖小红书/抖音（MediaCrawler 导入）；百度图片走 icrawler，暂无逐图原帖链接。
