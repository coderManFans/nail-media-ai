Feature: 素材加工拼图切图与核对入库
  @EDIT1-BR-016
  Scenario: 把多图拼接素材切成独立图片并核对入库为新素材
    Given 素材库中有一张多图拼接素材
    When 在素材加工中选择自动识别或手动行列生成切图预览
    Then 预览只生成临时切图且原图保持不变
    When 人工核对并勾选需要的切图、确认入库
    Then 选中的切图写入 images/ 与 crawler_assets 成为新的美甲素材
    And 相同 sha 的切图不会重复入库，原图身份不变
