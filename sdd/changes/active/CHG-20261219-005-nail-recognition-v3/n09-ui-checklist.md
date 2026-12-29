# N09 前端验收清单（识别复核页）

对应规范：`sdd/governance/ui-standards.md` UI-001…UI-013。

## 1. 页面与组件

| 区域 | 组件 | 数据来源 |
|---|---|---|
| 素材选择 | `el-input` + `el-table`（编号/状态/操作） | `GET /api/assets` |
| 识别资源状态 | `el-tag` + 文本（版本、文件数、不可用原因） | `GET /api/recognition/skill` |
| 运行结果 | `el-descriptions`（只读）+ `el-tag` | `POST /api/recognition/runs` |
| 审核原因 / 校验问题 | `el-tag` 列表（中文标签） | 同上 |
| 历史记录 | `el-table`（时间/状态/甲型/甲长/原因） | `GET /api/recognition/runs` |
| 技术详情 | `el-collapse` 默认折叠 + `el-descriptions` 只读 | 同上 |

## 2. 字段映射（UI-003）

| 接口字段 | 展示 |
|---|---|
| `status` / `status_label` | 标签：可入库候选 / 需人工审核 / 识别失败 |
| `shape` / `length` | 直接中文枚举，空值显示 `—` |
| `ratio` | 两位小数；`null` 显示"不可测量" |
| `visible_nails` | `n 个`；`null` 显示 `—` |
| `review_reasons[].label` | 中文标签；**不展示 code** |
| `issues[].label` | 中文标签（红色） |
| `shape_evidence` / `length_evidence` | 纯文本描述 |
| `error` | "失败原因"行纯文本 |
| `run_id` / `model` / `strategy_version` / `created` | 仅折叠的技术详情区（UI-011） |

## 3. 状态覆盖

| 状态 | 表现 |
|---|---|
| 未选素材 | `el-alert` 提示"请选择素材后运行识别" |
| 载入中 | 运行按钮 `loading` |
| 资源不可用 | 黄色标签 + 原因文本，运行按钮禁用 |
| 无记录 | `el-empty`"暂无识别记录" |
| 运行失败 | 红色提示 + 可执行建议（检查本地模型服务与素材） |
| 成功/审核 | 状态标签 + 结构化字段 |

## 4. 原始格式例外（UI-002）

业务区**不出现** JSON、`JSON.stringify`、对象插值、原始 payload。唯一技术信息区是折叠的"技术详情（只读）"，仅展示运行编号、模型、策略版本、运行时间与参考图数量。

## 5. 技术指标隔离（UI-010 / UI-011 / UI-012）

- 不展示 `confidence` / `inference_confidence`；
- 页面明确写"识别结果仅作候选，需人工确认；不展示模型自评置信度，也不代表准确率"；
- 人工确认不修改原始识别记录（append-only）。

## 6. 验证结果

| 项 | 命令 | 结果 |
|---|---|---|
| 类型检查 | `npx vue-tsc --noEmit` | 通过（无输出） |
| 构建 | `npm run build` | 成功（仅有 chunk >500kB 的既有警告） |
| 单元测试 | `npx vitest run` | 5 passed |
| 浏览器实机验收 | — | **NOT_RUN**（未启动带识别接口的本地服务） |

## 7. 实机验收缺陷修复（2026-12-19）

**缺陷 UI-DEF-01**（负责人实机截图发现）：后端未重启时，`/api/recognition/skill` 返回 404，
前端直接把响应体 `{"detail":"Not Found"}` 渲染到页面，违反 UI-003（不得回退为原始响应）。

修复：
- `src/api/recognition.ts` 新增 `ApiError` 与 `describeError()`，按 HTTP 状态映射可执行中文提示，
  **不再拼接/展示响应体**；
- `RecognitionPanel.vue` 全部错误路径改用 `describeError()`，并补充“后端已重启到最新版本”的提示；
- 新增单测"does not leak raw response bodies into the UI"（断言页面不含 `{"detail"`）。

验证：`npx vitest run` 6 passed、`vue-tsc --noEmit` 无错误、`npm run build` 成功。

## 8. 实机验收缺陷修复（第二轮）

**缺陷 UI-DEF-02**（负责人实机截图发现）：后端未设置 `NAIL_MEDIA_ENABLE_WRITES=1` 时，
点击"运行识别"才暴露 403，用户需自行猜到原因。

