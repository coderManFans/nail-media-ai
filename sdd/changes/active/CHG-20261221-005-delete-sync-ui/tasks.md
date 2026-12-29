# 任务
- [x] T1 建 SDD Change Set 与规则注册（SYNC-BR-001..004）
- [x] T2 测试先行：后端 delete 联动 API（默认关/授权/dry-run/只删成功项）+ 前端 sync 勾选静态契约（红灯确认后实现）
- [x] T3 后端实现：cloud.py 增加 sync_manifest 参数 + run_manifest_sync 可注入函数 + 响应并入
- [x] T4 前端实现：CloudUpload.vue 同步勾选/结果展示/更新过时文案 + 前端测试
- [x] T5 全量验证（后端 718 / SDD errors 0 / 前端 54 / build 成功 / API 真实 dry-run 联动剔除 1 条且源与云端未变）+ 提交工作台分支
