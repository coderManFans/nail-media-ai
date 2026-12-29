# archive
状态：DRAFT / 规则已补（部分待验收）
目标范围：授权私有元数据归档，不上传原始素材。
当前实现线索见索引；存在代码不等于验收通过。规则下的测试节点是已验证的执行证据，规则状态随证据更新，未列证据的条款视为未验收。

## 稳定规则
- ARCHIVE-BR-001 归档只发布授权范围内的元数据（`catalog/media.jsonl`），不上传原始素材文件。
  - 证据：`tests/test_archive_merge.py::test_merge_preserves_existing_assets`
- ARCHIVE-BR-002 归档同步必须显式确认权利（`--confirm-authorized-private`），并校验目标仓库、分支与工作区干净；
  任一条不满足即拒绝，不做"尽力而为"的推送。
  - 证据：`tests/test_archive_merge.py::test_merge_observations_and_idempotence`（合并幂等部分）
  - 证据：`tests/test_archive_guard.py`（错误仓库 / 非 main 分支 / 工作区脏 / 嵌套目录 / 未确认权利，
    以及本地 bare 仓库上的真实 stage→commit→push 与幂等）
  - 实现口径：校验集中在 `service/archive/guard.py`，纯读操作；`sync()` 在写 `media.jsonl` 之前
    先判定分支与干净度，避免把自己写脏后误判。
