# 迁移操作
在 catalog.sqlite3 同库新增六表（包含发布 journal，较初稿五表多一张，防止云端/本地不一致）。先 sqlite backup API 备份，检查 crawler_assets 主键和 JSON1，暂停生产 worker，运行 SQL 后 foreign_key_check/integrity_check。重复执行须无变化；测试旧库和空库（空库拒绝迁移）。时间 UTC ISO8601；JSON 字段为规范化 JSON；sha 64位小写 hex、路径相对 root，由服务校验。parent_id 必须同 source，禁止循环；reviewed_by 本地操作者标识，不声称有用户认证。版本分配在 BEGIN IMMEDIATE 内。回滚优先关闭 feature flag 保留数据；只有未发布且备份确认才可逆序 DROP，禁止生产自动删表。
