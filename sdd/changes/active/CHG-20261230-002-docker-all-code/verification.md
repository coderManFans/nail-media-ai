# 验证 — CHG-20261230-002-docker-all-code

## 自动化验证
- `tests/test_docker_demo.py::test_d08_demo_container_is_also_editing_acceptance_env`
- `tests/test_editing_capabilities.py::test_allowed_hosts_env_permits_explicit_host_only`
- 全量 `pytest -q`、前端 `vitest`/`npm run build`、SDD/UI 校验结果见 `evidence/T02.md`。

## 容器验收
- 合并 main 后 `NAIL_MEDIA_EDITING_ENABLED=1 docker compose --profile demo up -d --build`，检查 api/web healthy、`/api/editing/capabilities`、`/api/editing/models`、`/api/cloud/inventory`、前端页面包含「云端对账」「素材加工」与 worker 日志；结果见 `evidence/T02.md`。

## 剩余风险
- 容器内真实模型规划依赖宿主机 Ollama（`host.docker.internal:11434`）；若宿主机 Ollama 离线，能力接口明确 `unavailable` 且不伪造。
- 未实测 amd64 运行期（本机 arm64）。
