# 方案 — CHG-20261230-002-docker-all-code

## 影响分析
- 修改：`Dockerfile`（COPY `nail-media-skills`）、`.dockerignore`（移除排除）、`compose.yaml`（编辑开关可覆盖、模型地址默认宿主机、白名单环境变量）、`docker/entrypoint.sh`（编辑域 001/002 迁移 + worker 看护）、`docs/DOCKER_DEMO.md`、`nail_media/tool/llm/editing_provider.py`（显式主机白名单）、`tests/test_docker_demo.py`、`tests/test_editing_capabilities.py`。
- 不新增接口/数据库迁移；编辑域 001/002 迁移复用既有幂等实现。
- 回滚：恢复上述文件到 6a70332 并重建镜像；数据卷 `demo-media` 不受影响。

## 技术方案
- `editing_provider.py`：新增 `ALLOWED_HOSTS_ENV=NAIL_MEDIA_EDITING_MODEL_ALLOWED_HOSTS`、`parse_allowed_hosts`、`allowed_hosts_from_env`、`_allowed_host`；`validate_loopback_url(url, allowed_hosts)` 默认仅 loopback，仅显式白名单放行额外主机；其余 URL 安全检查（凭据/编码/路径/查询串/协议/端口）保持不变。
- `compose.yaml`：`NAIL_MEDIA_EDITING_ENABLED: ${NAIL_MEDIA_EDITING_ENABLED:-0}`、`NAIL_MEDIA_EDITING_OLLAMA_URL: ${NAIL_MEDIA_EDITING_OLLAMA_URL:-http://host.docker.internal:11434}`、`NAIL_MEDIA_EDITING_MODEL_ALLOWED_HOSTS: ${NAIL_MEDIA_EDITING_MODEL_ALLOWED_HOSTS:-host.docker.internal}`。
- `docker/entrypoint.sh`：开启开关且 `catalog.sqlite3` 存在时运行 `python -m nail_media.repository.editing_migration --db --root`（001）与 `--phase2`（002）；`NAIL_MEDIA_EDITING_WORKER` 默认 1 时后台看护 `python -m nail_media.task.editing_worker --root --once`。
- `Dockerfile`：构建镜像包含 `nail-media-skills`；前端镜像通过现有 `COPY frontend` 构建最新 SPA（含「云端对账」「素材加工」）。
- 部署：合并全部代码到 `main` 后执行 `NAIL_MEDIA_EDITING_ENABLED=1 docker compose --profile demo up -d --build`，验证健康检查、`/api/editing/capabilities`、`/api/cloud/inventory`、前端页面与 worker。

## UI 验收清单（ui-standards）
- 不新增/修改前端业务界面；复用既有「素材加工」与「云端对账」页面（均已在各自变更集执行 UI 验收）。
- 部署后浏览器检查侧边菜单包含「云端对账」与「素材加工」（开启开关时），页面无原始 JSON/业务日志展示。
