# Tasks — CHG-20261229-001-docker-demo-deploy

- [x] T01 注册 deployment 领域与 DEPLOY-BR-001..006 规则、变更集（D01–D06）
- [x] T02 D01 容器构建：requirements.lock 固定依赖、多架构 Dockerfile、healthcheck、前端 Nginx 代理、Origin 白名单环境变量
- [x] T03 D02 数据初始化：demo seed 模块（样例导入、精确/近似去重、聚类、幂等报告）+ 入口脚本 + 命名卷
- [x] T04 D03 AI 接入：统一 Ollama 地址、`/api/ai/status` 能力检测、离线标识、语义检索 503；前端 AI 状态展示
- [x] T05 D04 运行隔离：demo 模式阻断采集/云端写入、.dockerignore 与 compose 不打包凭证
- [x] T06 D05 一键演示：compose demo profile（api/web/ollama/ollama-pull）、文档与 README
- [x] T07 D06 验收：新增 `tests/test_docker_demo.py` 红灯→绿灯；全量回归 + 前端构建 + UI 校验 + SDD 校验
- [x] T08 真实 Docker 验收：全新启动、重启数据保留、图片导入去重、AI 标签（真实 Ollama）、审核、检索，写 evidence/D01–D06.md
