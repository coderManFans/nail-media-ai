# recommendation
状态：DRAFT / 规则已补（部分待验收）
目标范围：基于合格标签的可解释推荐。
当前实现线索见索引；存在代码不等于验收通过。规则下的测试节点是已验证的执行证据，规则状态随证据更新，未列证据的条款视为未验收。

## 稳定规则
- RECO-BR-001 只有满足 `recommendation_eligible`（美甲成品、设计清晰、无需复核）的标签才产生推荐；
  不合格标签返回空推荐，不做"聊胜于无"的填充。
  - 证据：`tests/test_review_recommendation.py::test_recommendation`
- RECO-BR-002 推荐结果按规则版本与标签版本存储，便于重算追溯；人工标签变更时同步刷新。
  - 证据：`tests/test_review_recommendation.py::test_review_selection`
