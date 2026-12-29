# 素材加工（editing，第一期）

本地素材加工工作台：裁剪、缩放、锐化、降噪、超分辨率（Real-ESRGAN）、成品导出，
人工审核后才允许发布到云端作品清单；不覆盖原图、不改小程序的既有作品 ID（`cloud_<原图 sha 前 12 位>`）。

- 规则：`sdd/specs/domains/media-editing/spec.md`（EDIT1-BR-001..009）
- 变更：`sdd/changes/active/CHG-20261223-001-media-editing/`
- 第二期（自然语言智能裁剪）未注册、本版本不包含。

## 1. 默认关闭与开启

功能默认**关闭**（`config/production.json` 的 `"editing": {"enabled": false}`）。

- 开启方式（二选一，环境变量优先）：
  - 环境变量 `NAIL_MEDIA_EDITING_ENABLED=1`（临时调试）；
  - 修改 `config/production.json` 的 `editing.enabled: true`（正式开启）。
- 关闭时：`GET /api/editing/capabilities` 仍可读（返回 `enabled: false`），其余 `/api/editing/*`
  返回 `503 {"detail": {"code": "FEATURE_DISABLED", ...}}`；工作台菜单与素材加工入口不显示。
- 写入统一受既有写保护约束：需 `NAIL_MEDIA_ENABLE_WRITES=1` 且请求 Origin 在白名单内。

## 2. 环境与模型

```bash
# 安装可选依赖（第一期只需 opencv，超分复用已装 torch/numpy/Pillow）
.venv/bin/pip install -e '.[editing]'

# 检查超分权重是否就绪（离线；缺失返回退出码 1，不创建任何文件）
bash scripts/editing_model_setup.sh --check

# 下载官方权重（需网络；按 models.lock.json 校验 sha256 与字节数，失败会清理临时文件）
bash scripts/editing_model_setup.sh --download-super-resolution
```

- 权重位置：`runtime/models/super_resolution/`（已 gitignore）；可用 `NAIL_MEDIA_MODEL_DIR` 指定其它目录。
- 设备：`NAIL_MEDIA_SR_DEVICE=cpu|mps`，默认 `mps`（Apple Silicon）。
- 权重不可用 / sha 不匹配 / 缺少依赖时，`super_resolution` 明确不可用（`MODEL_UNAVAILABLE`），
  **不会退回普通插值**；运行时不自动下载。
- 其它工具（裁剪/缩放/锐化/降噪/导出）无模型依赖。

## 3. 数据库迁移与运行

```bash
# 迁移（幂等；自动备份到 backups/；已有数据不受影响；会尝试切到 WAL）
.venv/bin/python -m nail_media.repository.editing_migration \
  --db runtime/media-library/catalog.sqlite3 --root runtime/media-library

# 回滚（必须显式确认；先读输出再决定）
.venv/bin/python -m nail_media.repository.editing_migration --rollback --confirm ...

# 执行一次任务（前台）
.venv/bin/python -m nail_media.task.editing_worker --root runtime/media-library --once

# 常驻消费队列（建议由启动脚本设置硬超时看门狗）
.venv/bin/python -m nail_media.task.editing_worker --root runtime/media-library \
  --loop --poll-seconds 1 --max-seconds 1800
```

- 单机单 worker：执行时持有 `production.lock`，与采集/打标/发布互斥；被占用时返回 `blocked`（不是失败）。
- 取消：`POST /api/editing/tasks/{id}/cancel` 写取消意图，worker 在步骤边界生效；
  硬超时（`--max-seconds`）用 SIGKILL 结束进程，运行租约到期后由下一次 worker 恢复。
- **WAL**：迁移会把库切到 WAL，需要素材库目录可写（`-wal`/`-shm` 文件同目录）。
- 中间产物为无损 PNG，文件名 `<步骤号>-<sha256>.<扩展名>`，写入先 `.tmp-*` 再原子替换。

## 4. 成品、审核与发布

- 成品登记在 `asset_derivative`；人工审核 `PENDING → APPROVED / REJECTED`（拒绝必填原因）。
  质量门只给软提示（模糊/亮度），不代替人工。
- 发布预演：`POST /api/editing/derivatives/{id}/publish`（默认 `dry_run: true`）返回
  旧/新图片 URL、作品编号、图片位置、成品对象 key、`expected_manifest_sha`（发布后整份清单的 sha256）。
