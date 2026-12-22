# 任务
- [x] T1 新建 Change Set 与规则注册（PERMDEL-BR-001..004）
- [x] T2 测试先行：新增 tests/test_workbench_permanent_delete.py，红灯确认（导入/路由/前端缺失）
- [x] T3 纯函数：works_manifest 增 consume_deleted_marks / works_pending_permanent_delete
- [x] T4 API：cloud.py 增 fetch_deleted_marks / run_permanent_delete / GET deleted-marks / POST permanent-delete
- [x] T5 前端：CloudUpload.vue 增标记展示、待永久删除列表、永久删除入口与结果展示
- [x] T6 验证：新增测试 9 passed、前端 build 成功、SDD validate、全量 pytest
