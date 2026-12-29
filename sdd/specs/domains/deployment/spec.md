# deployment
状态：DRAFT / 演示部署规则已注册（实现中，待人工验收）
目标范围：Docker 演示部署（容器构建、数据初始化、AI 接入、运行隔离、一键演示、验收），用于验收统一在 Docker 环境执行。
当前实现线索见索引；存在代码不等于验收通过。规则下的测试节点是执行证据，未列证据的条款视为未验收。

变更集：`sdd/changes/active/CHG-20261229-001-docker-demo-deploy`（D01–D06）。

## 稳定规则
- DEPLOY-BR-001 容器构建：后端镜像采用多架构基础镜像（amd64/arm64）并内置 `HEALTHCHECK`（`GET /api/health`），依赖版本由 `requirements.lock` 精确固定；前端采用多架构 node/nginx 基础镜像构建静态产物，由 Nginx 提供页面并反向代理 `/api/` 到后端；写入口 Origin 白名单默认包含 Docker 演示入口（`http://localhost:18080`、`http://127.0.0.1:18080`）并支持 `NAIL_MEDIA_ALLOWED_ORIGINS` 扩展。
  - 证据：`tests/test_docker_demo.py::test_d01_backend_image_pins_dependencies_and_supports_arm64`、
    `tests/test_docker_demo.py::test_d01_frontend_nginx_proxy_and_healthcheck`、
    `tests/test_docker_demo.py::test_d01_origin_whitelist_covers_docker_demo_and_is_configurable`
- DEPLOY-BR-002 数据初始化：`demo` profile 使用独立命名数据卷（不挂载宿主 `runtime`）；首次启动自动初始化数据库与样例图片并完成聚类，写 `demo-seed.json` 报告；重复启动幂等且保留数据；导入图片做 sha256 精确去重与感知哈希近似去重，不落库、不复制重复文件。
  - 证据：`tests/test_docker_demo.py::test_d02_first_start_seeds_isolated_demo_volume`、
    `tests/test_docker_demo.py::test_d02_repeated_start_is_idempotent_and_keeps_data`、
    `tests/test_docker_demo.py::test_d02_import_dedupes_exact_and_near_duplicates`
- DEPLOY-BR-003 AI 接入：Ollama 地址统一由 `NAIL_MEDIA_OLLAMA_URL` 配置（默认 `http://127.0.0.1:11434`），各模型客户端不得硬编码地址；提供 `GET /api/ai/status` 能力检测（在线/离线演示、模型就绪、语义检索/OCR/人脸/加工开关、演示数据统计）；Ollama 就绪时真实推理打标，离线时前端明确标识「AI 离线演示」且演示数据仍可浏览；语义检索模型不可用时返回结构化中文 503 与可执行建议。
  - 证据：`tests/test_docker_demo.py::test_d03_ollama_url_is_unified_and_configurable`、
    `tests/test_docker_demo.py::test_d03_ai_status_online_and_offline_modes`、
    `tests/test_docker_demo.py::test_d03_semantic_search_unavailable_returns_actionable_503`
- DEPLOY-BR-004 运行隔离：演示模式（`NAIL_MEDIA_DEMO_MODE=1`）默认不开启真实采集、采集配置修改、调度、平台登录与生产流水线，不开启 COS 上传/删除/永久删除与云端互动同步（返回 403 中文原因，只读接口仍可用）；交互定时同步关闭；`docker` 构建上下文排除运行时数据、虚拟环境、Cookie、账号与密钥，compose 不注入云端凭证。
  - 证据：`tests/test_docker_demo.py::test_d04_demo_mode_blocks_collection_and_cloud_writes`、
    `tests/test_docker_demo.py::test_d04_dockerignore_and_compose_keep_secrets_and_runtime_out`
- DEPLOY-BR-005 一键演示：`docker compose --profile demo up -d --build` 启动 api/web/ollama 栈并在 <http://localhost:18080> 提供演示入口；演示数据卷与模型卷为命名卷；服务具备健康检查与依赖顺序；文档（README 与 `docs/DOCKER_DEMO.md`）给出启动、停止、重置、导入与验收命令。
  - 证据：`tests/test_docker_demo.py::test_d05_compose_demo_profile_is_one_command_stack`
- DEPLOY-BR-006 验收：全新环境首次启动自动生成演示数据；关闭重启数据不丢；图片导入与去重可用；AI 标签（真实 Ollama 或离线标识）、人工审核（写保护 + Origin 白名单）、检索（语义/图片文字/标签条件）通过；前端展示 AI 在线/离线标识与能力状态（中文结构化展示）。
  - 证据：`tests/test_docker_demo.py::test_d06_full_demo_acceptance_flow`、
    `tests/test_docker_demo.py::test_d06_frontend_surfaces_ai_mode_and_capabilities`
