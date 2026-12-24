# Requirements — CHG-20261224-005

1. 对比本地素材内容类型与云端 `nails/` 原图对象，只保留 `content_type=finished` 的云端图片。
2. 本地有效内容类型人工标签优先于 AI 标签；process/product/unrelated/unknown 及缺失标签的本地素材均属于非成品。
3. 仅匹配 `<prefix>/<64位sha>.<ext>` 原图对象，跳过 `nails/derivatives/` 成品、其它前缀以及本地无法匹配的远端对象。
4. dry-run 只统计不删除；真实删除必须显式 `--confirm-authorized`；凭证只从环境变量读取，不落盘、不进输出。
5. 删除失败按上限重试并报告，支持 `--limit` 与失败退出码。
