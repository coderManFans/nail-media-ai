# 验证证据 — CHG-20261229-001-docker-demo-deploy

状态：verifying（Docker 环境真实验收已执行并通过；等待人工评审 PR 后收敛归档）

| 步骤 | 规则 | 状态 | 证据 |
|---|---|---|---|
| D01 容器构建 | DEPLOY-BR-001 | PASS（amd64 未实测） | `evidence/D01.md` |
| D02 数据初始化 | DEPLOY-BR-002 | PASS | `evidence/D02.md` |
| D03 AI 接入 | DEPLOY-BR-003 | PASS | `evidence/D03.md` |
| D04 运行隔离 | DEPLOY-BR-004 | PASS | `evidence/D04.md` |
| D05 一键演示 | DEPLOY-BR-005 | PASS | `evidence/D05.md` |
| D06 验收 | DEPLOY-BR-006 | PASS | `evidence/D06.md` |

## 执行记录（2026-12-29）
- 单元/回归：`pytest -q tests/test_docker_demo.py` 14 passed；`pytest -q` 全量 1092 passed；`npm run build` 成功；`npm test` 97 passed（783 既有 ElSelect unhandled error，HEAD 同样存在）；`sdd/scripts/validate.py` errors=[]；`sdd/scripts/ui_validate.py` findings=0。
- Docker：`docker compose --profile demo up -d --build` 后 api/web/ollama 均 healthy；`python3 scripts/docker_demo_acceptance.py --restart` 12 项 PASS（真实 Ollama `qwen2.5vl:7b` 打标 7 张、语义检索 7 条、导入去重 1/1/1、重启数据保留、演示模式 403 隔离）。
- 分支：`feat/docker-demo-deploy`；人工验收/PR 合并与规格收敛待人工执行。
- 剩余风险见 `evidence/D06.md` 第 4 节（ollama-pull 在受限网络被拦截、Linux 无 OCR、amd64 未实测、前端既有 unhandled error）。

> 后续变更 `CHG-20261229-002-crossplatform-vision` 已调整：演示入口默认端口 8080→18080（可用 `NAIL_MEDIA_WEB_PORT` 覆盖）、compose 移除容器内 Ollama 改为复用宿主机 Ollama（`host.docker.internal:11434`）、Linux 容器 OCR/人脸由 RapidOCR / OpenCV YuNet Provider 提供（不再恒为不可用）。本变更集其余结论仍有效。