- 真实发布（必须同时满足）：
  1. 成品 `APPROVED`；
  2. 请求过写保护 + `confirm_authorized: true`；
  3. 带预演返回的 `expected_manifest_sha`；
  4. **环境闸门 `NAIL_MEDIA_PUBLICATION_ENABLE_REAL=1`**：外部写者（小程序云函数等）尚未统一走发布锁、
     COS 不支持 CAS，未显式确认前真实写入一律被阻断（403）。
- 真实发布协议：持生产锁 + `works-manifest.lock` → 核对远端清单与本地权威源一致、原图未被删除 →
  备份旧清单到 `backups/works-manifest-*.json` → journal `PREPARED → UPLOADED → PUBLISHED` →
  上传成品对象并 HEAD 校验 → 写远端 `meta/works.json` → 原子替换本地 `config/works-source.json`。
- 远端成功而本地写入失败：发布记录进入 `RECONCILIATION_REQUIRED`，该作品后续发布被 409 阻断，
  直到人工回滚或核对落定：
  ```bash
  # 人工核对后落定（PUBLISHED 或 ROLLED_BACK）
  .venv/bin/python -m nail_media.service.editing.publication_service \
    --root runtime/media-library --resolve <publication_id> PUBLISHED
  ```
- 回滚：`POST /api/editing/publications/{id}/rollback`（同样需写保护 + 授权 + `expected_manifest_sha`），
  恢复旧 URL，**不删除成品对象**。
- 作品身份：`works.json` 新增可选 `imageSources[]`（与 `images` 同序：`sourceSha`、`derivativeId`、`outputSha`）；
  旧作品从 URL 推导原图身份。**禁止把成品输出 SHA 当作作品/原图身份**。
- 成品对象地址：`nails/derivatives/<原图 sha>/<成品 sha>.<扩展名>`（扩展名随成品真实格式，通常 `.webp`）。

## 5. 删除兼容

- 云端孤儿检测与 `/api/cloud/delete` 保护被作品引用的 `nails/derivatives/` 对象（`protected: true` / `rejected`）。
- 下架（`/api/cloud/delete-assets`）按原图身份下架作品并打原图 SHA 标记，不删成品对象。
- 永久删除（`/api/cloud/permanent-delete`）：素材存在加工成品或发布记录时返回 **409 `DERIVATIVE_EXISTS`**，
  不静默级联；需先在加工工作台人工处理。
- 已删除（有删除标记）的原图禁止被重新发布。

## 6. 环境变量

| 变量 | 作用 | 默认 |
|---|---|---|
| `NAIL_MEDIA_EDITING_ENABLED` | 覆盖 `config/production.json` 的 `editing.enabled`（1/true/yes/on 为开） | 未设置（读配置，默认关） |
| `NAIL_MEDIA_MODEL_DIR` | 超分权重目录 | `runtime/models/super_resolution` |
| `NAIL_MEDIA_SR_DEVICE` | `mps` / `cpu` / `auto` | `mps` |
| `NAIL_MEDIA_PUBLICATION_ENABLE_REAL` | 真实发布闸门（必须为 `1`） | 未设置（阻断） |
| `NAIL_MEDIA_ENABLE_WRITES` | 既有写保护总开关（所有写接口） | 未设置（禁写） |

## 7. 工作台

- 入口：素材管理页「加工」/「加工选中素材」，或功能开启后左侧菜单「素材加工」。
- 页面：左侧素材（状态筛选、翻页）→ 中间原图/成品对比（滑杆 + 同步缩放）与版本审核 →
  右侧有序步骤、参数、输出预估、开始加工；下方任务列表（成功/失败/取消计数、错误中文文案、
  步骤进度、取消、重试）。任务每 2 秒刷新，离开页面或全部终态后停止。
- 审核：批准/拒绝（拒绝必填原因）；切换版本只查看，不触发发布。
- 发布弹窗：旧/新图片、作品编号、图片位置、清单摘要、明确授权勾选；409 冲突会自动重新预演并要求重新确认。
- 素材详情弹窗：展示该素材的加工版本、审核状态与当前发布状态，可打开原图/成品对比。

## 7.1 素材列表筛选查看已批准成品（CHG-20261223-006）

素材管理工具栏新增「素材范围」筛选（仅在素材加工功能开启时显示）：

