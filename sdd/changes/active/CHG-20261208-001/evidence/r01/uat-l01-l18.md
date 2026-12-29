# R01-T03/T04 浏览器与业务 UAT 证据（L01–L18）

- 执行日期：2026-12-16 08:28–08:45 CST
- 执行分支：`release/r01-v031-acceptance`（基线 00543a53cb22399a4130867a86f5396028c99135）
- 隔离环境：`nail-media-ai-uat/R01`（由 R01-T01 备份派生，仓库外）
  - API：`NAIL_MEDIA_ROOT=nail-media-ai-uat/R01/library`，`127.0.0.1:8100`，`NAIL_MEDIA_ENABLE_WRITES=1`
  - 前端：`vite dev` `127.0.0.1:5174`（`API_TARGET=http://127.0.0.1:8100`，命中写操作 Origin 白名单）
  - 采集任务：`xhs-mock`（小红书离线导入 `fixtures/xhs-mock`，`postprocess=[]`）为唯一启用任务；百度/XHS/抖音/TikTok 真实任务全部 `enabled=false`
- 真实采集：**未执行**。所有采集均来自本地离线 fixture。
- 本地模型：Ollama `qwen2.5vl:7b`（本机已安装），仅本机推理，无外网请求。
- 证据目录：`nail-media-ai-uat/R01/evidence/shots/`（截图）、本文件（命令与数据差异）

## 1. 结果总览

| ID | 验收点 | 结果 | 关键证据 |
|---|---|---|---|
| L01 | 任务管理 / 采集设置职责不同 | PASS | 任务管理=任务状态/调度/执行/取消；采集配置=平台能力只读矩阵 + “参数请在任务管理中设置”提示 |
| L02 | 三张模拟素材采集记录、结构化报告、失败/新增区分 | PASS | run A `posts=3,images=3,duplicates=0,errors=0,status=success`；run B（limit=4 含非法行）`images=0,duplicates=3,errors=1,status=partial` |
| L03 | 修改关键词后模拟执行，旧快照不变 | PASS | run A 快照 `keyword=模拟美甲,limit=3`；run B 快照 `keyword=模拟美甲-改,limit=4`；run A 快照未变 |
| L04 | 批次详情：素材/来源/时间/去重 | PASS | 详情弹窗：配置快照 + 3 条素材 + 关键词 + 采集时间 + 匹配结果`新增` + 来源域名`www.xiaohongshu.com` |
| L05 | 组合筛选同一事件匹配、无重复素材 | PASS | `run_id+platform+keyword` → 3 条且 sha 唯一；关键词改成新值 → 0 条；`start>=end` → 422 |
| L06 | 历史素材未知不伪造 | PASS | 无 provenance 素材 161 条；UI 显示 `最近采集：未知`，未回填 0 或当前时间 |
| L07 | 字典新增无冗余分类 | PASS | 弹窗仅 `颜色名称+启用状态`（无分类字段）；新增 `UAT雾霾蓝` → `category=colors,code=label,builtin=0`；重复新增 → 409，未产生重复记录 |
| L08 | 素材详情无原始 JSON/无置信度编辑、保存保留原值 | PASS | 弹窗文本无 `confidence/置信度/{}`；保存后 manual payload md5 不变、AI `image_tags` md5 不变、`confidence/inference_confidence` 原值保留 |
| L09 | 专项异常范围 limit3，原标签保留 | PASS | `processed=3,review=3,failed=0,protected=10`；`image_tags` 182 行、`manual_tags` 全部未变；候选 +3 条 review |
| L10 | 确认候选：人工标签正确、其他字段按模式保留 | PASS | `nail_part: foot→hand`；colors/styles/shape/length/decorations/finish/description 全部保留；推荐同步写入；候选置 confirmed |
| L11 | 重复确认/覆盖拒绝 | PASS | 重复 confirm → 409 `Candidate unavailable`；无 Origin → 403；人工标签未被覆盖 |
| L12 | 取消任务：锁释放、状态持久 | PASS | 取消后进程退出、`production.lock` 可被独立进程获取、候选取到 6 条再停；`state=cancelled,exit_code=-15`；随后字典写入 200（锁确实释放） |
| L13 | 已知手足未知样本：人工真值记录，不以置信度代替准确率 | PASS | 人工真值表见 §3；明确置信度为模型自评，不作为准确率 |
| L14 | 勾选后等待 6 秒：选择保留、已处理不可选、翻页清空 | PASS | 等待 7s（2 个自动刷新周期）后仍 `已选 2 条`；confirmed/failed 行 checkbox `is-disabled`；翻页后 `已选 0 条` |
| L15 | 混合候选批量确认/拒绝/人工指定，计数正确、unknown 不直接采用、取消不写入 | PASS | 选中 4 条（含 unknown）→ `批量确认 (3)`、`批量拒绝 (4)`；批量确认后 `成功 1 条，失败 1 条`；unknown 行仍 review；批量拒绝 2 条 `成功 2 条，失败 0 条` 且 manual_tags 未增；取消对话框 0 写入 |
| L16 | 全字段与专项冲突：不直接确认、原始候选保留 | PASS | 冲突候选（`nail_part=foot` 但依据为手指）confirm → 409 `Unknown part cannot be confirmed`；候选 payload 与 state 保持 review |
| L17 | 三素材六轮 limit1 含失败：每张两次尝试、历史保留 | PASS | A/B 各 2 轮 success；C 隐藏图片后 2 轮 failed `FileNotFoundError`(original_part 保留)；三者 `nail_part_history` 各 2 条，历史总数 5→12 |
| L18 | 单张与批量相同 fixture 候选一致 | PASS | 单张候选 payload 173B；批量（anomaly,limit=4,force=false）后同一素材 payload 完全一致、仍单行 |

