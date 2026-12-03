# CHG-20261203-001 SDD目录集中化
状态：待验证及合并。基线 d209c95；治理版本 1.0.0。
范围：迁移 .sdd、governance、specs、changes 到 sdd/，更新入口及索引。保留规则ID、历史基线和业务代码。
验收：旧目录不存在，索引引用均存在，根目录 AGENTS.md 保留，Python CI 通过。前端未修改。验证结果待 CI。
