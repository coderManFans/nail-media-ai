# 第1期逐文件任务（E01–E09，按顺序执行）

规则编号：随包 `EDIT1-BR-00n` → 本项目 `EDIT1-BR-00n`（validator 不接受首段含数字，见 spec 说明）。
文件路径均已写为项目根相对路径；每项先写失败测试再实现，证据写 `evidence/<步骤>.md`。

## E01 基线与治理（EDIT1-BR-001）

- [x] 前置：基线确认 通过；规则 EDIT1-BR-001
- 文件：`sdd/specs/index.json`、`sdd/specs/domains/media-editing/spec.md`、`sdd/changes/active/CHG-20261223-001-media-editing/`、`tests/test_editing_baseline.py`
- 实现：领域注册、HEAD/路由/数据库/测试基线记录。先补测试，确保失败原因对应需求；接口/状态/边界按 contracts/ 共享契约。
- 验收：`python -m pytest -q tests/test_editing_baseline.py`；前端任务额外执行 Vitest 与 build。证据写 `evidence/E01.md`（红灯、绿灯、命令、退出码、commit、风险）。
- 完成条件：领域注册、HEAD/路由/数据库/测试基线记录；无未解释回归，未实测能力标 BLOCKED。

## E02 迁移与仓储（EDIT1-BR-002）

- [x] 前置：EDIT1-BR-001 通过；规则 EDIT1-BR-002
- 文件：`nail_media/repository/{editing_tasks,editing_runs,asset_derivatives,editing_publications}.py`
- 实现：迁移备份、事务、幂等、版本、fence 与分页。先补测试，确保失败原因对应需求；接口/状态/边界按 contracts/ 共享契约。
- 验收：`python -m pytest -q tests/test_editing_migration.py`；前端任务额外执行 Vitest 与 build。证据写 `evidence/E02.md`（红灯、绿灯、命令、退出码、commit、风险）。
- 完成条件：迁移备份、事务、幂等、版本、fence 与分页；无未解释回归，未实测能力标 BLOCKED。

## E03 工具与 schema（EDIT1-BR-003）

- [x] 前置：EDIT1-BR-002 通过；规则 EDIT1-BR-003
- 文件：`nail_media/model/editing_schema.py`、`nail_media/service/editing/tool_registry.py`、`nail_media/tool/media/editing/{crop,resize,sharpen,denoise,export}.py`、`pyproject.toml`
- 实现：实现协议、边界、EXIF、输出哈希、可选依赖。先补测试，确保失败原因对应需求；接口/状态/边界按 contracts/ 共享契约。
- 验收：`python -m pytest -q tests/test_editing_tools.py`；前端任务额外执行 Vitest 与 build。证据写 `evidence/E03.md`（红灯、绿灯、命令、退出码、commit、风险）。
- 完成条件：实现协议、边界、EXIF、输出哈希、可选依赖；无未解释回归，未实测能力标 BLOCKED。

## E04 超分 adapter（EDIT1-BR-004）

- [x] 前置：EDIT1-BR-003 通过；规则 EDIT1-BR-004
- 文件：`nail_media/tool/media/vision/super_resolution.py`、`scripts/editing_model_setup.sh`、`models.lock.json`
- 实现：本地模型能力探测、真实 smoke、资源限制、不可用阻断。先补测试，确保失败原因对应需求；接口/状态/边界按 contracts/ 共享契约。
- 验收：`python -m pytest -q tests/test_editing_super_resolution.py`；前端任务额外执行 Vitest 与 build。证据写 `evidence/E04.md`（红灯、绿灯、命令、退出码、commit、风险）。
- 完成条件：本地模型能力探测、真实 smoke、资源限制、不可用阻断；无未解释回归，未实测能力标 BLOCKED。

## E05 任务运行时（EDIT1-BR-005）

