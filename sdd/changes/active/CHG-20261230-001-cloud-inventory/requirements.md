# 需求 — CHG-20261230-001-cloud-inventory

## 背景
前期上传到云端的素材中包含较多不合适/不合格图片，需要一个独立入口把**全部本地素材**与云端图片及标记做全量对比，找出云端存在但不合适的图片并有控制地从云端删除。现有云端上传/删除能力嵌在素材管理页，且旧 CLI `scripts/delete_non_finished_from_cloud.py` 仅按内容类型、只能在命令行使用。

## 目标（CLOUDINV-BR-001..004）
- **CLOUDINV-BR-001 独立菜单入口**：新增顶层菜单「云端对账」（不嵌套在素材管理/素材加工/采集配置页面内）；页面默认全量加载对账结果，使用中文状态/标签展示，按 UI-001..004 不展示原始 JSON/日志；未配置 COS 凭证时明确提示且不伪造云端状态。
- **CLOUDINV-BR-002 全量本地素材对比**：`GET /api/cloud/inventory` 只读对比全部本地素材（`crawler_assets` + AI/人工标签 + `asset_deletion_marks`；人工标签优先）与云端 `nails/` 原图；同时读取 `config/works-source.json` 与云端 `meta/deleted_marks.json`。返回中文可渲染的条目与汇总：本地素材数、内容类型分布、云端原图数、两边都有、只在本地、只在云端、已上作品清单、云端已标记删除、派生/其它 key 忽略数。响应不泄露 COS 凭证或底层地址。
- **CLOUDINV-BR-003 不合格候选与安全边界**：仅当本地与云端原图都存在，且满足以下任一条件时列为清理候选：内容类型非 `finished`、`has_face=true`、本地已标记删除、云端已标记删除。`finished` 且无上述原因、仅本地存在、仅云端存在（本地无记录）、`nails/derivatives/` 成品、`meta/` 清单或非法 key 均不进入默认清理候选；仅云端对象不自动删除。
- **CLOUDINV-BR-004 受控云端清理**：`POST /api/cloud/inventory/cleanup` 只能针对服务端重新计算出的候选原图 key，dry-run 不调用删除接口且不写文件/云端；真实清理必须通过写保护、Origin 校验、显式授权、非演示模式；失败按上限重试并结构化报告；成功删除且命中 `works-source.json` 时剔除对应作品并重发 `meta/works.json`，未命中不重发；任何情况下不删除本地图片/不新增本地删除标记，不删除 derivatives/meta/仅云端对象；未配置凭证 fail-closed。

## 非目标
- 不修改已有云端上传、孤儿对象、永久删除、素材详情删除等既有接口与页面行为。
- 不自动执行清理；所有真实删除必须人工勾选授权并二次确认。
- 不新增数据库表/迁移；不回填或改写本地素材标签。
- 不替换小程序端逻辑；云端删除后仅通过既有 works.json 机制同步小程序下架。

## 约束
- 治理与开发流程：`sdd/governance/constitution.md`、`testing-policy.md`、`ui-standards.md`。
- 先红灯测试后实现；前端交互遵循中文状态与结构化展示，禁止原始 JSON/日志默认展示。
- 既有测试契约：`'云端上传'` 独立菜单仍保持移除（本次新增菜单名为 `'云端对账'`，不冲突）；HTTP OpenAPI 操作数 75→77。
