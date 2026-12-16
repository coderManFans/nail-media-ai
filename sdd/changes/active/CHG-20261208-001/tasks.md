# 任务
- [x] 汇总 BUG-001..011、OPT-001..016
- [x] 标签弹窗移除冗余分类字段
- [x] 下载统计及来源追踪代码和离线测试
- [x] 批次关联、配置快照、素材筛选和详情代码及离线测试
- [x] 手足专项复核及人工结果保护代码及离线测试
- [x] 结构化 API、菜单分离、全站 UI 静态扫描及 CI 门禁代码
- [x] 基于 c02bba2 的全量回归证据
- [x] 最新 UI 修复后的 CI
- [ ] 本地浏览器、真实采集及视觉模型验收
- [ ] 用户批准发布及规格最终收敛

## R01 交接规格映射任务（nail-media-sdd-handover releases/R01-v031-acceptance）
- [x] R01-T01 环境与备份：停止写入前置检查、备份数据库/配置/素材、SHA与版本、隔离副本、恢复演练（证据 `evidence/r01/backup-manifest.txt`、`evidence/r01/env.json`）
- [x] R01-T02 全量基线：pytest 286、SDD validator、UI validator --strict、前端构建、API/SQLite 结构快照（证据 `evidence/r01/`）
- [x] R01-T03 采集与素材 UAT（L01–L08）：PASS（证据 `evidence/r01/uat-l01-l18.md`）
- [x] R01-T04 复核 UAT（L09–L13、L14–L18 及 PR6 专项）：PASS
- [x] R01-T05 缺陷收敛：登记 DEF-01（批准推迟 R02）、OB-01..03（提示级）、INCIDENT-R01-01（关闭）；无阻断缺陷（见 `r01-defects.md`）
- [x] R01-T06 全量回归：pytest 286 passed / validator errors 0 / UI findings 0 / 构建通过（`evidence/r01/t06-regression.md`）；阶段验收待用户批准
- [ ] R01-T06 阶段验收：全量回归 + 风险签字 + 用户批准

任务依赖：T01→T02→(T03‖T04)→T05→T06；映射与兼容性分析见 `r01-compatibility.md`。
