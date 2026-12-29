# 任务
- [x] T1 建 SDD Change Set 与规则注册（DEL-BR-001..004）
- [x] T2 测试先行：cos 删除工具（白名单/dry-run/授权/重试/差集）+ 删除路由（闸门/objects/delete）失败测试
- [x] T3 工具层实现：cos_uploader 增加 delete_keys / diff_orphan_keys / list_keys / delete_object
- [x] T4 CLI 实现：scripts/delete_from_cloud.py（explicit / orphans 模式）
- [x] T5 路由实现：cloud.py 增加 GET objects + POST delete，契约操作数 43→45
- [x] T6 前端删除区：CloudUpload.vue 勾选/二次确认/结构化结果 + 前端测试
- [x] T7 全量验证：后端 pytest（704）、前端 52、SDD errors 0、build 成功；真实 dry-run 验证；提交分支不合并
