Feature: 教程字幕自动判为制作过程
  @TAG-BR-008
  Scenario: 成品图带教程字幕仍判为制作过程
    Given 模型初判 content_type 为 finished
    And 图片文字包含教程或步骤字幕线索
    When 生成标签结果
    Then content_type 自动纠偏为 process
    And 保留原值与复核原因且不提升推荐资格
