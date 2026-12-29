# 美甲素材加工 SDD · 第一、二期
状态：PROPOSED，未实现、未验收。基于 nail-media-ai-20261223-123739.zip，非 Git HEAD；导入后核对实际 commit。历史 ChatGPT 链接全文未取得，范围以本轮确认方案为准。
## 使用
将本包作为规格补丁合入项目根目录，先阅读 CODING_AGENT.md；不要覆盖现有索引、治理、配置或已发布清单。两期独立分支，第一期验收及批准后才开始第二期。所有路径相对于项目根。数据库脚本为候选迁移，禁止直接对生产库执行。模型安装脚本默认仅探测，显式选择安装才联网。
## 阅读顺序
1. CODING_AGENT.md、docs/source-review.md、docs/architecture.md
2. 第一期 requirements / plan / tasks / acceptance / migration / contracts
3. 第二期对应文档、skills、模型验证脚本
4. docs/frontend.md、docs/publication.md、docs/testing.md
