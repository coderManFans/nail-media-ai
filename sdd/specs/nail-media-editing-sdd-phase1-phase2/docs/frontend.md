# Vue3 加工工作台
App.vue 注册 editing 菜单；Assets.vue 单选/多选加工入口；AssetDialog.vue 展示版本、当前发布状态、原图/成品对比；CloudUpload.vue 增加发布预演与冲突提示。新增 views/Editing.vue、components/editing/{RecipeEditor,CompareViewer,RunTimeline,DerivativeReview,PublishPreview}.vue、api/editing.ts、composables/useEditing.ts。沿用 workspace.css 和现有 UI 规范。
页面：左侧素材列表与过滤，中间原图/成品双视图和滑杆（真实两张图，保持同一缩放坐标），右侧有序步骤参数、输出预估、运行按钮。任务列表展示成功/失败/取消数、错误可读文案、步骤进度、重试；轮询2秒，卸载停止，终态停止。审核页支持批准/拒绝（拒绝必填原因），版本切换不触发发布。发布弹窗显示旧新图片、work ID、dry-run 结果和明确授权勾选；409 刷新预演。第二期新增自然语言输入、方案编辑、模型可用状态、风险提示、人工确认；模型不可用可切回手动模板。所有写请求禁重复点击，失败保留输入；不得默认展示 JSON、路径或凭证。键盘操作、加载/空/错误态、窄屏布局需验收。
