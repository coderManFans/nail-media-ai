# Vue/TS规范
Vue3 Composition API、script setup、TS严格类型；API DTO集中定义，运行时响应边界校验；禁止新增无理由 any。页面负责布局和编排，组件负责展示/交互，composable负责状态和生命周期，API client统一错误处理。请求竞态用序号或取消机制，卸载清理轮询；批量操作使用稳定复合键和快照，部分失败可见。保留 UI-001~013：中文业务展示、技术字段只读或隐藏、无默认原始JSON、空/加载/失败态明确、隐藏字段不重置。不得强制迁移 Pinia/Router，必要时ADR。
