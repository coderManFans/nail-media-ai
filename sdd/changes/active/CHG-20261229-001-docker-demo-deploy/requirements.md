# 需求 — CHG-20261229-001-docker-demo-deploy

## 背景
第 1 期（CHG-20261223-001-media-editing）E09 遗留「真机验收 / 真实模型 / 真实发布」未执行，且要求验收统一在 Docker 环境进行。
现有 `Dockerfile`/`compose.yaml` 为开发态草稿：依赖未固定、无 healthcheck、前端跑 Vite 开发服务器、挂载宿主 `runtime`、Ollama 地址硬编码 `127.0.0.1:11434`、无演示数据与离线标识、没有演示模式隔离。

## 目标（D01–D06）
- **D01 容器构建**：固定依赖（`requirements.lock`）；ARM64 兼容（多架构基础镜像）；后端镜像 `HEALTHCHECK`；Nginx 提供前端并代理 `/api`；Origin 写白名单覆盖 `http://localhost:18080` / `http://127.0.0.1:18080` 且可用环境变量扩展。
- **D02 数据初始化**：独立 Demo 数据卷（`demo-media`），首次启动自动初始化 SQLite 与样例图片（`demo/seed/images` 6 张）并聚类；不触碰宿主素材库；重复启动幂等、重启不丢数据；本地图片导入含精确/近似去重。
- **D03 AI 接入**：Ollama 地址统一为 `NAIL_MEDIA_OLLAMA_URL`；`GET /api/ai/status` 能力检测；Ollama 就绪时真实打标，离线可浏览演示数据且前端明确标识「AI 离线演示」；语义检索不可用时返回可执行建议的结构化 503。
- **D04 运行隔离**：演示模式不开启 COS 上传/删除/永久删除与云端互动同步（真实采集/调度/平台登录/任务配置可用）；不打包 Cookie、账号及密钥；写保护与 Origin 白名单保持开启。
- **D05 一键演示**：`docker compose --profile demo up -d --build`，本地访问 <http://localhost:18080>；含 api/web/ollama/ollama-pull 与健康检查依赖顺序。
- **D06 验收**：全新环境首次启动、关闭重启数据不丢、图片导入与去重、AI 标签、人工审核、检索均通过，验收统一在 Docker 环境执行并留证据。

## 非目标
- 不改变采集、打标、审核、检索业务规则与既定接口契约。
- 不启用第 2 期智能编辑（`EDIT2-*`）；素材加工开关保持默认关闭。
- 不做生产级 TLS/鉴权/多租户；演示环境仅本机使用。
- 不提交或分发真实 COS 凭证、平台账号、Cookie 或用户素材库。

## 约束
- 治理与开发流程：`sdd/governance/constitution.md`、`testing-policy.md`、`ui-standards.md`。
- 原图、人工标签、互动 ID 不被改写；演示数据独立存放于命名卷。
- 真实模型调用不伪造，离线时明确标识（不允许 mock 冒充真实推理）。

> 后续变更 `CHG-20261229-002-crossplatform-vision` 已调整：演示入口默认端口 8080→18080（可用 `NAIL_MEDIA_WEB_PORT` 覆盖）、compose 移除容器内 Ollama 改为复用宿主机 Ollama（`host.docker.internal:11434`）、Linux 容器 OCR/人脸由 RapidOCR / OpenCV YuNet Provider 提供（不再恒为不可用）。本变更集其余结论仍有效。
