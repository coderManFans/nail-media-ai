# 目标验收场景；尚未接入 pytest-bdd
Feature: 采集任务生命周期
  @TASK-BR-001
  Scenario: 网络超时有限重试
    Given 采集任务发生持续网络超时
    Then 单次执行最多尝试三次
  @TASK-BR-002
  Scenario: 登录失效
    Given 平台返回 HTTP 401
    Then 阻塞任务且不自动重试
  @TASK-BR-003
  Scenario: 取消后重启
    Given 用户取消正在运行的任务
    When 后端重启
    Then 取消状态仍可查询且不自动采集
  @TASK-BR-004
  Scenario: 加工独立恢复
    Given 采集成功且向量加工失败
    When 用户重试加工
    Then 不调用采集器且保留已有素材
  @TASK-BR-005
  Scenario: 停止调度
    Given 调度器正在执行任务
    When 用户停止调度
    Then 当前任务自然结束且不启动下一任务
  @TASK-BR-006
  Scenario: 执行详情
    Given 任务执行结束
    Then 可查询开始结束时间及诊断
  @TASK-BR-007
  Scenario: 禁止重置运行中任务
    Given 任务处于 running
    When 用户请求重置
    Then 拒绝重置及重复领取
    When 确认工作者退出且持有独占锁后恢复
    Then 任务进入 blocked 直至显式重置