## 2. 关键数据差异（UAT 库，均来自备份副本）

| 表 | 备份初始 | UAT 结束后 | 说明 |
|---|---|---|---|
| crawler_assets | 191 | 194 | +3 模拟导入素材 |
| collection_asset_events | 30 | 36 | run A +3、run B +3（重复素材亦记录来源） |
| nail_part_candidates | 32 | 53 | 新增专项候选（含 1 条 UAT 种子 unknown、1 条失败） |
| nail_part_history | 5 | 12 | 复跑历史保留（每素材 2 条） |
| manual_tags | 16 | 21 | 人工确认 4 条 + 人工指定 1 条；AI 原始标签未改 |
| tag_dictionary | 40 | 42 | `UAT雾霾蓝`、`UAT取消后校验` |
| image_recommendations | 163 | 163 | 人工确认后按同一素材行更新，未新增冗余 |

失败注入与种子数据（仅隔离副本，已记录）：
- `fixtures/xhs-mock` 含 1 条非法来源行（`note_id=INVALID`），用于 `errors=1` 的失败区分。
- unknown 候选：`504590b9ce…` 以 `{"nail_part":"unknown","confidence":0.4}` 种子写入 UAT 库，用于验证 unknown 不直接采用。
- L17 失败注入：临时移走 UAT 副本 `images/0c2a73b8…webp` 两次，验证后已还原。
- 隔离修正：备份库中 `crawler_assets.payload.path` 仍指向真实库图片（绝对路径），已在本轮把 194 条路径重写为 UAT 副本内的 `library/images/…`，确保后续模型推理只读隔离副本。

## 3. L13 人工真值（手足/未知，节选）

| 素材 sha | 原始 AI 部位 (自评置信度) | 专项候选 | 人工真值 | 人工记录置信度 |
|---|---|---|---|---|
| 067255cf03 | foot (1.0) | hand | 未确认（review） | — |
| 0b4adfe192 | foot (1.0) | hand | 未确认（review） | — |
| 0764f2d032 | foot (1.0) | hand | hand | 1.0（沿用原值） |
| 0ad6a38be8 | foot (0.9) | hand | hand | **0.9（未被改成 1.0）** |
| 0e1ea46d8e | foot (1.0) | foot（依据为手指，冲突） | hand（人工指定） | 1.0（沿用原值） |
| 504590b9ce | foot (0.0) | unknown（UAT 种子） | hand（人工指定） | 0.0（沿用原值） |
| 0c2a73b8f8 | foot (1.0) | FileNotFoundError | 无（失败，未推断） | — |

结论：人工真值单独留痕（`manual_tags` 与 `nail_part_decisions`），模型自评置信度只作复核参考，**不用于计算准确率**；本表样本量 7，不构成准确率基准。

## 4. 发现（本轮未修改代码）

| ID | 级别 | 描述 | 复现步骤 | 处置建议 |
|---|---|---|---|---|
| DEF-01 | 中（非阻断） | 业务错误提示直接显示原始 JSON 与英文前缀，如 `Error: 请求失败 HTTP 409 {"detail":"Duplicate tag code or label"}`，不符合 UI-002/UI-003（错误应转成用户可理解表达） | 标签管理新增重名标签；或对冲突候选点“确认部位” | 前端错误映射需自动化回归测试，而仓库当前无前端测试器（Vitest 属 R02）。建议 R02 引入 Vitest 后修复并回归；本轮不改代码以免无测试保障 |
| OB-01 | 提示 | 专项复核“视觉依据”列展示模型英文原文（`The image shows a hand…`） | AI 审核中心列表 | 模型输出语言问题，非前端渲染缺陷；R03/R04 可在提示词层约束中文 |
| OB-02 | 提示 | 冲突候选在列表中仍可点“确认部位”，仅后端 409 拦截 | 选中 `1ad86601b2` 点确认 | 前端如需提前禁用，应复用后端冲突判定，避免复制业务规则（CQ-006），建议 R03 随接口补 `conflict` 标记 |
| OB-03 | 提示 | 历史候选弹窗把失败候选的部位显示为“未知”，不显示失败原因 | 审核中心失败行 → 历史 | 展示层改进，随 OB-02 一并处理 |
| INCIDENT-R01-01 | 待用户确认 | 真实库 `manual_tags` 于 2026-12-15 14:51:14 UTC 新增 1 行（素材 `62091cb8…`，payload 与 AI 标签一致）。该写入不来自 pytest（测试使用 `tmp_path`），也不来自 UAT 副本（UAT 库无此 sha）。未删除该人工数据 | — | 请确认是否为你本人在 22:51 左右保存的人工标签；备份早于该写入（16 行），如需回滚可恢复 |

## 5. 遗留未执行

- 真实网络采集（百度/TikTok/MediaCrawler 真实抓取）：未授权，未执行。
- 生产库调度（启停调度、周期执行）：UAT 副本未启动调度，避免自动写入。
- 真实模型精度基准：未建立人工标注集，未计算准确率/unknown 率。
- 前端单元测试（Vitest）、E2E（Playwright）：工具未引入（R02/R03）。
- 覆盖率、Ruff、mypy、ESLint、Prettier：工具未安装，NOT_RUN。