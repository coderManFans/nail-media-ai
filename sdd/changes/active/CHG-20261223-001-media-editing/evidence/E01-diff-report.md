# E01 差异报告：规格包 vs 实际源码

基线：分支 `feat/cos-upload` @ `21b26a22aef158d3659bade281bffd4c3ce9f0fe`（`21b26a2`），导入时切出 `feat/media-editing-phase1`。
规格包：`sdd/specs/nail-media-editing-sdd-phase1-phase2/`（随包，非 Git HEAD；包自述基于
`nail-media-ai-20261223-123739.zip`，该 zip 生成时间 2026-12-23 12:37）。
本报告只陈述差异，不改业务代码；处理结论见每条的"处理"。

## A. 已核对一致（包内 `docs/source-review.md` 的源码线索成立）

| 线索 | 实际 |
|---|---|
| `api/application.py` 用 `ROUTERS + register(app, ctx)` | 成立（`ROUTERS` 9 个模块，`create_app` 循环注册） |
| `api/context.py` `db()` 只读；`check_write` 要求 `NAIL_MEDIA_ENABLE_WRITES=1` 且 Origin 在白名单 | 成立（`mode=ro` URI；`ALLOWED_ORIGINS` = 127.0.0.1/localhost:5173,5174,8000） |
| `common/production_lock.py` fcntl 非阻塞，支持 inherited_fd | 成立（`production_lock(root, inherited_fd)`，`samestat` 校验） |
| `task/local_jobs.py` 固定 argv、无 shell | 成立（`Popen([sys.executable,"-m",*args], pass_fds=(fd,))`，无 `shell=True`） |
| `repository/catalog.py` 读 `crawler_assets(sha256,phash,payload)` | 成立（生产库 426 行，列名一致） |
| `tool/media/image_processing.py` 有 `inspect_image` / `similar` | 成立 |
| `api/routers/cloud.py` 有 upload/delete/delete-assets/permanent-delete/deleted-marks | 成立（7 条 `/api/cloud/*` 路由） |
| `scripts/publish_works.py` 用权威源 `config/works-source.json` | 成立（328 条；首条 `cloud_0342d3043b2e`，URL 中 sha 与 ID 前 12 位一致） |
| 作品 ID = `cloud_<原图 sha 前 12 位>` | 成立（`frontend/src/composables/useWorkspace.ts` `workIdOfSha`；328 条全部匹配 `^cloud_[0-9a-f]{12}$`） |
| Skill 组织参考 `service/recognition/skill_loader.py` + `nail-media-skills/` | 成立 |
| 前端入口 `useWorkspace.ts` / `App.vue` / `views/Assets.vue` / `components/AssetDialog.vue` / `views/CloudUpload.vue` | 存在（注意 `Assets.vue`、`CloudUpload.vue` 在 `views/`，`AssetDialog.vue` 在 `components/`） |
| `pyproject.toml` Python>=3.12、Pillow 已依赖、extras vision/ocr/api/cloud | 成立（Pillow>=10,<13；**尚无** `editing` / `editing-ai` extras → E03 新增） |
| 契约测试 `tests/test_package_layout.py` / `test_works_manifest.py` / `test_interaction_sync.py` | 存在（契约测试硬编码 50 个操作，见 D-10） |

## B. 需要处理的差异与冲突

**D-01 路径不一致（导入问题，非冲突）**
用户给出的 `CODING_AGENT.md`、`docs/source-review.md`、`docs/architecture.md`、`docs/publication.md`、
`sdd/changes/active/CHG-20261223-001-media-editing/` 在项目根都不存在，它们位于包目录
`sdd/specs/nail-media-editing-sdd-phase1-phase2/` 下。
处理：第一期变更集导入到真实路径 `sdd/changes/active/CHG-20261223-001-media-editing/`；
领域规格新建 `sdd/specs/domains/media-editing/spec.md`；包目录保留为来源存档，不改动。

