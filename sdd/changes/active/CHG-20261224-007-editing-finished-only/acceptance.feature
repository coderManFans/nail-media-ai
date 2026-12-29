Feature: 素材加工仅展示美甲成品
  @EDIT1-BR-017
  Scenario: 素材加工只列出内容类型为美甲成品的素材
    Given 素材库中存在 finished、process、product、unrelated 与未标记素材
    And 人工标签可覆盖 AI 内容类型
    When 素材加工请求素材列表（content_type=finished）
    Then 只返回有效内容类型为 finished 的素材
    And 已删除标记素材不出现且总数与分页一致
    And 素材加工前端请求固定携带 content_type=finished
