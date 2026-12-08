Feature: V0.3.1 acceptance fixes
  @COL-BR-001
  Scenario: 区分采集入口和来源域名；记录下载尝试、成功、失败及原因，单素材403不阻断其他合法素材。
    Given an offline acceptance fixture
    Then the domain rule is satisfied

  @ASSET-BR-001
  Scenario: 按执行批次关联新增及重复素材，保存关键词快照和采集时间；历史未知不伪造。
    Given an offline acceptance fixture
    Then the domain rule is satisfied

  @TAG-BR-001
  Scenario: 人工新建缺省手部，AI按视觉判断手足或未知；矛盾进入复核，保护人工标签。
    Given an offline acceptance fixture
    Then the domain rule is satisfied
