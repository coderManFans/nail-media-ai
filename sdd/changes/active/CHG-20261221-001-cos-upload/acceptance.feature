# language: zh-CN
功能: 合格美甲图导出与 COS 批量上传

  @COS-BR-001
  场景: 只导出合格图
    假如 catalog 中有 success/review/failed 三种状态的打标
    当 生成待上传清单
    那么 只纳入 status=success 且 is_nail_art=true 且 image_quality 为 high 或 medium 的图
    并且 每条记录包含 sha256、本地路径、目标 cloud key、标签与来源

  @COS-BR-002
  场景: 凭证不落盘
    假如 环境变量未提供 COS 凭证
    当 初始化上传器
    那么 拒绝执行并提示缺少哪些环境变量
    并且 任何日志与清单中都不出现 secretId 或 secretKey

  @COS-BR-003
  场景: dry-run 不产生网络副作用
    假如 以 dry-run 模式运行上传
    当 处理清单
    那么 不调用 COS SDK 的上传接口
    并且 输出将要上传的文件数量与目标路径

  @COS-BR-004
  场景: 跳过已存在并有限重试
    假如 某个文件云端已存在
    当 批量上传
    那么 该文件被跳过且不重复上传
    并且 上传失败按配置的上限重试，超过上限后记录失败并继续其余文件
