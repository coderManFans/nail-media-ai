# deployment
状态：DRAFT / 演示部署规则已注册（实现中，待人工验收）
目标范围：Docker 演示部署（容器构建、数据初始化、AI 接入、运行隔离、一键演示、验收），用于验收统一在 Docker 环境执行。
当前实现线索见索引；存在代码不等于验收通过。规则下的测试节点是执行证据，未列证据的条款视为未验收。

变更集：`sdd/changes/active/CHG-20261229-001-docker-demo-deploy`（D01–D06）、`sdd/changes/active/CHG-20261229-002-crossplatform-vision`（D07：跨平台视觉 Provider 与复用宿主机 Ollama）、`sdd/changes/active/CHG-20261230-002-docker-all-code`（D08：全功能验收环境，含素材加工与云端对账全部代码）。

## 稳定规则
- DEPLOY-BR-001 容器构建：后端镜像采用多架构基础镜像（amd64/arm64）并内置 `HEALTHCHECK`（`GET /api/health`），依赖版本由 `requirements.lock`（及跨平台视觉 `requirements.vision.lock`）精确固定；前端采用多架构 node/nginx 基础镜像构建静态产物，由 Nginx 提供页面并反向代理 `/api/` 到后端；写入口 Origin 白名单默认包含 Docker 演示入口（`http://localhost:18080`、`http://127.0.0.1:18080`）并支持 `NAIL_MEDIA_ALLOWED_ORIGINS` 扩展。
  - 证据：`tests/test_docker_demo.py::test_d01_backend_image_pins_dependencies_and_supports_arm64`、
    `tests/test_docker_demo.py::test_d01_frontend_nginx_proxy_and_healthcheck`、
    `tests/test_docker_demo.py::test_d01_origin_whitelist_covers_docker_demo_and_is_configurable`
- DEPLOY-BR-002 数据初始化：`demo` profile 使用独立命名数据卷（不挂载宿主 `runtime`）；首次启动自动初始化数据库与样例图片并完成聚类，写 `demo-seed.json` 报告；重复启动幂等且保留数据；导入图片做 sha256 精确去重与感知哈希近似去重，不落库、不复制重复文件。
  - 证据：`tests/test_docker_demo.py::test_d02_first_start_seeds_isolated_demo_volume`、
    `tests/test_docker_demo.py::test_d02_repeated_start_is_idempotent_and_keeps_data`、
    `tests/test_docker_demo.py::test_d02_import_dedupes_exact_and_near_duplicates`
- DEPLOY-BR-003 AI 接入：Ollama 地址统一由 `NAIL_MEDIA_OLLAMA_URL` 配置（默认 `http://127.0.0.1:11434`），各模型客户端不得硬编码地址；提供 `GET /api/ai/status` 能力检测（在线/离线演示、模型就绪、语义检索/OCR/人脸/加工开关、`providers` 识别引擎、演示数据统计）；Ollama 就绪时真实推理打标，离线时前端明确标识「AI 离线演示」且演示数据仍可浏览；语义检索模型不可用时返回结构化中文 503 与可执行建议。
  - 证据：`tests/test_docker_demo.py::test_d03_ollama_url_is_unified_and_configurable`、
    `tests/test_docker_demo.py::test_d03_ai_status_online_and_offline_modes`、
    `tests/test_docker_demo.py::test_d03_semantic_search_unavailable_returns_actionable_503`
- DEPLOY-BR-004 运行隔离：演示模式（`NAIL_MEDIA_DEMO_MODE=1`）不开启 COS 上传/删除/永久删除与云端互动同步（返回 403 中文原因，只读接口仍可用）；真实采集任务与生产流水线、采集任务配置、调度与平台登录在演示模式下可用（不注入云端/Cookie 凭证）；交互定时同步关闭；`docker` 构建上下文排除运行时数据、虚拟环境、Cookie、账号与密钥，compose 不注入云端凭证。
  - 证据：`tests/test_docker_demo.py::test_d04_demo_mode_blocks_cloud_writes_but_allows_collection`、
    `tests/test_docker_demo.py::test_d04_dockerignore_and_compose_keep_secrets_and_runtime_out`
