# T02 红灯测试证据

在实现前先提交测试，确认红灯原因是缺失新模块/页面/接口：

- `.venv/bin/python -m pytest tests/test_cloud_inventory.py -q` 收集阶段失败：`nail_media.service.cloud.cloud_inventory` 尚不存在。
- `cd frontend && npx vitest run tests/CloudInventory.spec.ts` 失败：`Failed to resolve import "../src/views/CloudInventory.vue"`。

之后按 T03–T06 实现后端纯函数/API 与前端页面、菜单，新增测试转绿。
