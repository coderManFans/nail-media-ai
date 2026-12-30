# 第2期逐文件任务（A01–A08 已实现并完成本地验证；A08 人工批准待执行）

## A01 本地模型能力

- [x] 前置：基线确认；规则 EDIT2-BR-001

- 文件：`tool/llm/editing_provider.py; tool/media/vision/{hand_detection,segmentation}.py; pyproject.toml`。现存文件修改，未存在文件新增；先核对实际路径，不创建同名平行实现。

- 实现：Ollama loopback allowlist、模型 digest、MediaPipe/rembg 探测。先补测试，确保失败原因对应需求；接口/状态/边界按共享契约。

- 验收：`python -m pytest -q tests/test_editing_capabilities.py`；前端任务额外执行 Vitest 和 build。证据写 evidence/A01.md，记录红灯、绿灯、commit、退出码。

- 完成条件：Ollama loopback allowlist、模型 digest、MediaPipe/rembg 探测均有可重复测试；无未解释回归，未实测能力标 BLOCKED。

## A02 计划持久化

- [x] 前置：A01；规则 EDIT2-BR-002

- 文件：`repository/editing_plans.py; model/editing_plan.py; migration/002.sql`。现存文件修改，未存在文件新增；先核对实际路径，不创建同名平行实现。

- 实现：计划状态、快照、确认幂等。先补测试，确保失败原因对应需求；接口/状态/边界按共享契约。

- 验收：`python -m pytest -q tests/test_editing_plan_repo.py`；前端任务额外执行 Vitest 和 build。证据写 evidence/A02.md，记录红灯、绿灯、commit、退出码。

- 完成条件：计划状态、快照、确认幂等均有可重复测试；无未解释回归，未实测能力标 BLOCKED。

## A03 Skill 加载

- [x] 前置：A02；规则 EDIT2-BR-003

- 文件：`service/editing/agent/skill_loader.py; nail-media-skills/nail-editing-*`。现存文件修改，未存在文件新增；先核对实际路径，不创建同名平行实现。

- 实现：校验 manifest、版本、digest、只读加载，运行快照。先补测试，确保失败原因对应需求；接口/状态/边界按共享契约。

- 验收：`python -m pytest -q tests/test_editing_skills.py`；前端任务额外执行 Vitest 和 build。证据写 evidence/A03.md，记录红灯、绿灯、commit、退出码。

- 完成条件：校验 manifest、版本、digest、只读加载，运行快照均有可重复测试；无未解释回归，未实测能力标 BLOCKED。

## A04 Agent planner

- [x] 前置：A03；规则 EDIT2-BR-004

- 文件：`service/editing/agent/{planner,context_builder,plan_validator}.py`。现存文件修改，未存在文件新增；先核对实际路径，不创建同名平行实现。

- 实现：结构化输出、上下文预算、最多一次修复、拒绝未知工具。先补测试，确保失败原因对应需求；接口/状态/边界按共享契约。

- 验收：`python -m pytest -q tests/test_editing_planner.py`；前端任务额外执行 Vitest 和 build。证据写 evidence/A04.md，记录红灯、绿灯、commit、退出码。

- 完成条件：结构化输出、上下文预算、最多一次修复、拒绝未知工具均有可重复测试；无未解释回归，未实测能力标 BLOCKED。

## A05 智能构图与背景

- [x] 前置：A04；规则 EDIT2-BR-005

- 文件：`tool/media/editing/{smart_crop,background}.py; service/editing/tool_registry.py`。现存文件修改，未存在文件新增；先核对实际路径，不创建同名平行实现。

- 实现：关键点/分割、保护前景、人工降级。先补测试，确保失败原因对应需求；接口/状态/边界按共享契约。

- 验收：`python -m pytest -q tests/test_editing_smart_tools.py`；前端任务额外执行 Vitest 和 build。证据写 evidence/A05.md，记录红灯、绿灯、commit、退出码。

- 完成条件：关键点/分割、保护前景、人工降级均有可重复测试；无未解释回归，未实测能力标 BLOCKED。

## A06 AI 质量评审

- [x] 前置：A05；规则 EDIT2-BR-006

- 文件：`service/editing/agent/reviewer.py; service/editing/quality_gate.py`。现存文件修改，未存在文件新增；先核对实际路径，不创建同名平行实现。

- 实现：原图成品对比、风险标记、不自动批准。先补测试，确保失败原因对应需求；接口/状态/边界按共享契约。

- 验收：`python -m pytest -q tests/test_editing_ai_review.py`；前端任务额外执行 Vitest 和 build。证据写 evidence/A06.md，记录红灯、绿灯、commit、退出码。

- 完成条件：原图成品对比、风险标记、不自动批准均有可重复测试；无未解释回归，未实测能力标 BLOCKED。

## A07 API 与 UI

- [x] 前置：A06；规则 EDIT2-BR-007

- 文件：`api/routers/editing.py; frontend/src/api/editing.ts; frontend/src/views/Editing.vue; frontend/src/components/editing/PlanEditor.vue`。现存文件修改，未存在文件新增；先核对实际路径，不创建同名平行实现。

- 实现：自然语言计划、确认、能力状态、手工回退。先补测试，确保失败原因对应需求；接口/状态/边界按共享契约。

- 验收：`python -m pytest -q tests/test_editing_plan_api.py`；前端任务额外执行 Vitest 和 build。证据写 evidence/A07.md，记录红灯、绿灯、commit、退出码。

- 完成条件：自然语言计划、确认、能力状态、手工回退均有可重复测试；无未解释回归，未实测能力标 BLOCKED。

## A08 真实验收

- [x] 前置：A07；规则 EDIT2-BR-008

- 文件：`evaluation/editing/; evidence/; frontend/tests/Editing.spec.ts`。现存文件修改，未存在文件新增；先核对实际路径，不创建同名平行实现。

- 实现：真实本地模型、样本保真、全量回归、批准。先补测试，确保失败原因对应需求；接口/状态/边界按共享契约。

- 验收：`python -m pytest -q tests/test_editing_ai_regression.py`；前端任务额外执行 Vitest 和 build。证据写 evidence/A08.md，记录红灯、绿灯、commit、退出码。

- 完成条件：真实本地模型、样本保真、全量回归、批准均有可重复测试；无未解释回归，未实测能力标 BLOCKED。
