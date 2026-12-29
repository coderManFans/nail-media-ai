# 门禁与工具
R02先固定兼容版本并提交配置、依赖锁文件；工具版本由本地解析验证，不预填虚假锁。后端新增 dev extra 或现有依赖管理方式；前端生成并提交 package-lock.json，CI 改 npm ci。pre-commit 与 CI 使用相同规则；本地 hook 不是唯一门禁。

| 门禁 | 命令建议 | 通过条件 |
|---|---|---|
| Python格式 | python -m ruff format --check nail_media tests sdd | 目标范围无格式差异 |
| Python lint | python -m ruff check nail_media tests sdd | 无新增违规，R03归零 |
| 类型 | python -m mypy nail_media | 分模块基线收敛 |
| 测试覆盖 | python -m pytest --cov=nail_media --cov-report=xml --cov-report=term-missing | 既有断言保留、阈值见CQ-011 |
| 前端lint | npm run lint | ESLint flat config + Vue/TS |
| 前端格式 | npm run format:check | Prettier check |
| 前端测试 | npm run test:unit | Vitest run |
| 浏览器 | npm run test:e2e | Playwright 隔离fixture |
| 构建 | npm run build | vue-tsc + Vite |
| SDD | python sdd/scripts/validate.py；python sdd/scripts/ui_validate.py --strict | 现有契约及追溯通过 |

新增脚本在R02/R03实现后才可运行。CI保存 JUnit、coverage、lint JSON、Playwright trace（失败时）、版本与SHA。核心调度覆盖单独计算，不用全仓平均代替。差异覆盖按 merge-base 计算。分支保护需要仓库权限；无法设置则记录 BLOCKED，不宣称强制生效。
