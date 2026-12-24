# 方案
目标：按职责分层、按领域分包，纯结构调整，行为与契约不变。

| 包 | 职责 | 内容 |
|---|---|---|
| `api` | HTTP 契约 | `application.py`（应用与全部路由）、`__init__.py`（导出 app） |
| `task` | 任务编排与调度 | orchestrator、collection_scheduler、scheduler_jobs、local_jobs、collection_admin、postprocess |
| `service` | 领域用例 | tagging/、collection/、production/、search/、archive/、analysis/、part_review |
| `repository` | SQLite 持久化 | catalog、task_store、task_runs、processing_runs、scheduler_control、collection_provenance、tag_dictionary、statistics |
| `tool` | 外部适配器与媒体工具 | collectors/、crawler/、tiktok/、media/、llm/、smoke/ |
| `model` | 纯领域模型 | tag_schema、video_assets |
| `common` | 基础设施 | production_lock、failure_policy |

约束：模块级无循环导入；跨包依赖白名单冻结在 `tests/test_package_layout.py`，新增反向依赖必须显式登记。