- **原始素材**（默认）：原有列表、云端批量上传/删除、加工入口不变。
- **加工成品（已通过）**：只读列出 `review_status=APPROVED` 的成品（待审核/已拒绝不出现），显示成品缩略图、第 N 版与类型（精修/超分/裁剪/预览）、来源原图缩略图、处理方案、成品尺寸、审核状态与时间、发布状态；点「对比」弹窗并排查看原图与成品。
- 该视图只读、本地查看：不复制文件到 `images/`、不新增 `crawler_assets`、不改小程序作品 ID、不触发云端发布；发布仍需在工作台走带授权的发布流程。
- 接口：`GET /api/editing/derivatives?review_status=APPROVED&source_sha=&limit=&offset=`（只读，默认 20 条/页，上限 100；非法状态 422；功能关闭 503）。
- 云端操作弹框（`EDIT1-BR-015`）：素材管理（原始素材）工具栏右侧「云端操作」按钮打开弹框，弹框内承载云端上传、云端删除、删除标记与永久删除；页面列表/卡片下方不再内联铺开
- 视图切换：素材管理工具栏提供「切换为卡片视图 / 切换为列表视图」按钮，原始素材与加工成品两个范围都支持；同一时刻只显示列表或卡片中的一种，选择会记在浏览器本地；卡片模式下不显示依赖勾选的云端批量操作条，点击卡片打开素材详情（原始素材）或原图/成品对比（加工成品）；智能检索页始终为卡片视图。

## 8. 已知限制

- 单机单 worker，跨机并发不保证。
- 超分输出上限：任一边 ≤ 4096 像素、总像素 ≤ 16M；4 倍超分 1080×1920 会超限，需先 `resize`（长边 ≤ 960）。
- 现有配方 `recipe.schema.json` 无背景色参数：透明图导出 JPEG 会被拒绝（改 PNG/WebP 或先不透明化）。
- 第一版发布入口需人工填写作品编号与图片位置（无作品清单接口下拉）。
- 未做真实浏览器人工点选/真机验收前，不视为业务验收通过。

## 8.1 新增工具：去水印与背景虚化（CHG-20261223-004）

工作台「处理方案」的"添加可选步骤"里新增两个按钮，均最多添加一次：

### 去水印（watermark_removal）
- **自动检测文字水印**（默认）：用本机 macOS Vision OCR 找出图片文字，只修复匹配平台/账号水印关键词的文本行
  （小红书、抖音、快手、微博、视频号、淘宝、天猫、水印、公众号、@、xiaohongshu、douyin 等）。
  实测真实素材里大量图片带教程字幕，几何"边角短文字"规则会误删字幕，因此自动模式**只认关键词**；
  识别不到水印时该步显示"跳过"，不会失败也不会改动图片。
- **手动指定区域**：给出像素坐标 左边起点 / 上边起点 / 区域宽度 / 区域高度，修复该矩形（可用于
  OCR 认不出的纯图标 logo、账号小字或自定义水印）。区域越界或超过画面 60% 会被拒绝。
- 可调：边距 padding（0-64，默认 8）覆盖文字边缘；修复半径 radius（1-15，默认 4）。
- 实现：OpenCV Telea 修复；输出无损 PNG，保留 alpha/ICC，不修改原图。
- **限制**：不是生成式 AI 消除——纯色/简单背景上的文字较自然，复杂纹理背景上修复处可能发糊/有痕迹；
  半透明大 logo、复杂花纹上的水印建议先裁剪或人工修图。成品必须经人工审核（APPROVED）后才能发布。

### 背景虚化（background_blur）
- 自动找出手部/美甲主体保持清晰，背景做高斯虚化；参数：背景虚化强度（1-30，默认 12）、
  边缘过渡（0-20，默认 4，羽化主体边缘避免生硬）。
- 遮罩来源：macOS 14+ 自带的 Vision 前景实例遮罩（离线、无需下载权重）。系统不支持时该工具在能力接口
  标记不可用并给出中文原因，界面不给添加按钮；不静默降级成其他算法。
- 未检测到主体、主体过小或整图都被识别为主体时该步"跳过"，不报错。
- 输出无损 PNG，保留尺寸/alpha/ICC，不修改原图。
- **限制**：如果画面里手部与背景颜色/纹理接近或主体占比很小，遮罩边缘可能不完美（可用"边缘过渡"缓解）；
  不做人像/多主体精细分层；观感需人工验收。

### 去除图片文字（`text_removal`）

面向"整张图上的文案/教程字幕都要去掉"的场景（`EDIT1-BR-012`，添加可选步骤「去除文字」）。

