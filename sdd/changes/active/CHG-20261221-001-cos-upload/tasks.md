# 任务
- [x] T1 调研微信云开发存储上传路径与 COS SDK 元数据约束（含官方文档核实）
- [x] T2 `export_manifest`：三表关联筛合格图，生成 manifest（sha256/path/cloud_key/tags/source）
- [x] T3 `cos_uploader`：凭证只从环境变量读、依赖注入 client、dry-run、跳过已存在、有限重试、回填 fileID
- [x] T4 单元测试：筛选规则、凭证不落盘、dry-run 无网络副作用、跳过与重试
- [x] T5 真实 catalog 导出（345 行）与全量 pytest 回归
- [ ] T6 云环境开通后真实上传 1 张图验证元数据与小程序显示（待用户提供凭证）
- [ ] T7 小程序端改用 cloud fileID 显示真图（独立变更）
