# 任务
- [x] T1 建 SDD Change Set 与规则注册（DELCLOUD-BR-001..004）
- [x] T2 测试先行：云函数纯逻辑（白名单/口令/剔除/标记）、小程序打标分支、工作台剔除权威源的失败测试（红灯 5 failed 确认）
- [x] T3 云函数 deleteWork 实现（index.js + package.json，wx-server-sdk 临时凭证）+ CLI 部署成功（chilly-sloth 环境）
- [x] T4 小程序接入：store.js 本地删除标记 + 合并过滤；admin.js 调云函数；app.js 云开发初始化
- [x] T5 工作台同步：works_manifest 增 apply_deleted_marks 纯函数 + sync_deleted_marks.py CLI
- [x] T6 全量验证（后端 732 passed / node 注入 / SDD errors 0 / build / 小程序 node --check）+ 提交两项目
