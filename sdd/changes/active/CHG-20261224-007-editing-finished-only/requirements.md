# Requirements — CHG-20261224-007

1. 素材加工左侧素材列表只展示内容类型为美甲成品（effective content_type = finished）的素材，不再出现教程/过程图、产品图或无关图。
2. 内容类型判断以人工标签优先（manual_tags 覆盖 AI 标签）；没有标签的素材视为 unknown 不展示。
3. 后端 `GET /api/assets` 增加可选 `content_type` 过滤参数，并与已有状态筛选、删除标记排除、分页总数兼容。
4. 默认状态下素材加工展示所有标签状态的美甲成品（已打标/待复核等），仍可通过状态筛选缩小范围。