修复：
- `GET /api/recognition/skill` 新增 `writes_enabled`（默认 `False`，仅当环境变量为 `1`）；
- 前端在 `ready && !writes_enabled` 时提前展示黄色提示"识别写操作未开启"并给出
  `NAIL_MEDIA_ENABLE_WRITES=1` 的重启命令，同时禁用"运行识别"按钮；
- 后端测试 `test_skill_status_reports_writes_disabled`，前端测试
  "explains how to enable writes instead of failing with 403 later"。

验证：pytest 413 passed、vitest 7 passed、`vue-tsc` 无错误、`npm run build` 成功。

## 9. 素材选择区改版（负责人要求，2026-12-19）

**问题**：素材列表只显示 64 位编号 + 原始状态码（`success`），既不直观也违反 UI-003 的枚举中文化。

改版后列顺序：图片缩略图（可点开预览）｜采集时间｜内容类型｜甲型｜甲长｜部位｜尺寸｜状态｜编号（前缀 + 悬停显示全量）｜操作。

- 全量编号只在 tooltip 与"载入"输入框中出现，表格正文只显示 12 位前缀（UI-001/UI-006/UI-009）；
- 状态、内容类型、部位全部经 `zh()` 转中文（`success`→成功、`manual`→人工已修正）；
- 采集时间按本地时区格式化，缺失显示 `—`；尺寸显示 `宽×高`；
- 新增筛选框（按编号前缀 / 内容类型 / 甲型），无结果显示"没有匹配的素材"；
- 空列表显示"暂无素材"，加载失败显示可执行提示（不输出异常原文）。

测试：`tests/Recognition.spec.ts` 3 例（缩略图与业务字段、点击传递编号、筛选与空态），
全部断言页面**不含** `success` 原始码与 64 位编号。

验证：vitest 10 passed、`vue-tsc` 无错误、`npm run build` 成功。

## 10. 素材详情弹窗调整（负责人要求，2026-12-19）

**问题**：弹窗把「推断依据」（`inference_evidence`）渲染成可编辑输入框，"视觉判断依据""款式判断依据"混在可编辑表单里。

调整（`frontend/src/components/AssetDialog.vue`）：

| 字段 | 处理 |
|---|---|
| 推断依据 `inference_evidence` | **不展示**；仍保留在提交数据中，保存不丢失、不覆盖（UI-012） |
| 视觉判断依据 `visual_evidence` | 只读，移到表单最后的"识别依据（只读）"分组 |
| 款式判断依据 `style_evidence` | 只读，按款式逐行显示（`渐变：…`），空值显示 `—` |
| 其余业务字段 | 保持可编辑 |

后续追加（同一负责人要求）：**素材描述与采集来源也移到下方**。
弹窗最终结构：图片 → 人工标签修正（可编辑业务字段）→「素材描述与识别依据（只读）」→「采集来源」表格。
`description` 一并进入只读区（仍是 AI 生成文本，值同样保留在 `formTags` 中随保存提交）。

实现要点：可编辑区用 `READONLY_KEYS` 过滤（`confidence`、`inference_confidence`、`inference_evidence`、
`visual_evidence`、`style_evidence`），只读区用 `el-descriptions` 渲染；隐藏字段不做任何删除，
`formTags` 原值随保存提交。

测试：`tests/AssetDialog.spec.ts` 5 例——不含"推断依据"、保存载荷仍带 `inference_evidence`、
只读区无输入框、只读区位于所有可编辑字段之后、业务字段仍可编辑。

验证：vitest 15 passed、`vue-tsc` 无错误、`npm run build` 成功。

## 11. 素材详情弹窗二次调整（负责人要求，2026-12-19）

- 删除红框所示说明文字「人工标签修正（保留原始 AI 结果）」，可编辑区不再有该段落；
- 「是否为美甲内容」`is_nail_art` 从可编辑开关移入只读信息区，按 `是 / 否 / —` 纯文本展示
  （开关控件不再出现在弹窗中），值仍在 `formTags` 中随保存提交；
- 只读区标题改为「素材信息与识别依据（只读）」，顺序：是否为美甲内容 → 素材描述 → 视觉判断依据 → 款式判断依据 → 采集来源。

测试：`tests/AssetDialog.spec.ts` 增至 7 例（新增"说明文字已删除""是否美甲内容为只读文本且无开关"）。
验证：vitest 18 passed、`vue-tsc` 无错误、`npm run build` 成功。

## 12. 复核流程重构（负责人要求，2026-12-19）