**D-02 规则 ID 与现有 validator 不兼容（硬冲突；已获用户决策「保留原编号」）**
`sdd/scripts/validate.py` 的规则正则为 `^\s*-\s+([A-Z]+-[A-Z]+-\d{3})\b`，首段不允许数字。
实测 `findall("- EDIT1-BR-001：…")` → `[]`，`findall("- EDIT-BR-001：…")` → `['EDIT-BR-001']`。
后果：`EDIT1-BR-*` 会被判为"无规则领域"，`change.json` 的 `affected_rules` 全部报 `Invalid affected rule`。
**用户 2026-12-23 决策：保留包内编号 `EDIT1-BR-*`。** 因此扩展治理脚本的两处正则：
`[A-Z]+-[A-Z]+-\d{3}` → `[A-Z][A-Z0-9]*-[A-Z]+-\d{3}`（`sdd/scripts/validate.py` 的 `RULE` 与 acceptance
标签正则），对全部既有规则 ID 向后兼容（实测 0 error，warnings 与改前一致）。
这是本期唯一一处治理脚本改动，已获用户授权；`sdd/governance/**`、`sdd/config.json`、
`governance_revision` 均未改动。

**D-03 traceability 元数据不合法**
包内 `"status": "planned"` 不在 validator 允许集合 `{gap, partial, pending_verification, verified}`；
且 `tests` 必须是 `路径::节点`（否则 `Unknown test node`）。
处理：导入后状态改为 `pending_verification`（EDIT-BR-001 为 `verified` 并附真实节点）。

**D-04 `base_commit` 是占位符**
包内 `"base_commit": "RESOLVE_AT_IMPORT"` 不满足 40 位 hex，validator 会报 `Invalid base commit`。
处理：解析为实际 HEAD `21b26a22aef158d3659bade281bffd4c3ce9f0fe`（见 `change.json`）。

**D-05 当前工作区不是干净 HEAD**
分支 `feat/cos-upload` 上有 5 个文件未提交改动：
`config/works-source.json`(-77 行)、`frontend/src/views/Media.vue`、`frontend/src/components/AssetDialog.vue`、
`nail_media/api/routers/interactions.py`、`tests/test_interaction_sync.py`；另有已暂存的规格包文件。
处理：不覆盖、不提交这些改动；从 HEAD 切 `feat/media-editing-phase1`，工作区原样保留。
本变更的提交只用路径限定（`git add <自身文件>`）。

**D-06 基线本身就是红的（存量缺陷 10 条；用户 2026-12-23 决策「本期修掉」，已修复）**
- pytest：`tests/test_admin_cloud_delete.py::test_cloud_function_uses_temp_credentials_no_secret` FAIL。
  原因：外部小程序目录 `/Users/coderman/WorkBuddy/spaces/2026_11_17_14-38-16/cloudfunctions/deleteWork/index.js`
  已从 wx-server-sdk 的 `cloud.init` 改为 `cos-nodejs-sdk-v5` 直写自建 COS 桶（凭证由部署注入 `creds.js`），
  测试断言未同步。**修法**：断言对齐现状——必须 `cos-nodejs-sdk-v5` + `require('./creds.js')` + `deleteObject`，
  且源码不得出现字面量 `SecretId`/`SecretKey`（正则校验）与 `COS_SECRET`，白名单与口令门禁仍在 logic.js；
  `asset-management` 的 DELCLOUD-BR-001 规则文字同步为现状口径（安全要求未降低）。
- vitest：9 失败（`tests/CloudUpload.spec.ts` 7、`tests/Media.spec.ts` 2）。根因两条：
  1. **产品缺陷** `frontend/src/views/CloudUpload.vue`：`loadDeletedMarks()` 直接把响应赋给 `marks`，
     字段缺失时 `marks.pending.length` 渲染抛错（`TypeError: Cannot read properties of undefined`），
     整个组件渲染中断，页面上数量/凭证状态永远是初始值 → 改为逐字段兜底；
  2. **测试缺陷** `frontend/tests/Media.spec.ts` 同步取 `text()`（el-table 行是异步渲染）、
     未卸载实例（`useWorkspace` 是模块级单例，残留实例在下一用例改数据时重渲染触发 element-plus 内部报错）
     → 改 `flushPromises()` + `enableAutoUnmount(afterEach)`；
     `CloudUpload.spec.ts` 的 `calls.filter(url.includes('/delete'))` 把 `/cloud/deleted-marks` 也算进去
     → 改为 `url.endsWith('/cloud/delete')`（更精确，不是放宽）。
