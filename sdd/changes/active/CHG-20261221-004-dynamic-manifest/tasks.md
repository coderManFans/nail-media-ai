# 任务
- [x] T1 建 SDD Change Set 与规则注册（DYN-BR-001..004）
- [ ] T2 测试先行：works.json 生成/剔除/闸门/dry-run + 小程序拉取回退静态契约
- [ ] T3 权威源：复制 cloud_works.js → config/works-source.json（331 条）
- [ ] T4 工作台服务 works_manifest.py（build/remove/sha_from_url/publish）+ CLI publish_works.py
- [ ] T5 删除联动：delete_from_cloud.py 增加 --sync-manifest
- [x] T6 小程序 store.js 动态拉取 + app.js onLaunch 调用 + node --check 语法通过
- [x] T7 全量验证（后端 711 / SDD errors 0 / 前端 52 / build 成功 / 真实 dry-run 发布 331 条 / 删除联动剔除 1 条）+ 提交两个项目
