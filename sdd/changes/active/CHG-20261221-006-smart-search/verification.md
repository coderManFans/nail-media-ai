# 验证证据

状态：PASS（工程验证已执行，2026-12-21）

## 工程验证（已执行）
| 命令 | 结果 |
|---|---|
| `.venv/bin/python -m pytest tests/test_miniapp_smart_search.py -q` | 6 passed（node 真跑纯函数 + 首页静态契约） |
| `.venv/bin/python -m pytest -q`（全量） | 724 passed, 3 warnings |
| `.venv/bin/python -m pytest --collect-only -q > /tmp/sdd-nodes-006.txt` | 726 节点 |
| `python sdd/scripts/validate.py --collected /tmp/sdd-nodes-006.txt` | errors 0 |
| `cd frontend && npm run build` | 成功（2.72s） |
| `node --check utils/search.js && node --check pages/index/index.js`（小程序） | 语法通过 |
| node 真跑分词 | 「最新款猫眼美甲」→[猫眼]；「美甲」→[]（停用词）；「温柔显白的猫眼」→[猫眼,显白,温柔] |
| node 真跑真实云端 331 条检索 | 「猫眼美甲」109 款（碎钻猫眼排前）；「显白」19 款；「法式」46 款；「最新款猫眼美甲」109 款（与"猫眼美甲"一致，通用词被正确忽略）；无意义词返回全部 331 且 _score=0 |

## 真机验证（未执行）
- 无真机环境；搜索行为由 node 真跑纯函数测试 + 首页静态契约守护。
- 搜索结果数量多寡取决于作品库实际标签分布（如 catalog 中猫眼类作品多），属数据特征非算法缺陷。

## 说明
- 规则 SRCH-BR-001..004 状态 pending_verification（工程验证通过，真机体验未验收）。
- 工作台提交在独立分支 feat/cos-upload，未合并；小程序提交到 Gitee。
- 检索为纯本地实现，不依赖网络/合法域名，离线可用；随云端动态清单自动覆盖新作品/下架作品。
