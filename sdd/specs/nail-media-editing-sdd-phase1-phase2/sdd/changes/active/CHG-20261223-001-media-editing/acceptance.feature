Feature: 美甲加工第1期
  @EDIT1-BR-001
  Scenario: E01 基线与治理
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行 E01 对应正常、异常及边界用例
    Then 注册领域及规则，记录 HEAD、现有路由、数据库、测试基线
    And 原始素材与现有业务不受破坏
  @EDIT1-BR-002
  Scenario: E02 迁移与仓储
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行 E02 对应正常、异常及边界用例
    Then 迁移备份、事务、幂等、版本、fence 与分页
    And 原始素材与现有业务不受破坏
  @EDIT1-BR-003
  Scenario: E03 工具与 schema
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行 E03 对应正常、异常及边界用例
    Then 实现协议、边界、EXIF、输出哈希、可选依赖
    And 原始素材与现有业务不受破坏
  @EDIT1-BR-004
  Scenario: E04 超分 adapter
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行 E04 对应正常、异常及边界用例
    Then 本地模型能力探测、真实 smoke、资源限制；不可用明确阻断
    And 原始素材与现有业务不受破坏
  @EDIT1-BR-005
  Scenario: E05 任务运行时
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行 E05 对应正常、异常及边界用例
    Then 生产锁、持久 claim、取消、恢复、失败分类、文件原子提交
    And 原始素材与现有业务不受破坏
  @EDIT1-BR-006
  Scenario: E06 API 与审核
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行 E06 对应正常、异常及边界用例
    Then 注册路由、写保护、审核状态、图片读取、契约基线
    And 原始素材与现有业务不受破坏
  @EDIT1-BR-007
  Scenario: E07 发布与删除兼容
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行 E07 对应正常、异常及边界用例
    Then 稳定身份、journal、锁、dry-run、回滚、删除保护
    And 原始素材与现有业务不受破坏
  @EDIT1-BR-008
  Scenario: E08 工作台
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行 E08 对应正常、异常及边界用例
    Then 编辑、对比、任务、审核、发布预演
    And 原始素材与现有业务不受破坏
  @EDIT1-BR-009
  Scenario: E09 验收与交付
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行 E09 对应正常、异常及边界用例
    Then 默认关闭开关，回归、模型实测、用户真机验收、PR
    And 原始素材与现有业务不受破坏
