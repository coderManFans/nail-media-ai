# asset-management
状态：DRAFT / 规则已补（部分待验收）
目标范围：素材身份、来源及持久化；保留已入库素材。
当前实现线索见索引；存在代码不等于验收通过。规则下的测试节点是已验证的执行证据，规则状态随证据更新，未列证据的条款视为未验收。

## 稳定规则
- ASSET-BR-001 按执行批次关联新增及重复素材，保存关键词快照和采集时间；历史未知不伪造。
  - 证据：`tests/test_v031_extended.py::test_baidu_duplicate_provenance`、
    `tests/test_collection_links.py::test_import_records_source_url_per_asset`
- ASSET-BR-002 列表分页与过滤参数必须校验；非法参数返回 422，不得静默忽略。
  - 证据：`tests/test_pagination.py::test_json_rejects_invalid`、
    `tests/test_v031_extended.py::test_invalid_asset_parameters`
- ASSET-BR-003 已入库素材不因重复采集、归档合并或加工失败被删除；重复只增加观测记录。
  - 证据：`tests/test_archive_merge.py::test_merge_preserves_existing_assets`、
    `tests/test_processing_resume_assets.py::test_failed_processing_keeps_collected_assets`
- ASSET-BR-004 素材状态由标签与人工标签共同决定：人工标签优先，聚类代表图标签可被继承但必须标注为继承。
  - 证据：`tests/test_tag_inheritance.py`、`tests/test_v031_extended.py::test_manual_status_filter`
