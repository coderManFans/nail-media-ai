# 技术方案：用户互动匿名汇总与工作台定时同步

## 目标
把小程序端点赞/喜欢/收藏/评分/标签四类互动从仅设备本地打通到工作台，供美甲师了解热度。

## 用户决策
- 匿名汇总热度，不做用户明细（不引入 openid）。
- 用户点选标签单独存 userTags，不混入 AI 标签体系。
- 云函数上报到云端；工作台定时任务每小时 + 服务重启时同步；工作台没启动数据先落云端。

## 数据流
1. 小程序点互动 -> store.js 本地写入成功 -> fire-and-forget 调 reportInteraction（失败静默）。
2. 云函数读 meta/interactions.json -> 按作品 id 聚合 -> 覆盖写回（wx-server-sdk 临时凭证，无密钥）。
3. 工作台定时（启动即跑 + 每小时）拉公有读 interactions.json -> 规范化 -> 整表替换本地 SQLite。
4. 素材详情按 image_sha -> cloud_<前12位> 查本地库，展示热度与用户反馈标签。

## 关联键
作品 id = cloud_<sha前12位>，两端一致；素材 image_sha 为 64 位 sha，前端截取前 12 位映射。

## 文件变更
- 小程序：cloudfunctions/reportInteraction/{index.js,logic.js,package.json,test_logic.js}；utils/store.js 上报点。
- 工作台：nail_media/api/routers/interactions.py；api/application.py 注册；tests/test_interaction_sync.py；契约 48→50。
- 前端：useWorkspace.ts（interactions state + interactionFor + loadInteractions）；AssetDialog.vue（热度区+用户反馈标签区）。

## 取舍
- 匿名汇总无法防刷/去重人数（已获用户认可）。
- score 替换制：首次 count+1，改分带 oldScore 修正 sum。
- 定时任务用守护线程 + 锁防重入，NAIL_MEDIA_DISABLE_SCHEDULER=1 可关闭。

## 回滚
本地库 interactions.sqlite3 可删除重建；云端 interactions.json 回滚从备份恢复。
