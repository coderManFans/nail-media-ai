# 目标架构（渐进迁移）
```text
Vue views -> components/composables -> typed API client
FastAPI routers -> application services -> domain policies/ports
                                      -> infrastructure repositories/adapters
CLI/jobs/scheduler -> same application services
SQLite / filesystem / Ollama / subprocess / collector adapters
```
建议目录 nail_media/{api_routes,application,domain,infrastructure}，先建立新模块再逐步迁移；保留旧 CLI 模块和 API 入口兼容层。禁止一次性移动全仓。领域层不得依赖 FastAPI、SQLite、HTTP 或 Vue；应用层依赖端口；基础设施实现端口；组合根注入。现有 SQLite 不拆库、不改表除非独立迁移规格获批。

| 模块 | 现有入口（本地核实） | 目标责任 |
|---|---|---|
| 任务 | task_store/task_runs/collection_scheduler/local_jobs | 状态机、重试、取消、锁 |
| 采集 | icrawler_engine/mediacrawler_import/tiktok_batch | 渠道适配、来源事件 |
| 素材 | catalog/image_processing/video_frames/cluster_pipeline | 完整性、去重、聚类 |
| 标签 | tag_schema/tag_pipeline/nail_part_review | 识别契约、候选、人工保护 |
| 推荐检索 | recommendation/visual_search | 规则与查询 |
| 归档 | archive/sync | 元数据白名单与同步 |
| UI | Review.vue/AssetDialog.vue/useWorkspace.ts | 复核、详情、状态与API拆分 |

以上模块名来自既有项目上下文，迁移前逐一核实实际代码。
