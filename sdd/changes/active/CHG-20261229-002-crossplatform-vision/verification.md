# 验证证据 — CHG-20261229-002-crossplatform-vision

状态：verifying（实现与 Docker 真实验收已通过；等待人工评审）

| 步骤 | 规则 | 状态 | 证据 |
|---|---|---|---|
| OCR Provider（Vision/RapidOCR/unavailable、统一格式） | TAG-BR-003 / TAG-BR-010 | PASS | `evidence/D07.md`、`tests/test_vision_providers.py` |
| 人脸 Provider（Vision/OpenCV YuNet/unavailable、fail-closed） | TAG-BR-006 / TAG-BR-010 | PASS | `evidence/D07.md`、`tests/test_vision_providers.py` |
| 复用宿主机 Ollama 与镜像依赖 | DEPLOY-BR-003 / DEPLOY-BR-005 / DEPLOY-BR-007 | PASS（amd64 未实测） | `evidence/D07.md` |

## 执行记录（2026-12-29）
- 单元/回归：见 `evidence/D07.md`（含全量 `pytest -q`、`npm run build`、`npm test`、`sdd/scripts/validate.py`、`sdd/scripts/ui_validate.py`）。
- Docker：`docker compose --profile demo down -v && up -d --build` 后 `api/web` healthy；`scripts/docker_demo_acceptance.py --restart` 13 项全 PASS（含 D07 Provider 检查）。
- 真实对照：`scripts/vision_cross_platform_compare.py` 结果见 `evidence/D07.md`。
- 剩余风险：YuNet 阈值基于本机素材标定；未实测 amd64 运行时。