**流程问题**：识别复核页原本是"任选素材 → 手动运行"，不符合复核语义；手足部复核另在 AI 审核中心；
素材详情里还挂着"重新识别手足部位"按钮，位置突兀。

改版后「识别复核」为统一复核中心，三个页签：

| 页签 | 内容 |
|---|---|
| 甲型甲长复核 | **只列待复核结果**：运行失败、`status=review`、或甲型/甲长为未知且尚无复核记录 |
| 手足部位复核 | 原有专项复核页面（从 AI 审核中心迁入） |
| 单张试用 | 原素材选择区 + 识别面板，仅供临时试跑 |

新增接口（HTTP 契约 39 → 41）：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/recognition/queue` | 待复核队列（`total` + `items`，结构化字段与中文标签） |
| POST | `/api/recognition/runs/{run_id}/review` | 提交复核：`accepted` / `corrected` / `rejected`，修正时必须给出甲型与甲长 |

存储：新增 `recognition_reviews`（append-only，不修改 run 本身）；复核后该 run 从队列移除。

其他调整：素材详情弹窗移除"重新识别手足部位"按钮（移入手足部位复核页签的控件）。

测试：
- 后端 `tests/test_recognition_api.py` 新增 6 例（队列只含失败/未知、已知结果不入队、复核后出队且原 run 不被覆盖、
  写保护与枚举校验、404、分页）。
- 前端 `tests/ReviewQueue.spec.ts` 4 例（中文原因、提交载荷、未知不能提交修正、空态）。
- `tests/Recognition.spec.ts` 改为容器级测试，子页面 stub。

验证：pytest 419 passed、vitest 22 passed、`vue-tsc` 无错误、`npm run build` 成功、validate errors 0。

## 13.1 尺寸回退修正（负责人反馈，2026-12-19）

首版把主图换成 `el-image`，导致弹窗打开时图片尺寸与之前不一致。按负责人要求改为：
**初始尺寸完全保持原样**（仍是 `<img class="detail">`，沿用 `.detail` 的 `max-height:260px` 与自动宽度），
只有点击图片才打开全屏预览。

测试同步改为：断言存在 `img.detail`、点击前无 `ElImageViewer`、点击后 viewer 的 `urlList` 指向该素材且 `zIndex=3000`。
验证：vitest 23 passed、`vue-tsc` 无错误、`npm run build` 成功。

## 14. 手足专项复核精简与失效标记（负责人要求，2026-12-19）

- 移除页面上"启动专项识别"整条工具栏（范围/模型/全字段重打标/重试失败/数量/启动），
  复核页只保留复核动作；重新识别改为任务执行；
- 后端 `GET /api/nail-part-candidates` 增加 `stale`（每行）与 `stale_total`（汇总）：
  源标签与当前 `image_tags(v2)` 不一致、或状态非 `review` 即判失效；
- 前端新增"已失效"标签、失效提示条、候选时间列，失效行不可勾选、不显示"确认部位"；
- 数据现状见 `evidence/hand-foot-candidates-freshness.md`：32 条候选 **全部失效**（0 条可复核）。

测试：`tests/test_nail_part_candidates_api.py` 3 例（源标签变更判失效、源标签一致不失效、已确认不可操作）。
验证：pytest 425 passed、vitest 23 passed、`vue-tsc` 无错误、`npm run build` 成功、validate errors 0。

## 15. 审核入口收敛（负责人确认，2026-12-19）

| 变更 | 说明 |
|---|---|
| 删除「AI审核中心」导航 | 与「识别复核」重复 |
| 「识别复核」两页签 | 甲型甲长复核 / 手足部位复核（「常规复核」「单张试用」均按负责人意见移除） |
| 组件拆分 | `views/Review.vue` → `components/recognition/NailPartReview.vue`，原页面与 `GeneralReview.vue` 一并删除；`GET /api/reviews` 保留（历史契约不动，仅不再有界面入口） |
| 重新识别入口 | 按负责人要求**不保留**（改走任务/命令行） |
| 失效候选 | 清理 20 条（终态 11 confirmed + 1 failed 保留审计），备份见 evidence |

验证：pytest 429 passed、vitest 25 passed、`vue-tsc` 无错误、`npm run build` 成功、validate errors 0。

### 15.1 常规复核移除（负责人反馈，2026-12-19）

「常规复核」是 V2 备用模型复核日志，放在「识别复核」里与其他三个页签语义不一致，已按负责人意见移除：

- 删除 `components/recognition/GeneralReview.vue` 与对应测试，`Recognition.vue` 恢复三页签；
- 后端 `GET /api/reviews` 保留（HTTP 契约不变，仍 41 个操作），只是界面上不再有入口；
- 验证：vitest 24 passed、`vue-tsc` 无错误、`npm run build` 成功。

### 15.2 移除「单张试用」（负责人反馈，2026-12-19）

负责人意见：AI 打标若在入库时即判定正确，就不该靠人工反复重跑与复核，因此"单张试用"这种工程调参入口
不该出现在业务界面。

- 删除 `RecognitionPanel.vue` 及其 7 个用例；`views/Recognition.vue` 收敛为两页签，素材选择器一并删除；
- 写保护提示（UI-DEF-02）迁移到「甲型甲长复核」：`fetchSkill().writes_enabled=false` 时提示
  `NAIL_MEDIA_ENABLE_WRITES=1` 并禁用提交（新增 1 个前端用例，避免回归）；
- `POST /api/recognition/runs`、`GET /api/recognition/runs` 保留（HTTP 契约不变，仍 41 个操作），
  `api/recognition.ts` 的 `runRecognition` 明确标注为命令行/后续任务入口使用；
- 验证：vitest 15 passed、`vue-tsc` 无错误、`npm run build` 成功。

**遗留影响（须记录）**：界面不再有"发起识别"的入口，而 V3 尚未接入 `tag_pipeline` 生产链路
（N06 有意未做），因此复核队列只会包含此前的 2 条真实推理记录。要让队列自动获得"仅需人工确认的结果"，
必须完成 V3 与打标主链路的接线（`--strategy v3` 可选开关），这是下一步工作，不是本页签的问题。

## 16. 素材卡片精简（负责人要求，2026-12-19）

负责人：采集时间、描述、状态这些放在**素材详情**里就够，列表卡片不必堆信息。

| 位置 | 变化 |
|---|---|
| 素材管理 / 智能检索卡片 | 只保留缩略图 + 颜色/款式标签（检索页保留"得分"）；**移除**状态标签、"最近采集"、描述文字 |
| 无标签时 | 显示"暂无标签"，不再回退显示素材编号前 12 位 |
| 素材详情弹窗 | 只读区新增 **识别状态**、**最近采集**；状态用中文标签（如"人工已修正"），不显示 `manual` 等原始值 |

测试：新增 `tests/Media.spec.ts`（2 例：卡片不含采集时间/描述/状态；无标签时不显示原始编号）、
`tests/AssetDialog.spec.ts` 新增 1 例（详情里能看到状态与采集时间且无原始枚举）。
验证：vitest 18 passed、`vue-tsc` 无错误、`npm run build` 成功。

### 15.3 删除单张试跑的接口与客户端封装（负责人要求，2026-12-19）

界面上的「单张试用」页签在 §15.2 已删除，本轮把**残留功能**一并清掉：

| 位置 | 变化 |
|---|---|
| `POST /api/recognition/runs` | 删除（创建试跑） |
| `GET /api/recognition/runs` | 删除（按素材列历史） |
| `GET /api/recognition/runs/{run_id}` | 删除（单条运行详情） |
| `frontend/src/api/recognition.ts` | 删除 `runRecognition` / `fetchRuns`；只保留 skill / queue / review |
| HTTP 契约 | 41 → **38** 个操作（R01 基线 35 + V3 剩余的 skill、queue、review），`tests/test_package_layout.py` 同步 |
| 识别记录来源 | 仅由打标主链路 `tag_pipeline --strategy v3` 产生；复核队列与复核提交保持不变 |

测试重构：`tests/test_recognition_api.py` 改为直接播种 `recognition_runs`（不再经由试跑接口），
并新增"试跑接口已不存在""队列去重""写保护三段校验"等 12 例。
验证：pytest 464 passed、vitest 18 passed、`vue-tsc` 无错误、`npm run build` 成功、validate errors 0。

## 17. 采集改为"登录认证"（负责人要求，2026-12-19）

负责人：删除「确认已获采集及保存授权」勾选框，改成登录认证；并确认真实平台是否需要登录。

### 17.1 事实核实（2026-12-19）

| 平台 | 实时采集是否需要登录 | 依据 |
|---|---|---|
| 小红书 | **需要** | 搜索/详情接口需要登录态；本项目通过 MediaCrawler 扫码登录（`LOGIN_TYPE="qrcode"`） |
| 抖音 | **需要** | 同上（MediaCrawler `dy` 平台，扫码登录） |
| TikTok | 关键词搜索**需要** | MediaCrawler 亦需 cookie；本项目当前只用"给定链接清单"，该模式不需要 |
| 百度图片 | 不需要 | 公开图片检索 |

### 17.2 实现

| 位置 | 变化 |
|---|---|
| 前端「采集任务」 | 删除授权勾选框；新增"平台登录"状态条（已登录 / 需要登录 / 本地导入·无需登录 / 链接清单·无需登录）与"重新检测" |
| `GET /api/collection/sessions` | 新增：返回各平台 `requires_login / logged_in / mode / login_required_for_live / hint` |
| `POST /api/jobs`（kind=collection） | 采集前校验该任务平台登录态，未登录返回 **409** + 中文原因 |
| `POST /api/collection/scheduler/start` | 改为校验所有启用任务的登录态；有未登录任务则 409 并列出 |
| `SchedulerStart` | 删除 `authorized` 字段（授权确认框语义移除） |
| 检测实现 | `nail_media/service/collection/sessions.py`：只判断 MediaCrawler 会话目录是否存在与更新时间，**不读取/不展示 Cookie 内容** |
| HTTP 契约 | 39 个操作（38 + sessions 查询） |

### 17.3 模式区分（关键）

`live`（实时抓取，需登录）/ `import`（本地导出导入，无需登录）/ `link_list`（链接清单，无需登录）。
当前配置：小红书=import、抖音=import、TikTok=link_list、百度=live → 因此界面现在显示"无需登录"；
一旦切到 `live`（配置 `specified_ids`+`project`），立刻要求登录。

验证：pytest **474 passed**（新增 8 例登录态测试 + 2 例 API 网关测试）、vitest **21 passed**（新增 3 例）、
`vue-tsc` 无错误、`npm run build` 成功、validate errors 0。

### 17.4 方案 A：真正的"去登录"（负责人选定）

| 位置 | 实现 |
|---|---|
| `nail_media/service/collection/login_runner.py` | 生成"只登录不采集"脚本放入 MediaCrawler 工程，用其 `uv run python` 执行；登录成功即关闭浏览器退出；进程结束后删除临时脚本 |
| `POST /api/collection/sessions/{platform}/login` | 启动扫码登录（写开关 + Origin 校验）；返回 202 + 日志位置 |
| `DELETE /api/collection/sessions/{platform}/login` | 取消登录（SIGTERM 进程组 + 清理脚本） |
| `GET /api/collection/sessions` | 增加 `login_supported` / `login_running` / `login_started_at`，界面 3 秒自动检测，扫码成功后标签自动变"已登录" |
| 前端 | 未登录平台显示"去登录"，登录中显示"取消登录" |
| HTTP 契约 | 41 个操作（39 + login 启动/取消） |

失败提示已汉化：缺依赖 → 提示 `uv sync`；缺浏览器 → 提示 `playwright install chromium`；
端口占用 → 提示关闭其它采集进程；超时 → 提示重新登录。原始日志不进入界面。

真实运行验证（2026-12-19）：点击抖音"去登录"后浏览器被拉起，MediaCrawler 日志出现
`[DouYinLogin.login_by_qrcode] Begin login douyin by qrcode`，`GET /api/collection/sessions`
回报 `login_running=true`；等待人工扫码。

验证：pytest **485 passed**（新增 9 例登录进程测试 + 2 例接口测试）、vitest **23 passed**、
`vue-tsc` 无错误、validate errors 0。

### 17.5 真实运行发现并修正的问题

1. **默认路径解析错**：`DEFAULT_PROJECT` 原为相对路径 `../../MediaCrawler`，依赖启动时的
   工作目录，首次真实点击直接 `FileNotFoundError`。改为按 `sessions.py` 文件位置解析仓库根
   目录，再取兄弟目录 `../MediaCrawler`，与工作目录无关。
2. **平台未显式设置 → 登录态写错 profile**：MediaCrawler 的 `USER_DATA_DIR = "%s_user_data_dir"`
   由 `config.PLATFORM` 决定，而其默认值是 `xhs`。只实例化 `DouYinCrawler` 而不改
   `config.PLATFORM`，抖音登录态会写进 `xhs_user_data_dir`（已实测复现：17:28 启动抖音登录，
   生成的却是 `xhs_user_data_dir`）。修正为脚本内显式 `config.PLATFORM = "dy"/"xhs"`，
   并加测试断言；受污染的目录已删除。
3. **"有会话目录" ≠ "已登录"**：界面判断登录态只看目录存在会把空 profile 当成已登录。
   现在区分 `session_present`（真实会话目录是否有内容）与 `requires_login`（当前模式是否必须），
   "去登录"按钮按 `login_supported && !session_present` 显示。

真实运行结果：点击抖音"去登录"后浏览器拉起，日志出现
`[DouYinLogin.login_by_qrcode] Begin login douyin by qrcode`，profile 目录只出现
`dy_user_data_dir`，`GET /api/collection/sessions` 回报 `login_running=true`；人工扫码前
进程保持等待，"取消登录"可正常 SIGTERM 并清理临时脚本。

### 17.6 负责人用手机号+验证码登录小红书后暴露的两个问题

1. **僵尸进程导致"永远登录中"**：`subprocess.Popen` 起了子进程但从未 `poll()`/`wait()`，
   子进程退出后变成 `<defunct>`，`os.kill(pid, 0)` 仍成功，界面持续显示"登录中，等待扫码"。
   现在跟踪 `Popen` 并 `poll()` 回收，同时 `_alive()` 用 `ps -o stat=` 识别僵尸（`Z`），
   进程结束即清理状态文件与临时脚本。实测：20:03:05 登录成功 → 修复后接口立刻回到
   `login_running=false`。
2. **profile 目录 ≠ 已登录**：原判定是"会话目录有条目就算登录"，而浏览器一启动就会建目录、
   写一堆无关 cookie，导致**没扫码的抖音被显示成"已登录"**。实测证据：抖音 profile 有 37 条
   cookie，但 `sessionid/sessionid_ss` 不存在；小红书 18 条 cookie 中 `web_session` 加密值长度 83。
   现改为**只看平台会话 cookie 是否存在**（`length(encrypted_value) > 0`），不读取任何值，
   并新增 `session_verified` 表示"能否判定"（cookie 库损坏时为 false，界面如实提示而不是假装未登录）。
3. 界面文案同步：真实登录过 → "已登录"（与任务模式无关）；未登录且当前模式免登录 →
   "本地导入 · 未登录"，并照样显示"去登录"。

验证：pytest **491 passed**（新增僵尸进程、空 cookie、无会话 cookie、cookie 库不可读等 5 例）、
vitest **25 passed**、`vue-tsc` 无错误、validate errors 0。

## 18. 实时采集 / 手动启动采集（负责人追问后的补齐）

调查结论：**代码里有实时采集，但产品里走不通**。

1. `nail_media/task/local_jobs.py` 的 collection 分支仍然要求 `authorized=True`，
   而上一轮已把界面的授权勾选框删掉，请求里不再带 `authorized` → **点"立即执行"实际返回 400**。
   现已改为只要求 `task_id`（前置条件由接口层做登录校验），`--confirm-authorized` 保留但不再强制。
2. 界面无法配置实时采集：表单对小红书/抖音只给了"本地导入目录"，没有"链接或 ID"，
   也没有 `specified_ids` 字段 → 只能手工改 JSON。现已支持：
   采集方式单选（实时采集 / 本地导入）、多行"链接或 ID"输入、任务列表新增"采集方式"列。
3. 实时采集与本地导入同时存在会让执行结果不可预期 → 保存时互斥：有 `specified_ids` 就
   `mode=detail` 且清空 `input`；实时任务不允许改成导入任务（422，附中文原因）。
4. `mediacrawler_runner` 原来强制要求任务里有 `project` 路径；界面建的任务不再填路径，
   统一走 `sessions.project_dir()` 解析（任务 → `NAIL_MEDIA_CRAWLER_PROJECT` → 仓库兄弟目录）。
5. 统一执行入口 `execute()` 增加登录校验：CLI/调度器路径遇到未登录实时任务直接
   `blocked` + 诊断码 `login`（"需要登录 / 重新登录平台后手动执行任务"），不会静默跳过。

关键词搜索（小红书/抖音）**仍未实现**：MediaCrawler 搜索模式在上游限制不可靠，实时采集只支持
指定内容。这一点在文档与界面上都写清楚了，不做"看起来能用其实采不到"的入口。

验证：pytest **498 passed**（新增 7 例实时任务：保存/互斥/校验/编辑/未登录拦截/执行入口拦截）、
vitest **27 passed**（新增 2 例：采集方式列、链接输入保存）、`vue-tsc` 无错误、build 成功、
validate errors 0。

## 19. 按关键词自动发现（负责人要求："这个是要的"）

之前文档里写着"小红书/抖音关键词搜索未实现"，导致实时采集只能手贴链接，实际不可用。
本项补齐 search 模式：

| 项 | 结果 |
|---|---|
| 采集方式 | 小红书/抖音三选一：关键词发现 / 实时采集（指定内容）/ 本地导入；列表显示"采集方式" |
| 命令 | `--type search --keywords <kw> --start 1 --crawler_max_notes_count N --get_media true --save_data_option jsonl` |
| 与 detail 共用 | `_base_command()` / `_import()` 统一构造，避免两份命令漂移 |
| 登录约束 | `search` 属于 `LIVE_MODES`，未登录 → `blocked` + 诊断 `login`；界面 409 提示 |
| 校验 | 关键词与本地导入目录互斥（422）；实时/发现任务不能被改成导入任务 |
| 真实运行 | 关键词"美甲"、limit 3 → 3 post / 6 image / 6 video，95 秒，success，写入 `/tmp/nail-search-sandbox`，真实库未动 |
| 相关性 | 抓到"复古红""碎钻紫豹纹""水光碎钻"等美甲内容，符合预期 |

限制：小红书按页返回 20 条，实际抓取可能多于导入条数；抖音 search 未做真实运行（登录态已失效）。

验证：pytest **508 passed**（新增 10 例：search 命令构造/平台映射/缺关键词/项目缺失/退出码/provenance/
execute 分发/关键词任务保存与互斥/未登录拦截）、vitest **28 passed**、`vue-tsc` 无错误、build 成功、
validate errors 0。

## 20. 立即执行不再弹浏览器

负责人截图显示点"立即执行"会弹出新窗口（Chrome 顶部"自动测试软件正在控制 Chrome"）。

- 原因：MediaCrawler `HEADLESS/CDP_HEADLESS` 默认 False 且 `ENABLE_CDP_MODE=True`，我们的命令行
  又写死 `--headless false`。
- 处理：采集运行默认 `--headless true`（后台静默）；任务新增"运行时显示浏览器"开关，默认关，
  排查风控/验证码时才开。扫码登录仍必须可见浏览器，不受影响。
- 真实验证：`--headless true` + 关键词"美甲" limit 2 → `Xhs Crawler finished`，产出
  `search_contents_2026-12-19.jsonl`，无窗口。
- 顺带修正：`test_collection_live_task` 原先用真实素材库根目录，本机有任务在跑时撞生产锁（409），
  改为独立临时根目录。

验证：pytest **511 passed**、vitest **29 passed**、`vue-tsc` 无错误、build 成功、validate errors 0。

## 21. 后台任务状态在接口重启后不再丢失

负责人真实运行（20:21–20:33，成功）期间接口重启过，`GET /api/jobs` 一直显示"未知"。

- `Jobs.status()` 原逻辑：内存里没有 `Popen` 就返回 `unknown`，无论任务是否早已结束。
- 现改为 `recovered_state()`：进程存活 → `running`；已退出 → 用 `collection-history.jsonl` 中
  本次运行（`started` 对齐）的结论；采集类无历史 → `finished`（界面"已结束（结果见采集历史）"）。
- 僵尸进程同样不算存活（`ps -o stat=` 判定），避免像登录流程那样"永远运行中"。

实测：重启后 `GET /api/jobs` 由 `unknown` 变为 `success`，任务表四个任务状态正确。

验证：pytest **514 passed**（新增 3 例：重启后按历史恢复、进程存活、僵尸不算存活）、
vitest **29 passed**、validate errors 0。

## 22. 素材卡片"暂无标签"（负责人截图）

结论：不是打标全失败，是三类原因混在一个文案里。

1. **自动打标只处理少量图**：采集后 `primary_tags` 用 `limit=min(20, 任务 limit)`，且只跑聚类代表图。
2. **重复图没有自己的标签行**：`representatives_only` 设计使然，但卡片按自身行显示 → 永远"待打标签"。
   现改为：自身无标签行时回退到同簇代表图的 v2 标签（`status=inherited`，界面"沿用同图标签"）。
3. **review 状态 payload 颜色/款式为空**：模型自己要求人工复核（款式证据不足、内容类型冲突等），
   卡片现在显示"待人工复核"而不是"暂无标签"。

新增"待打标签 N 张 + 补打标签"入口（`POST /api/jobs kind=tags`），并把 `retry_failed` 真正传给打标链路
（此前被忽略）。`finished` 状态与标签字典"美甲成品"撞名，任务状态改用 `ended`。

真实执行：补打 55 张（约 9 分钟）→ 待打标签 55→1→0；最终 256 张素材
success 174 / review 57 / inherited 1 / manual 24 / pending 0，`integrity_check=ok`，人工标签 24 条未动。

验证：pytest **517 passed**（新增 3 例：重复图继承、pending 归零、review 计数）、vitest **29 passed**、
`vue-tsc` 无错误、build 成功、validate errors 0。

## 23. 打标"一次做完"，不再让用户反复点补打

负责人要求：可以慢，但要尽力自己打完，不要让用户重复操作。

查到的根因（不只是"打标 20 张上限"）：

1. **partial 采集完全不加工**：`collection_admin` / `orchestrator` 只在
   `status in ('success','empty_or_filtered')` 时跑 postprocess。真实库里 `baidu-cat-eye`
   最近一次就是 `partial`（个别 403）→ `processing: []` → 新增素材一张都没打标。
2. **打标上限 min(20, limit)** 且只跑聚类代表图 → 欠账累积。
3. **17 张素材根本没进聚类**：没进聚类的图被代表图过滤排除，永远打不到标签
   （重跑 `cluster_pipeline` 后 273/273 全部入簇，0 报错）。

修复：

| 项 | 变化 |
|---|---|
| 打标目标 | `drain_limit()`：至少保留原行为，同时把当前**全部**待打标量做完，上限 `TAG_DRAIN_CAP=400` |
| 失败重试 | 加工阶段固定 `retry_failed=True`，偶发 `json_invalid` 自愈 |
| 聚类前置 | `with_prerequisites()`：只勾 AI 标签时自动补 `cluster`，避免代表图过滤空转 |
| partial 也加工 | 只要有新增素材（images/videos > 0）就跑加工，不再要求完全成功 |
| 新任务默认 | `postprocess = ['cluster','primary_tags']`，新建任务即自动打标 |
| 报表口径 | `pending_tag_count()` 统计全部未打标资产（含未入簇的），不再漏报 |

真实执行：重跑聚类（273/273 入簇，0 错误）→ `POST /api/jobs kind=tags` 跑完 18 张，
待打标签 18→0；273 张素材现在 pending 0 / review 60 / inherited 1 / manual 24，
`integrity_check=ok`，人工标签 24 条未变。

验证：pytest **525 passed**（新增 8 例：排空上限、聚类前置、partial 仍加工、报表口径）、
vitest **29 passed**、`vue-tsc` 无错误、build 成功、validate errors 0。

## 24. 百度采集"失败"排查（负责人截图）

截图内容：`baidu-cat-eye 百度图片 结果=部分可见 加工结果=未执行 失败原因=配置错误`。

真实数据（`collection-history.jsonl` 最后一条 baidu 事件）：

```
status=partial  found=18  inserted=17  downloaded=17  duplicates=0
errors=["configuration"]
download_metrics: p3-pc-sign.douyinpic.com 403 ×3 / p26-sign.douyinpic.com 403 ×1 / wx1.sinaimg.cn 403 ×1
```

结论：**任务没失败，18 张里成功入库 17 张，只有 1 张图片坏掉**（403 被存成网页/图片被截断），
但错误被 `classify(ValueError)` 归成 `configuration` → 界面显示"配置错误 / 检查任务参数、导入路径和依赖"，
完全误导；而且"加工结果=未执行"是上一轮修掉的 partial 不加工问题（那些图片后来已补打标签）。

修复：

| 项 | 变化 |
|---|---|
| 错误粒度 | icrawler 单张图片失败记为 `{failure_code, name, error}`，能指出是哪张图、什么异常 |
| 错误分类 | 循环内图片解析异常归为 `image_invalid`（个别图片无法下载或解析，可重试），不再冒充配置错误 |
| 运行结果文案 | 新增 `runStatus()`：`partial` → "部分成功（有素材失败）"。原来走 `zh()` 用的标签字典里 `partial='部分可见'`（款式可见度），属于同名值语义串台 |
| 数量提示 | 诊断下方补充"2 张未能入库，其余 17 张已入库" |
| 旧记录 | 历史里已存的旧事件仍是旧文案（不会回溯改写）；新运行起正确 |

验证：pytest **526 passed**（新增 1 例：坏图归类为 image_invalid 并给中文处置建议）、
vitest **31 passed**（新增 2 例：partial 不再显示"部分可见"、失败数量摘要）、
`vue-tsc` 无错误、build 成功、validate errors 0。
