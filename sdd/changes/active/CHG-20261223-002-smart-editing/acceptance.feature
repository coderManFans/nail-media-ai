Feature: 美甲加工第2期
  @EDIT2-BR-001
  Scenario: A01 本地模型能力
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行 A01 对应正常、异常及边界用例
    Then Ollama loopback allowlist、模型 digest、MediaPipe/rembg 探测
    And 原始素材与现有业务不受破坏
  @EDIT2-BR-002
  Scenario: A02 计划持久化
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行 A02 对应正常、异常及边界用例
    Then 计划状态、快照、确认幂等
    And 原始素材与现有业务不受破坏
  @EDIT2-BR-003
  Scenario: A03 Skill 加载
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行 A03 对应正常、异常及边界用例
    Then 校验 manifest、版本、digest、只读加载，运行快照
    And 原始素材与现有业务不受破坏
  @EDIT2-BR-004
  Scenario: A04 Agent planner
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行 A04 对应正常、异常及边界用例
    Then 结构化输出、上下文预算、最多一次修复、拒绝未知工具
    And 原始素材与现有业务不受破坏
  @EDIT2-BR-005
  Scenario: A05 智能构图与背景
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行 A05 对应正常、异常及边界用例
    Then 关键点/分割、保护前景、人工降级
    And 原始素材与现有业务不受破坏
  @EDIT2-BR-006
  Scenario: A06 AI 质量评审
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行 A06 对应正常、异常及边界用例
    Then 原图成品对比、风险标记、不自动批准
    And 原始素材与现有业务不受破坏
  @EDIT2-BR-007
  Scenario: A07 API 与 UI
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行 A07 对应正常、异常及边界用例
    Then 自然语言计划、确认、能力状态、手工回退
    And 原始素材与现有业务不受破坏
  @EDIT2-BR-008
  Scenario: A08 真实验收
    Given 已准备隔离测试库与授权样本，前置任务通过
    When 执行 A08 对应正常、异常及边界用例
    Then 真实本地模型、样本保真、全量回归、批准
    And 原始素材与现有业务不受破坏
