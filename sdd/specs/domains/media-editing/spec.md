# media-editing
状态：DRAFT / 第一期规则已注册（实现中，未验收）
目标范围：美甲素材加工（原图 → 派生成品 → 人工审核 → 受控发布）。默认关闭，不影响既有采集、打标、V3 识别与互动同步。
当前实现线索见索引；存在代码不等于验收通过。规则下的测试节点是已验证的执行证据，规则状态随证据更新，未列证据的条款视为未验收。

变更集：`sdd/changes/active/CHG-20261223-001-media-editing`（第一期 E01–E09）。
编号约定：沿用随包原始编号 `EDIT1-BR-00n`（第一期）与 `EDIT2-BR-00n`（第二期，未注册）。
原 validator 的规则 ID 正则 `^\s*-\s+([A-Z]+-[A-Z]+-\d{3})\b` 不接受首段含数字；
经用户 2026-12-23 决策"保留原编号"，已把 `sdd/scripts/validate.py` 的两处正则扩展为
`[A-Z][A-Z0-9]*-[A-Z]+-\d{3}`（向后兼容全部既有规则 ID）。

## 稳定规则（第一期）
- EDIT1-BR-001 注册 media-editing 领域、规则与变更集，记录实际 HEAD、现有 HTTP 操作、数据库结构与测试基线；基线可重复校验，既有操作不得因本期改动消失。
  - 证据：`tests/test_editing_baseline.py::test_domain_and_rules_are_registered_in_index`、
    `tests/test_editing_baseline.py::test_existing_http_operations_are_all_still_registered`
- EDIT1-BR-002 迁移与仓储：迁移前备份、单事务、可重复执行、版本分配互斥、claim fence 与分页查询。
- EDIT1-BR-003 工具与 schema：实现统一工具协议，校验参数边界、EXIF 方向、输出哈希；可选依赖缺失时明确拒绝而非降级伪造。
- EDIT1-BR-004 超分 adapter：本地模型能力探测、真实 smoke、资源限制；模型不可用时以 `MODEL_UNAVAILABLE` 阻断。
- EDIT1-BR-005 任务运行时：复用生产锁、持久 claim、协作式取消、过期租约恢复、失败分类重试上限、派生文件原子提交。
- EDIT1-BR-006 API 与审核：注册 `/api/editing` 路由，写保护、审核状态机、派生图读取隔离、更新 HTTP 契约基线。
- EDIT1-BR-007 发布与删除兼容：以原图 sha 为稳定身份，发布 journal、锁、dry-run 预演、回滚与删除保护。
- EDIT1-BR-008 工作台：编辑、原图/成品对比、任务进度、人工审核与发布预演界面。
- EDIT1-BR-009 验收与交付：默认关闭开关，既有测试回归、真实模型实测、用户真机验收与 PR。

## 第二期（未注册，勿实施）
- 第二期 `EDIT2-BR-001`–`EDIT2-BR-008`（智能编辑）在第一期验收并获人工批准后才注册与实施。