- DEPLOY-BR-005 一键演示：`docker compose --profile demo up -d --build` 启动 api/web 栈并在 <http://localhost:18080>（可用 `NAIL_MEDIA_WEB_PORT` 覆盖）提供演示入口；AI 推理复用宿主机 Ollama（`host.docker.internal:11434`，配置 `host-gateway`），不再在容器内重复拉取模型；演示数据卷 `demo-media` 为命名卷；服务具备健康检查与依赖顺序；文档（README 与 `docs/DOCKER_DEMO.md`）给出启动、停止、重置、导入与验收命令。
  - 证据：`tests/test_docker_demo.py::test_d05_compose_demo_profile_is_one_command_stack`
- DEPLOY-BR-006 验收：全新环境首次启动自动生成演示数据；关闭重启数据不丢；图片导入与去重可用；AI 标签（真实 Ollama 或离线标识）、人工审核（写保护 + Origin 白名单）、检索（语义/图片文字/标签条件）通过；前端展示 AI 在线/离线标识与能力状态（中文结构化展示）。
  - 证据：`tests/test_docker_demo.py::test_d06_full_demo_acceptance_flow`、
    `tests/test_docker_demo.py::test_d06_frontend_surfaces_ai_mode_and_capabilities`
- DEPLOY-BR-007 跨平台视觉与宿主机 Ollama（D07）：
  - 演示栈默认复用宿主机 Ollama（`NAIL_MEDIA_OLLAMA_URL` 默认 `http://host.docker.internal:11434`），容器内不再启动 Ollama；
    宿主机离线时按 DEPLOY-BR-003 明确标识「AI 离线演示」。
  - 后端镜像内置跨平台视觉依赖：RapidOCR（`rapidocr-onnxruntime` 由 `requirements.vision.lock` 以 `--no-deps` 固定，
    其依赖在 `requirements.lock` 固定，避免拉取带 GUI 依赖的 `opencv-python` 覆盖 headless 版本）与
    OpenCV YuNet 权重（`models/vision/face_detection_yunet_2023mar.onnx`，sha256 登记在 `models.vision.lock.json`）。
  - Linux 容器中 OCR 使用 `rapidocr`、人脸检测使用 `opencv_yunet`；`/api/ai/status` 返回 `providers`，前端展示识别引擎中文名；
    不可用时按 TAG-BR-010 fail-closed（OCR 不冒充无文字，人脸进入人工复核）。
  - 真实验收：同一批真实素材对比 macOS Vision 与容器 RapidOCR/YuNet（`scripts/vision_cross_platform_compare.py`），
    记录文本相似度、人脸召回与无脸误报；不得用 mock 冒充。
  - 证据：`tests/test_vision_providers.py::test_docker_image_and_compose_wire_linux_vision_providers`、
    `tests/test_vision_providers.py::test_ai_status_exposes_vision_providers`、
    `tests/test_docker_demo.py::test_d05_compose_demo_profile_is_one_command_stack`。
- DEPLOY-BR-008 Docker 全功能验收环境（D08）：后端镜像打包 `nail-media-skills`（只读静态资源，无密钥）且 `.dockerignore` 不排除；
  compose 的 `NAIL_MEDIA_EDITING_ENABLED` 可外部覆盖（默认 `0`），`NAIL_MEDIA_EDITING_OLLAMA_URL` 默认指向宿主机
  `http://host.docker.internal:11434`，`NAIL_MEDIA_EDITING_MODEL_ALLOWED_HOSTS` 默认显式放行 `host.docker.internal`；
  模型地址默认仅 loopback，只有显式白名单主机可额外放行，仍拒绝凭据/路径/查询串/片段/非法协议与非白名单主机；
  开启素材加工时入口对已有 `catalog.sqlite3` 执行编辑域 001/002 幂等迁移并启动 `editing_worker` 看护循环
  （单机单 worker，`NAIL_MEDIA_EDITING_WORKER=0` 可关闭）；前端镜像包含最新「素材加工」「云端对账」页面。
  - 证据：`tests/test_docker_demo.py::test_d08_demo_container_is_also_editing_acceptance_env`、
    `tests/test_editing_capabilities.py::test_allowed_hosts_env_permits_explicit_host_only`。
