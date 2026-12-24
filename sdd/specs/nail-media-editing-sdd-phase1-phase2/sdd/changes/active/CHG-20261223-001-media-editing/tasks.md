# 第1期逐文件任务（全部待办）

## E01 基线与治理

- [ ] 前置：基线确认；规则 EDIT1-BR-001

- 文件：`sdd/specs/index.json; AGENTS.md(只读)`。现存文件修改，未存在文件新增；先核对实际路径，不创建同名平行实现。

- 实现：注册领域及规则，记录 HEAD、现有路由、数据库、测试基线。先补测试，确保失败原因对应需求；接口/状态/边界按共享契约。

- 验收：`python -m pytest -q tests/test_editing_baseline.py`；前端任务额外执行 Vitest 和 build。证据写 evidence/E01.md，记录红灯、绿灯、commit、退出码。

- 完成条件：注册领域及规则，记录 HEAD、现有路由、数据库、测试基线均有可重复测试；无未解释回归，未实测能力标 BLOCKED。

## E02 迁移与仓储

- [ ] 前置：E01；规则 EDIT1-BR-002

- 文件：`repository/editing_tasks.py; repository/editing_runs.py; repository/asset_derivatives.py; repository/editing_publications.py`。现存文件修改，未存在文件新增；先核对实际路径，不创建同名平行实现。

- 实现：迁移备份、事务、幂等、版本、fence 与分页。先补测试，确保失败原因对应需求；接口/状态/边界按共享契约。

- 验收：`python -m pytest -q tests/test_editing_migration.py`；前端任务额外执行 Vitest 和 build。证据写 evidence/E02.md，记录红灯、绿灯、commit、退出码。

- 完成条件：迁移备份、事务、幂等、版本、fence 与分页均有可重复测试；无未解释回归，未实测能力标 BLOCKED。

## E03 工具与 schema

- [ ] 前置：E02；规则 EDIT1-BR-003

- 文件：`model/editing_schema.py; service/editing/tool_registry.py; tool/media/editing/{crop,resize,sharpen,denoise,export}.py; pyproject.toml`。现存文件修改，未存在文件新增；先核对实际路径，不创建同名平行实现。

- 实现：实现协议、边界、EXIF、输出哈希、可选依赖。先补测试，确保失败原因对应需求；接口/状态/边界按共享契约。

- 验收：`python -m pytest -q tests/test_editing_tools.py`；前端任务额外执行 Vitest 和 build。证据写 evidence/E03.md，记录红灯、绿灯、commit、退出码。

- 完成条件：实现协议、边界、EXIF、输出哈希、可选依赖均有可重复测试；无未解释回归，未实测能力标 BLOCKED。

## E04 超分 adapter

- [ ] 前置：E03；规则 EDIT1-BR-004

- 文件：`tool/media/vision/super_resolution.py; scripts/editing_model_setup.sh`。现存文件修改，未存在文件新增；先核对实际路径，不创建同名平行实现。

- 实现：本地模型能力探测、真实 smoke、资源限制；不可用明确阻断。先补测试，确保失败原因对应需求；接口/状态/边界按共享契约。

- 验收：`python -m pytest -q tests/test_editing_super_resolution.py`；前端任务额外执行 Vitest 和 build。证据写 evidence/E04.md，记录红灯、绿灯、commit、退出码。

- 完成条件：本地模型能力探测、真实 smoke、资源限制；不可用明确阻断均有可重复测试；无未解释回归，未实测能力标 BLOCKED。

## E05 任务运行时

- [ ] 前置：E04；规则 EDIT1-BR-005

- 文件：`service/editing/{editing_service,executor,quality_gate}.py; task/editing_worker.py; task/local_jobs.py`。现存文件修改，未存在文件新增；先核对实际路径，不创建同名平行实现。

- 实现：生产锁、持久 claim、取消、恢复、失败分类、文件原子提交。先补测试，确保失败原因对应需求；接口/状态/边界按共享契约。

- 验收：`python -m pytest -q tests/test_editing_runtime.py`；前端任务额外执行 Vitest 和 build。证据写 evidence/E05.md，记录红灯、绿灯、commit、退出码。

- 完成条件：生产锁、持久 claim、取消、恢复、失败分类、文件原子提交均有可重复测试；无未解释回归，未实测能力标 BLOCKED。

## E06 API 与审核

- [ ] 前置：E05；规则 EDIT1-BR-006

- 文件：`api/routers/editing.py; api/application.py; api/context.py; api/schemas.py; tests/test_package_layout.py`。现存文件修改，未存在文件新增；先核对实际路径，不创建同名平行实现。

- 实现：注册路由、写保护、审核状态、图片读取、契约基线。先补测试，确保失败原因对应需求；接口/状态/边界按共享契约。

- 验收：`python -m pytest -q tests/test_editing_api.py`；前端任务额外执行 Vitest 和 build。证据写 evidence/E06.md，记录红灯、绿灯、commit、退出码。

- 完成条件：注册路由、写保护、审核状态、图片读取、契约基线均有可重复测试；无未解释回归，未实测能力标 BLOCKED。

## E07 发布与删除兼容

- [ ] 前置：E06；规则 EDIT1-BR-007

- 文件：`service/editing/publication_service.py; service/cloud/works_manifest.py; api/routers/cloud.py; tool/cloud/cos_uploader.py; scripts/publish_works.py`。现存文件修改，未存在文件新增；先核对实际路径，不创建同名平行实现。

- 实现：稳定身份、journal、锁、dry-run、回滚、删除保护。先补测试，确保失败原因对应需求；接口/状态/边界按共享契约。

- 验收：`python -m pytest -q tests/test_editing_publication.py`；前端任务额外执行 Vitest 和 build。证据写 evidence/E07.md，记录红灯、绿灯、commit、退出码。

- 完成条件：稳定身份、journal、锁、dry-run、回滚、删除保护均有可重复测试；无未解释回归，未实测能力标 BLOCKED。

## E08 工作台

- [ ] 前置：E07；规则 EDIT1-BR-008

- 文件：`frontend/src/views/Editing.vue; frontend/src/components/editing/*; frontend/src/api/editing.ts; frontend/src/composables/useEditing.ts; App.vue; Assets.vue; AssetDialog.vue; CloudUpload.vue`。现存文件修改，未存在文件新增；先核对实际路径，不创建同名平行实现。

- 实现：编辑、对比、任务、审核、发布预演。先补测试，确保失败原因对应需求；接口/状态/边界按共享契约。

- 验收：`python -m pytest -q tests/test_editing_ui.py`；前端任务额外执行 Vitest 和 build。证据写 evidence/E08.md，记录红灯、绿灯、commit、退出码。

- 完成条件：编辑、对比、任务、审核、发布预演均有可重复测试；无未解释回归，未实测能力标 BLOCKED。

## E09 验收与交付

- [ ] 前置：E08；规则 EDIT1-BR-009

- 文件：`docs/; evidence/; config/production.json`。现存文件修改，未存在文件新增；先核对实际路径，不创建同名平行实现。

- 实现：默认关闭开关，回归、模型实测、用户真机验收、PR。先补测试，确保失败原因对应需求；接口/状态/边界按共享契约。

- 验收：`python -m pytest -q tests/test_editing_regression.py`；前端任务额外执行 Vitest 和 build。证据写 evidence/E09.md，记录红灯、绿灯、commit、退出码。

- 完成条件：默认关闭开关，回归、模型实测、用户真机验收、PR均有可重复测试；无未解释回归，未实测能力标 BLOCKED。
