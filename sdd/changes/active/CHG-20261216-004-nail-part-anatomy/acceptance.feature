# language: zh-CN
功能: 美甲部位按解剖结构判定

  @TAG-BR-002
  场景: 手部特写不会被判为足部
    假如 图片中可见手指、手掌或手腕
    当 AI 生成标签
    那么 nail_part 必须是 hand
    并且 visual_evidence 必须引用手部解剖特征

  @TAG-BR-002
  场景: 单根手指特写仍判手部
    假如 图片只有一根手指的特写，看不到手掌
    当 AI 生成标签
    那么 nail_part 为 hand
    并且 不会因为缺少手掌线索而判为 unknown

  @TAG-BR-002
  场景: 结论与证据矛盾时按解剖证据纠正
    假如 模型输出 nail_part 为 foot
    但是 描述或视觉证据只提到手部
    当 标签被规范化
    那么 nail_part 纠正为 hand
    并且 记录 nail_part_original=foot 与 nail_part_source=evidence_correction
    并且 review_reasons 包含 nail_part_evidence_conflict

  @TAG-BR-002
  场景: 高置信候选可低风险自动回写
    假如 专项复核候选与原始部位不一致
    并且 候选置信度不低于 0.8
    并且 原始描述支持候选部位
    并且 该素材没有人工标签
    当 执行自动回写
    那么 原始标签部位被更新且记录来源与历史

  @TAG-BR-002
  场景: 自动回写不覆盖人工标签
    假如 素材已有手工标签
    当 执行自动回写
    那么 原始标签保持不变
