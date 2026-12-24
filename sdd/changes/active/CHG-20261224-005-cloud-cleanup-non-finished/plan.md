# Plan — CHG-20261224-005

1. 新增脚本 `scripts/delete_non_finished_from_cloud.py`：
   - `load_local_content_types` 读取本地 catalog 有效内容类型（manual 优先，缺失为 unknown）。
   - `select_non_finished_keys` 过滤云端原图对象，跳过 finished、derivatives、远端未知。
   - 复用 `delete_keys` 受控删除，支持 dry-run、confirm-authorized、limit、重试。
2. 新增测试 `tests/test_delete_non_finished_cloud.py`。
3. 注册规则 COS-BR-007 与变更集，运行局部测试、SDD 校验与 UI 校验。
