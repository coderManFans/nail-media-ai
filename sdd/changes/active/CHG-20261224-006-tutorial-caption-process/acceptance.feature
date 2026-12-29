Feature: 教程字幕自动判为制作过程
  @TAG-BR-008
  Scenario: 成品图带教程字幕仍判为制作过程
    Given 模型初判 content_type 为 finished
    And 图片文字包含教程或步骤字幕线索
    When 生成标签结果
    Then content_type 自动纠偏为 process
    And 保留原值与复核原因且不提升推荐资格
  @TAG-BR-009
  Scenario: 重跑后补全漏填的款式依据
    Given 全库重跑后的 finished 标签存在款式但 style_evidence 为空
    And 描述或视觉依据包含该款式线索
    When 执行款式依据恢复
    Then 补全 style_evidence 并清除对应缺失复核原因
    And 人工标签对应的 AI 行保持不变