- [ ] 前置：EDIT1-BR-004 通过；规则 EDIT1-BR-005
- 文件：`nail_media/service/editing/{editing_service,executor,quality_gate}.py`、`nail_media/task/editing_worker.py`、`nail_media/task/local_jobs.py`
- 实现：生产锁、持久 claim、取消、恢复、失败分类、文件原子提交。先补测试，确保失败原因对应需求；接口/状态/边界按 contracts/ 共享契约。
- 验收：`python -m pytest -q tests/test_editing_runtime.py`；前端任务额外执行 Vitest 与 build。证据写 `evidence/E05.md`（红灯、绿灯、命令、退出码、commit、风险）。
- 完成条件：生产锁、持久 claim、取消、恢复、失败分类、文件原子提交；无未解释回归，未实测能力标 BLOCKED。

## E06 API 与审核（EDIT1-BR-006）

- [ ] 前置：EDIT1-BR-005 通过；规则 EDIT1-BR-006
- 文件：`nail_media/api/routers/editing.py`、`nail_media/api/application.py`、`nail_media/api/context.py`、`nail_media/api/schemas.py`、`tests/test_package_layout.py`
- 实现：注册路由、写保护、审核状态、图片读取、契约基线。先补测试，确保失败原因对应需求；接口/状态/边界按 contracts/ 共享契约。
- 验收：`python -m pytest -q tests/test_editing_api.py`；前端任务额外执行 Vitest 与 build。证据写 `evidence/E06.md`（红灯、绿灯、命令、退出码、commit、风险）。
- 完成条件：注册路由、写保护、审核状态、图片读取、契约基线；无未解释回归，未实测能力标 BLOCKED。

## E07 发布与删除兼容（EDIT1-BR-007）

- [ ] 前置：EDIT1-BR-006 通过；规则 EDIT1-BR-007
- 文件：`nail_media/service/editing/publication_service.py`、`nail_media/service/cloud/works_manifest.py`、`nail_media/api/routers/cloud.py`、`nail_media/tool/cloud/cos_uploader.py`、`scripts/publish_works.py`
- 实现：稳定身份、journal、锁、dry-run、回滚、删除保护。先补测试，确保失败原因对应需求；接口/状态/边界按 contracts/ 共享契约。
- 验收：`python -m pytest -q tests/test_editing_publication.py`；前端任务额外执行 Vitest 与 build。证据写 `evidence/E07.md`（红灯、绿灯、命令、退出码、commit、风险）。
- 完成条件：稳定身份、journal、锁、dry-run、回滚、删除保护；无未解释回归，未实测能力标 BLOCKED。

## E08 工作台（EDIT1-BR-008）

- [ ] 前置：EDIT1-BR-007 通过；规则 EDIT1-BR-008
- 文件：`frontend/src/views/Editing.vue`、`frontend/src/components/editing/*`、`frontend/src/api/editing.ts`、`frontend/src/composables/useEditing.ts`、`App.vue`、`Assets.vue`、`AssetDialog.vue`、`CloudUpload.vue`
- 实现：编辑、对比、任务、审核、发布预演。先补测试，确保失败原因对应需求；接口/状态/边界按 contracts/ 共享契约。
- 验收：`python -m pytest -q tests/test_editing_ui.py`；前端任务额外执行 Vitest 与 build。证据写 `evidence/E08.md`（红灯、绿灯、命令、退出码、commit、风险）。
- 完成条件：编辑、对比、任务、审核、发布预演；无未解释回归，未实测能力标 BLOCKED。

## E09 验收与交付（EDIT1-BR-009）

- [ ] 前置：EDIT1-BR-008 通过；规则 EDIT1-BR-009
- 文件：`docs/`、`evidence/`、`config/production.json`
- 实现：默认关闭开关、全量回归、真实模型实测、用户真机验收、PR。先补测试，确保失败原因对应需求；接口/状态/边界按 contracts/ 共享契约。
- 验收：`python -m pytest -q tests/test_editing_regression.py`；前端任务额外执行 Vitest 与 build。证据写 `evidence/E09.md`（红灯、绿灯、命令、退出码、commit、风险）。
- 完成条件：默认关闭开关、全量回归、真实模型实测、用户真机验收、PR；无未解释回归，未实测能力标 BLOCKED。