- **自动删除全部文字**（默认）：用本机 macOS Vision OCR 找出图片上的全部文字框，按「最低置信度（0-1，默认 0.3）」过滤后整块修复；与「去水印」不同，**不做关键词筛选**，教程字幕/文案也会被删除。
- **手动指定区域**：不调用 OCR，按像素矩形 `x/y/width/height` 删除（OCR 漏掉的旋转字/艺术字可用）。
- 可调：边距（0-64，默认 8）、修复半径（1-15，默认 4）。
- 没识别到文字 → 该步跳过（不改图）；区域越界或超过画面 60% → 拒绝；本机 OCR 不可用 → 自动模式明确提示改用手动区域。
- 保留原尺寸、透明通道与 ICC，输出无损 PNG，不改原图。
- 限制：Telea 修复式而非生成式，人像/复杂花纹背景上的大段文字去除后可能留痕或发糊；成品必须人工审核「批准」后才能发布。


## 8.3 拼图切图（CHG-20261224-003，EDIT1-BR-016）

用于把「多张美甲图片拼成一张」的素材切成独立图片，核对后入库为新的美甲素材。

- 入口：素材加工工作台「原图 / 成品对比」栏右上角「拼图切图」（先选素材）。
- 切图方式：**自动识别分隔**（适合带白边/浅色间隔的拼图；单张照片里的普通纯色背景不会被误切）；或**手动指定行列**（1-6 行/列，最多 25 张）。可勾选「自动裁掉每张切图边缘的白边/间隔」。
- 预览：只写临时预览（`runtime/media-library/splits/<plan_id>/`），不改原图、不新增素材；界面显示识别行列、每张切图缩略图与尺寸，可取消勾选不需要的切图。
- 入库：必须勾选「我已核对所选的 N 张切图」后点「确认核对并入库」。选中的切图写入 `images/<切图sha>.png` 并登记 `crawler_assets`（素材身份为切图自身 sha256，payload 记录 `source=collage_split`、原图 sha、切图序号与切图框）；原图不变；已存在的相同 sha 直接复用不重复入库；新素材在素材管理中显示为待打标，后续走既有打标/识别复核流程；不自动上传云端。
- 接口：`POST /api/editing/splits/preview`、`GET /api/editing/splits/{plan_id}/tiles/{index}/image`、`POST /api/editing/splits/{plan_id}/commit`；写保护/来源校验/功能开关/生产锁沿用既有编辑约定（写关闭或缺少 Origin 403，功能关闭 503，原图变化或生产锁占用 409，参数非法 422，预览不存在 404）。

## 9. 真机 / 人工验收清单（需人工执行）

1. 开启功能（临时：`NAIL_MEDIA_EDITING_ENABLED=1` 重启后端 + 刷新前端）。
2. 采集/选择一张真实素材 → 配置步骤（质量检查 + 锐化 + WebP 导出）→ 开始加工。
3. 启动 worker（`--once` 或 `--loop`），确认任务从排队→处理中→已完成，页面 2 秒内自动更新。
4. 中间/对比：拖动对比滑杆、调整缩放，确认两张图坐标对齐且初始尺寸不变。
5. 审核：拒绝（不填原因应被拦）、填原因拒绝、再批准。
6. 发布预演：填写作品编号与图片位置，核对旧/新图片与清单摘要；不勾授权时提交按钮不可用。
7. 发布真实提交：确认 `NAIL_MEDIA_PUBLICATION_ENABLE_REAL=1` 时才可用；完成后云端 `meta/works.json` 含新
   `imageSources`，小程序端旧客户端能忽略新字段并看到新图；回滚后恢复旧图且成品对象仍存在。
8. 删除兼容：云端对象页成品标「成品受保护」；对已有成品的素材做永久删除应返回中文 409 提示。
9. 窄屏（≤ 700px）与键盘 Tab 可达性检查。
10. 超分真机：用低清素材跑 2 倍超分，人工评价款式保真（文字/亮片/猫眼是否失真），失真不得自动发布。
11. 去水印：选一张带平台账号文字的水印图 → 添加「去水印」（自动）→ 运行 → 对比确认水印文字消失、其它区域没被误改；再用「手动指定区域」框一处水印复验。
12. 背景虚化：任选一张美甲图 → 添加「背景虚化」→ 运行 → 对比确认背景变模糊、手部/美甲保持清晰、边缘过渡自然。
13. **去除文字**：选一张带教程字幕/文案的图 → 添加「去除文字」（自动删除全部文字，默认最低置信度 0.3）→ 开始加工 → 对比确认文字被去除、非文字区域未变、无文字的图显示跳过；复杂纹理背景上的效果记录到人工验收备注。
