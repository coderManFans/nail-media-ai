Feature: 按本地内容类型清理云端非美甲成品图片
  @COS-BR-007
  Scenario: 只删除本地非美甲成品对应的云端原图
    Given 本地素材有效内容类型人工标签优先
    And 云端存在 finished 与非 finished 素材的原图对象
    When 运行云端非成品清理脚本
    Then finished 原图保留
    And process/product/unrelated/unknown 与缺失标签的原图进入删除候选
    And derivatives 成品与本地无法匹配的远端对象不被删除
    When 执行真实删除
    Then 未显式确认授权时拒绝删除
    And 显式确认后只删除候选对象
