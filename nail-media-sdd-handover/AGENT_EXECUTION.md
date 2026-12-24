# 本地 Coding Agent 执行协议
1. git status、git log -1、读取 AGENTS.md 与全部关联治理、领域规格；确认本地分支与数据备份。不得 reset --hard、强推或覆盖用户修改。
2. 读取现有 CLI --help、模板和 validator；将本包映射到现有 Change Set，生成合法 change.json、traceability.json、acceptance.feature，不能仅复制 Markdown 就宣称通过。
3. 每个任务先定位代码和调用链、写失败测试、实现最小改动、执行目标测试、全量回归、更新证据。重构前先锁定契约；禁止删除断言、吞异常、扩大范围。
4. 每次提交记录任务ID、规则ID、测试节点、SHA、命令、退出码、证据路径、风险。未运行 NOT_RUN，失败 FAIL，阻塞 BLOCKED。
5. CI 失败修复后重新执行；不使用 continue-on-error 掩盖必要门禁。未经用户批准不合并或推进下一阶段。
6. 真实采集、账号登录、模型下载、数据迁移均另行批准。只使用隔离 fixture 或现有授权素材副本。
7. 每轮更新 progress/CURRENT_STATUS.md、QUALITY_METRICS.md、EXECUTION_LOG.md，按日期归档；原始日志脱敏，不提交素材、数据库、密钥。
