Feature: 内容类型识别与云端可见门槛
  @TAG-BR-004
  Scenario: 制作过程图片不得识别为美甲成品
    Given 一张正在涂抹/带工具瓶罐/带教程步骤文字的图片
    When 打标主模型判为 finished
    Then 二次复核或文字/视觉证据命中制作过程线索时纠正为 process
    And 保留 content_type_original 与 content_type_source
    And 清空成品标签、need_review=true、recommendation_eligible=false

  @COS-BR-005
  Scenario: 只有美甲成品允许上传云端并在小程序可见
    Given 素材库中存在 finished、process、product、unknown 或缺失 content_type 的素材
    When 生成上传清单、查询上传状态或发布云端作品清单
    Then 只有 content_type=finished 的美甲成品进入上传清单与作品清单
    And 非成品与缺失内容类型的素材被排除并报告数量
