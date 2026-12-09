# 专项复核整改
- 批量人工指定部位复用单张确认接口，逐条提交并反馈部分失败；保留原始标签与候选审计。
- 全字段模式独立调用专项识别，部位分歧或证据冲突时禁止直接采用候选，允许人工纠正。
- 强制批量按历史尝试次数升序、SHA稳定排序，避免固定前N张饥饿。
- UI-010至013：隐藏置信度编辑项，专项诊断只读。
- 验收：单张与批量使用相同图片处理逻辑；真实模型准确率和浏览器交互需本地验证。


## 恢复检查点
- CI #363（811cadb70849cfb3c9ab3bd240ea37fcf37b0483）：282 passed, 1 failed；前端通过。https://github.com/coderManFans/nail-media-ai/actions/runs/48215261008
- 原全字段测试未注入新增专项分析器，意外调用真实 Ollama；补充独立 mock，保留原断言，并新增单张/批量一致性及分歧测试。新提交 CI 待验证；继续核实批量人工确认、公平调度及 UI 验收，之后才可合并。

- CI #365（d8bd839c5b87aff0421b533a3e0d1e0f437ee169）全量通过：https://github.com/coderManFans/nail-media-ai/actions/runs/48230492454 。新增公平调度验收：三素材、limit=1、六轮强制处理，首次模拟失败也计入尝试次数；每张两次、历史保留、原始标签不变。测试节点 tests/test_nail_part_review.py::test_forced_batch_rotates_even_after_failed_attempt；新提交 CI 待验证，随后核实 UI 和合并门禁。

- 2026-12-09：验收手册更新提交 `9401c4e7ec6c86319118fb26140954eed8b4876e`，Python CI #371 completed/success：https://github.com/coderManFans/nail-media-ai/actions/runs/48304401589 。PR #6 开放、可合并，但浏览器交互验收 NOT_RUN；连续复查未获得新证据。不得以静态检查代替浏览器验收，不得降低门禁。恢复：按 local-acceptance.md 在隔离模拟或既有素材环境执行必要验收并记录截图、日志及 SHA；重新核实最新 HEAD 全量 CI、开放审查及发布门禁，再按授权合并并验证 main push CI。真实采集禁止，本地模型准确率未验证。本检查点提交自身 CI 尚待核实。