- 结果：`pytest -q` 778 passed / 0 failed；`npx vitest run` 6 files / 54 passed / 0 errors；`npm run build` 通过。

**D-07 数据库 PRAGMA 与架构文档不一致**
`docs/architecture.md` 要求"DB WAL、busy_timeout=5000、foreign_keys=ON，每次连接设置"。
实测生产库 `runtime/media-library/catalog.sqlite3`：`journal_mode=delete`、`sqlite_version=3.53.1`；
现有连接代码未设置 `busy_timeout` / `foreign_keys`。
处理：编辑相关的连接逐连接设置 `busy_timeout=5000`、`foreign_keys=ON`（E02）；
**不**主动把生产库切换为 WAL（会改写生产数据文件，超出本期授权）。

**D-08 `works_manifest` 的身份判定不满足成品 URL**
`remove_works_by_sha` 用 `sha_from_image_url` 从 URL 抽 64 位 sha 作为匹配依据。
成品对象将位于 `nails/derivatives/<source_sha>/<output_sha>.webp`，URL 里出现的是 **output_sha**，
按现状会把成品 URL 当成一个独立身份（找不到对应的 source）。
处理：E07 引入 `imageSources`（与 `images` 同序）并按 `sourceSha` 兼容识别；旧作品无 `imageSources` 时退回 URL 抽取。

**D-09 新增目录 `tool/media/vision/` 与既有 `tool/vision/` 易混**
任务书写 `nail_media/tool/media/vision/super_resolution.py`，而项目已有 `nail_media/tool/vision/`（V3 关键点/几何/OCR）。
处理：按任务书新建 `nail_media/tool/media/vision/`，并在规格注明二者不可混用。
**需人工确认**：若更希望放在 `nail_media/tool/media/super_resolution.py`，请在 E04 前说明。

**D-10 `tests/test_package_layout.py` 硬编码 HTTP 操作数**
现状断言 `len(operations) == 50`。`contracts/api.md` 要求"以实际 OpenAPI 为准，不硬编码旧计数"。
处理：E01 用 `E01-baseline.json` 记录 50 个既有操作，基线测试只断言"既有操作不消失"；
E06 新增 `/api/editing` 路由后按实际 OpenAPI 更新该断言。

**D-11 陈旧注释**
`scripts/publish_works.py` 顶部注释写"331 条作品"，实际 `config/works-source.json` 为 328 条。
处理：E07 校正注释；以文件为准，不以注释为准。

**D-12 约定出处略有出入**
包内称"`CHG-20261222-004` 规定 work id=cloud_<sha前12位>"；该变更实为互动同步，
真正的约定在 `frontend/src/composables/useWorkspace.ts:39` 与 `tests/test_works_manifest.py`。
处理：约定成立并已在 `E01-baseline.json` 记录；E07 不得用成品 sha 重算作品 ID。

**D-13 第二期暂不注册**
`CHG-20261223-002-smart-editing` 与其 `EDIT2-BR-*` 规则不在本期注册：
其 traceability 指向尚不存在的测试文件，注册会让 validator 报 `Unknown test node`，
且违反"第一期未通过不得开始第二期"。第一期验收批准后再注册。

## C. 本期前必须知道的环境事实

- 机器：Apple M5 Pro / 48 GB / arm64；Python 3.12.13；Node v25.0.0 / npm 11.6.2。
- `.venv` 已装：`numpy`、`torch`、`Pillow`；**未装** `cv2`(OpenCV)、`rembg`、`mediapipe`、`onnxruntime`。
  → E03 的 `denoise`（OpenCV 受控强度）需要 `editing` extra；E04 超分权重与 `models.lock.json` 尚未核验，
  按 `docs/model-deployment.md` 属"待验证阻塞项"，E04 可能只能先出 BLOCKED 证据，不得用 mock 冒充真实推理。
- 生产库：`catalog.sqlite3` 25 张表，`crawler_assets` 426 / `manual_tags` 25 / `image_tags` 445 / `video_assets` 43；
  `image_tags` 中 `text` 非空的 217 条（实测；既有记录里写 201，已随 OCR 回填增长）。
- HTTP 契约：50 个操作（`E01-baseline.json` 逐条记录）。
