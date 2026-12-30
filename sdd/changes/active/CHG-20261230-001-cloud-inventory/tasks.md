# Tasks — CHG-20261230-001-cloud-inventory

- [x] T01 注册 asset-management 规则 CLOUDINV-BR-001..004 与变更集、索引路径
- [x] T02 红灯测试：`tests/test_cloud_inventory.py`（纯函数/API/安全边界/静态菜单契约）与 `frontend/tests/CloudInventory.spec.ts`
- [x] T03 后端纯函数：`cloud_inventory.py`（全量本地素材、云端原图对比、候选筛选）；旧 CLI 复用共享函数保持行为
- [x] T04 API：`GET /api/cloud/inventory`、`POST /api/cloud/inventory/cleanup`（只读对比、候选重算、授权/写保护/演示模式、dry-run、失败隔离、作品清单联动）
- [x] T05 前端：独立顶层菜单「云端对账」+ `CloudInventory.vue` 中文指标/筛选/表格/清理预览与二次确认流程
- [x] T06 契约同步：OpenAPI 操作数 75→77；既有云/编辑/布局测试回归
- [x] T07 验证：新增测试全绿、全量后端/前端回归、构建、UI 校验、SDD 校验；写 evidence 与 verification
- [ ] T08 真实 COS 生产对账与清理（BLOCKED：需生产凭证与负责人显式授权，不在本次自动执行）
