Feature: 内容类型复核与合格图片门槛
  @TAG-BR-005
  Scenario: 内容类型复核展示完整识别依据并可人工判定
    Given 一人进入识别复核的内容类型复核页签
    Then 列表展示素材描述、视觉判断依据、图片文字、是否有人脸与复核原因
    And 人工修改内容类型/是否有人脸后写入人工标签并立即影响合格与上传判定

  @TAG-BR-006
  Scenario: 打标与历史标签具备是否有人脸标识
    Given 一张含真实人脸的图片
    When 执行打标或历史人脸回填
    Then 标签写入 has_face=true 与 has_face_source
    And recommendation_eligible 为 false，人工标签不被回填覆盖

  @COS-BR-006
  Scenario: 合格图片必须为美甲成品且不含人脸
    Given 素材的 content_type=finished 且 has_face=true 或非 finished
    When 计算合格图片、生成上传清单或发布小程序作品清单
    Then 该素材被排除；仅 finished 且无人脸、未被删除的素材合格
