# 需求 — CHG-20261230-002-docker-all-code

## 背景
当前分支已包含第 1 期素材加工、第 2 期智能编辑与云端对账全部代码，但 Docker 演示镜像此前未打包 `nail-media-skills`，入口不会补建编辑域表/启动加工 worker，容器内模型地址白名单也只允许 loopback，导致「全部代码」在 Docker 中无法完整启用。演示栈同时作为验收/测试环境，需要一键开关打开素材加工，并默认包含云端对账菜单。

## 目标（DEPLOY-BR-008）
- 后端 Docker 镜像打包 `nail-media-skills`（只读 prompts/schemas/references，无密钥），`.dockerignore` 不再排除该目录。
- compose 的 `NAIL_MEDIA_EDITING_ENABLED` 可外部覆盖（默认 `0` 保持关闭）；`NAIL_MEDIA_EDITING_OLLAMA_URL` 默认指向宿主机 `http://host.docker.internal:11434`；`NAIL_MEDIA_EDITING_MODEL_ALLOWED_HOSTS` 默认显式放行 `host.docker.internal`。
- 模型地址校验默认仍仅 loopback；仅当 `NAIL_MEDIA_EDITING_MODEL_ALLOWED_HOSTS` 显式配置时才放行白名单主机，仍拒绝凭据、路径、查询串、片段、非法协议与非白名单主机。
- 开启素材加工时，入口脚本对已有 `catalog.sqlite3` 执行编辑域 001/002 幂等迁移，并启动 `nail_media.task.editing_worker --once` 看护循环（单机单 worker，`NAIL_MEDIA_EDITING_WORKER=0` 可关闭）。
- 前端镜像包含「素材加工」「云端对账」全部页面；文档说明一键开启与模型白名单配置。
- 部署时使用合并后的全部代码重新构建并验证 `api/web` healthy、编辑与云端对账接口/页面可用。

## 非目标
- 默认不开启素材加工（保持 `NAIL_MEDIA_EDITING_ENABLED=0` 的既有安全默认，验收/部署时显式传 1）。
- 不改动云端清理/加工业务规则本身；不注入任何 COS/平台账号/Cookie 凭证。
- 不在容器内启动 Ollama（继续复用宿主机 Ollama）。

## 约束
- 遵循 `sdd/governance/{constitution,testing-policy,ui-standards}.md`；先测试后实现。
- 真实模型/云端调用未执行时标 BLOCKED，不伪装通过。
