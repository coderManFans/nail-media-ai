# language: zh-CN
功能: 云端动态作品清单（免提审下架）

  @DYN-BR-001
  场景: 清单从权威源生成且可复现
    假如 config/works-source.json 含 331 条作品，每条图片 URL 带完整 sha
    当 生成云端 works.json
    那么 输出作品条数与源一致、每条保留 id/title/category/desc/tags/images/source 字段
    并且 同一源重复生成的 JSON 字节一致（稳定排序）

  @DYN-BR-002
  场景: 发布受授权闸门与凭证安全约束
    假如 未带显式授权确认
    当 触发真实发布 works.json
    那么 拒绝执行
    并且 dry-run 不联网、不写云端，凭证只从环境变量读取且不进日志

  @DYN-BR-003
  场景: 删除图片时按 sha 剔除并重新发布
    假如 删除 nails/<sha>.jpg 且该 sha 对应某作品
    当 联动更新清单
    那么 源清单中该作品被剔除，其余作品不受影响
    并且 已无作品的 sha 不会残留在云端 works.json 中

  @DYN-BR-004
  场景: 小程序拉取云端清单并安全回退
    假如 小程序启动且云端 works.json 可用
    当 拉取成功
    那么 用云端作品覆盖本地 seed 作品，保留 seed=false 的用户作品与互动数据
    并且 拉取失败或离线时回退本地清单且不清空用户数据
