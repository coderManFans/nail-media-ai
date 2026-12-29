# 方案 — CHG-20261229-001-docker-demo-deploy

## 影响分析
- 新增：`requirements.lock`、`docker/entrypoint.sh`、`frontend/nginx.conf`、`frontend/.dockerignore`、`demo/seed/{images,import-sample,manifest.json}`、
  `nail_media/service/demo/seed.py`、`nail_media/api/routers/ai_status.py`、`nail_media/tool/llm/ollama_config.py`、
  `frontend/src/composables/useAiStatus.ts`、`docs/DOCKER_DEMO.md`、`tests/test_docker_demo.py`、deployment 领域规格与索引。
- 修改：`Dockerfile`、`compose.yaml`、`.dockerignore`、`frontend/Dockerfile`、`README.md`、
  `nail_media/api/application.py`（注册 ai_status 路由）、`nail_media/api/context.py`（Origin 白名单 env、demo 模式守卫、语义检索 503）、
  `nail_media/api/routers/{jobs,collection,cloud,interactions}.py`（演示模式阻断真实采集与云端写入）、
  `nail_media/tool/llm/{ollama_client,recognition_client}.py`、`nail_media/service/part_review.py`（统一 Ollama 地址）、
  `frontend/src/App.vue`、`frontend/src/views/Dashboard.vue`、`frontend/src/composables/useWorkspace.ts`（AI 在线/离线标识、能力状态、结构化错误提示）。
- 数据库：复用既有表（`crawler_assets`、`crawler_observations`、`collection_asset_events`、`image_clusters` 等），无迁移、无破坏性变更。
- 回滚：删除新增文件并还原上述修改；演示数据仅在 Docker 卷 `demo-media`，`down -v` 即清理。

## 技术方案
### D01 容器构建
- 后端 `Dockerfile`：`python:3.12-slim-bookworm`（amd64/arm64），安装 `ffmpeg libgomp1 curl`；`pip install -r requirements.lock`（精确版本）；
  构建期预下载 CLIP 权重（失败不阻塞）；`HEALTHCHECK` 打 `/api/health`；入口脚本 `docker/entrypoint.sh`。
- 前端 `frontend/Dockerfile`：`node:22-alpine` `npm ci && npm run build` → `nginx:1.27-alpine`；`nginx.conf` 18080 端口、`/api/` 反代 `api:8000`（透传 Host/Origin）、SPA `try_files`、`/healthz`。
- Origin：`ApiContext.check_write` 改用 `allowed_origins()` = 默认（含 18080）+ `NAIL_MEDIA_ALLOWED_ORIGINS`。
### D02 数据初始化
- `nail_media/service/demo/seed.py`：`import_images`（`inspect_image` 校验 → sha256 精确去重 → `similar(phash)` 近似去重 → 复制到 `root/images` → 写 `crawler_assets`/`crawler_observations`/`collection_asset_events`）；`seed_if_needed` 幂等；复用 `cluster_pipeline.run` 聚类；报告写 `demo-seed.json`。
- 入口脚本：卷内无 `demo-seed.json` 且无 `catalog.sqlite3` 时执行 `--seed-dir`；compose 命名卷 `demo-media:/app/runtime/media-library`。
### D03 AI 接入
- `ollama_config.py`：`base_url()/chat_url()/tags_url()/tag_model()`；替换三处硬编码地址。
- `GET /api/ai/status`：`probe_ollama`（1 秒超时探测 `/api/tags`）+ 模型匹配 + 模块可用性（open_clip/torch、OCR、人脸、editing flag）+ 演示统计；`mode=online|offline_demo` 与中文 `notice`。
- 语义检索编码器初始化失败 → `HTTPException(503, 中文建议)`。
- 前端：`useAiStatus` + App 顶部标签（AI 在线 / AI 离线演示）与离线提示；Dashboard 用 `el-descriptions` 展示 AI 能力状态与演示数据数量（遵循 UI-001/UI-003/UI-010）。
### D04 运行隔离
- `demo_mode()` + `ctx.block_in_demo(action)`：jobs（collection/pipeline/resume）、collection（配置/调度/登录/resume/reset）、cloud（非 dry-run 上传/删除/资产删除/永久删除）、interactions 同步。
- `.dockerignore` 排除 `runtime`、`.env*`、`*cookie*`、`*tiktok-session*`、密钥证书、归档、日志；compose 不注入凭证并设 `NAIL_MEDIA_DEMO_MODE=1`、`NAIL_MEDIA_DISABLE_SCHEDULER=1`、`NAIL_MEDIA_EDITING_ENABLED=0`。
### D05 一键演示
- `compose.yaml`：`profiles: ["demo"]` 的 `api`（内部 8000，卷 `demo-media`）、`web`（18080，依赖 api healthy）、`ollama`（`ollama/ollama:0.40.26`，卷 `ollama-data`）、`ollama-pull`（一次性拉取 `qwen2.5vl:7b`，失败仅提示）。
### D06 验收
- `tests/test_docker_demo.py`（离线单测 + 流程集成）；真实容器验收按 `docs/DOCKER_DEMO.md` 执行并写 `evidence/D01.md`–`D06.md`。

## UI 验收清单（ui-standards）
- UI-001/003/010：AI 能力状态用 `el-descriptions` 展示中文标签与值（已连接/未连接、已就绪/未就绪、可用/不可用），不展示原始 JSON；`ollama.url`、模型列表等技术字段不进入业务展示。
- 状态展示：App 顶部 `el-tag`（AI 在线/ AI 离线演示）+ `el-alert` 展示后端 `notice` 中文提示；错误信息优先展示后端 `detail` 中文原因（如 403 演示模式、503 语义检索不可用）。
- 空/加载/错误态：`status` 为空时显示「正在检测 AI 能力…」，失败显示中文错误并保留其它页面可用。
- 例外：无原始 JSON/日志展示。

## 风险
- Docker 镜像体积（torch + CLIP 权重约 2GB），首次构建需联网；离线构建会跳过权重预下载。
- `ollama-pull` 首次拉取 `qwen2.5vl:7b` 约 6GB，耗时取决于网络；可用宿主机 Ollama 覆盖 `NAIL_MEDIA_OLLAMA_URL`。
- Linux 容器无 macOS Vision，图片文字识别与人脸检测能力为不可用（能力状态与前端明确展示，不伪造）。

> 后续变更 `CHG-20261229-002-crossplatform-vision` 已调整：演示入口默认端口 8080→18080（可用 `NAIL_MEDIA_WEB_PORT` 覆盖）、compose 移除容器内 Ollama 改为复用宿主机 Ollama（`host.docker.internal:11434`）、Linux 容器 OCR/人脸由 RapidOCR / OpenCV YuNet Provider 提供（不再恒为不可用）。本变更集其余结论仍有效。
