# 基线与事实
- 仓库 coderManFans/nail-media-ai，main 合并提交 00543a53cb22399a4130867a86f5396028c99135；PR6 已合并，合并前 CI #373 为 286 passed、1 warning，前端构建通过；合并后 CI 本包未重新核实。
- 已读取该提交 AGENTS.md、sdd/config.json、architecture-rules.md、testing-policy.md、pyproject.toml、frontend/package.json、ci.yml、local-acceptance.md。未全仓逐行审计或执行测试。
- Python >=3.12、FastAPI、SQLite、Vue3/TS、Element Plus、Ollama；Node22 CI。现有 CI 有 pytest、SDD validator、UI validator、vue-tsc 和 Vite build。前端 CI 使用 npm install；是否存在可用 lockfile 需本地核实。
- 所读取配置未见 Ruff、mypy、pytest-cov、ESLint、Prettier、Vitest、Playwright 的配置/门禁；不能据此断言仓库其他位置绝无配置。
- 现有治理版本1.0.0、baseline-001、九步流程 specify/clarify/plan/checklist/tasks/analyze/implement/verify/converge。测试政策目标整体80%、核心调度90%，不是实测值。
- 浏览器、真实模型准确率未验收；PR6 合并不等于发布验收。现有验收手册仍引用旧分支，本地执行改用 main。
- 既有数据和接口行为为保护对象；历史来源缺失显示未知，不补造。
