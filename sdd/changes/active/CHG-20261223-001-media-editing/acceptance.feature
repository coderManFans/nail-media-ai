Feature: 美甲加工第1期
  @EDIT1-BR-001
  Scenario: E01 基线与治理
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行 E01 对应的注册与基线校验
    Then 领域、规则、变更集均已注册，HEAD、现有路由、数据库与测试基线有可重复校验
    And 原始素材与现有业务不受破坏

  @EDIT1-BR-002
  Scenario: E02 迁移与仓储
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行迁移与仓储用例
    Then 迁移备份、事务、幂等、版本、fence 与分页均成立
    And 原始素材与现有业务不受破坏

  @EDIT1-BR-003
  Scenario: E03 工具与 schema
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行工具协议与边界用例
    Then 参数边界、EXIF 方向、输出哈希与可选依赖处理均按契约
    And 原始素材与现有业务不受破坏

  @EDIT1-BR-004
  Scenario: E04 超分 adapter
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行能力探测与真实 smoke
    Then 模型可用性可判定，资源受限或缺失时明确阻断
    And 原始素材与现有业务不受破坏

  @EDIT1-BR-005
  Scenario: E05 任务运行时
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行任务 claim、取消、恢复与失败用例
    Then 生产锁、持久 claim、取消、恢复、失败分类与原子提交均成立
    And 原始素材与现有业务不受破坏

  @EDIT1-BR-006
  Scenario: E06 API 与审核
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 调用 /api/editing 各接口
    Then 写保护、审核状态、图片读取与契约基线均按契约
    And 原始素材与现有业务不受破坏

  @EDIT1-BR-007
  Scenario: E07 发布与删除兼容
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行发布预演、回滚与删除保护用例
    Then 稳定身份、journal、锁、dry-run、回滚与删除保护均成立
    And 原始素材与现有业务不受破坏

  @EDIT1-BR-008
  Scenario: E08 工作台
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行前端组件与交互用例
    Then 编辑、对比、任务、审核与发布预演均有可重复验证
    And 原始素材与现有业务不受破坏

  @EDIT1-BR-009
  Scenario: E09 验收与交付
    Given 第一期 E01 至 E08 已通过
    When 执行默认关闭开关与全量回归
    Then 全量回归通过、真实模型实测与用户真机验收结果如实记录
    And 原始素材与现有业务不受破坏
