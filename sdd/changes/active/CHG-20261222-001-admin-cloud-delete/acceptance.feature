# language: zh-CN
功能: 小程序后台删除联动云端
  作为美甲师
  我希望在小程序管理后台删除作品时真正删掉云端图片并同步清单
  以便所有用户下次打开都看不到该作品，且无需重新提审

  @DELCLOUD-BR-001
  场景: 云函数用临时凭证删 nails 白名单对象
    假如 传入的 key 形如 "nails/<64位sha>.<ext>"，并带正确管理口令
    当 deleteWork 云函数处理该 key
    那么 通过 cloud.deleteFile 删除该对象
    并且 源码中不出现 SecretId/SecretKey 硬编码

  @DELCLOUD-BR-001
  场景: 拒绝越界 key
    假如 传入的 key 为 "other/danger.txt"
    当 deleteWork 云函数处理
    那么 该 key 被拒绝且不调用 deleteFile

  @DELCLOUD-BR-002
  场景: 剔除作品并追加删除标记
    假如 云端 meta/works.json 含某作品
    当 删除其图片
    那么 该作品从 works.json 剔除后覆盖上传
    并且 meta/deleted_marks.json 追加一条含 sha 与时间的记录

  @DELCLOUD-BR-003
  场景: 已删作品被本地标记过滤
    假如 本地已标记某 sha 为已删
    当 refreshWorksFromCloud 合并云端清单
    那么 含该 sha 的作品不写回本地，防止复活

  @DELCLOUD-BR-003
  场景: admin 删除调云函数
    假如 美甲师在管理后台确认删除作品
    当 执行删除
    那么 本地移除并打标，同时调用 deleteWork 云函数并区分成功/失败提示

  @DELCLOUD-BR-004
  场景: 权威源剔除已删作品
    假如 云端 deleted_marks.json 含若干 sha，权威源含对应作品
    当 运行工作台同步命令
    那么 权威源剔除这些作品

  @DELCLOUD-BR-004
  场景: dry-run 不写权威源
    假如 以 dry-run 模式运行同步命令
    当 命令执行完成
    那么 权威源文件不被写入
