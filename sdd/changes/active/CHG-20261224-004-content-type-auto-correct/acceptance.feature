Feature: 内容类型自动纠偏
  @TAG-BR-007
  Scenario: 自动纠正可由证据确定的错误内容类型
    Given 一条非人工标签 status 为 review 且 content_type 为 finished
    And 其描述或图片文字明确是正在操作/制作过程/教程
    When 执行内容类型自动纠偏
    Then content_type 自动改为 process 并保留 content_type_original 和只读 OCR 字段
    And 人工标签与已合格素材不被改写
    When 打开内容类型复核页
    Then 待复核队列只展示内容类型缺失或 unknown 的素材
    And 内容类型明确但款式待复核的素材不出现在待复核队列
