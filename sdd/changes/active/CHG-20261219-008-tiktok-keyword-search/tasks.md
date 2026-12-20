# 任务
- [x] T1 调研三条候选路径并实测（web 接口签名 / yt-dlp 列表 / 浏览器搜索页）
- [x] T2 `tiktok_browser`：搜索页取链接、去重、人类节奏、风控与登录墙识别
- [x] T3 `tiktok_login`：Playwright 扫码登录，只判断会话 cookie 是否存在
- [x] T4 `login_runner` 增加 TikTok 分支（本仓库模块子进程，复用日志/取消/状态）
- [x] T5 `orchestrator`：TikTok 关键词搜索 → `run_batch`；链接清单路径不变
- [x] T6 API/UI：TikTok 增加「关键词搜索 / 视频链接清单」二选一，字段互斥并如实描述
- [x] T7 单元测试：搜索协议（假浏览器）、路由、登录接线
- [ ] T8 真实运行：登录一次后跑 `nail art` 关键词搜索，记录证据
- [ ] T9 文档与规格收敛（`docs/COLLECTION.md`、COL-BR-006/007 状态）
