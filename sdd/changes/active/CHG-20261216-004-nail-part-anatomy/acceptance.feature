# language: zh-CN
功能: 美甲部位按解剖结构判定

  @TAG-BR-002
  场景: 手部特写不会被判为足部
    假如 图片中可见手指、手掌或手腕
    当 AI 生成标签
    那么 nail_part 必须是 hand
    并且 visual_evidence 必须引用手部解剖特征

  @TAG-BR-002
  场景: 结论与证据矛盾时降级为未知
    假如 模型输出 nail_part 为 foot
    但是 描述或视觉证据只提到手部
    当 标签被规范化
    那么 nail_part 降级为 unknown
    并且 review_reasons 包含 nail_part_evidence_conflict
    并且 该素材进入复核而不是推荐

  @TAG-BR-002
  场景: 足部证据不被误判
    假如 描述与视觉依据都提到脚趾或脚掌
    当 AI 生成标签
    那么 nail_part 为 foot 时不标记冲突
