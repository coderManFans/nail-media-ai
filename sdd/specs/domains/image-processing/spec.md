# image-processing
状态：DRAFT / 规则已补（部分待验收）
目标范围：质量校验、精确去重、相似聚类；不自动删除聚类成员。
当前实现线索见索引；存在代码不等于验收通过。规则下的测试节点是已验证的执行证据，规则状态随证据更新，未列证据的条款视为未验收。

## 稳定规则
- IMG-BR-001 图片入库前必须通过质量校验：格式只接受 JPEG/PNG/WEBP，单边 ≥200px，总像素 ≤2500 万，
  文件 ≤20MB；不满足即拒绝并记录原因。
  - 证据：`tests/test_image_processing.py::test_image`
- IMG-BR-002 精确去重以 SHA256 为准；同一张图只入库一次，重复采集只追加观测记录。
  - 证据：`tests/test_icrawler_engine.py::test_ingestion`、
    `tests/test_mediacrawler_import.py`
- IMG-BR-003 相似聚类只做分组，不删除任何成员，也不改写标签；聚类代表图用于打标以控制成本。
  - 证据：`tests/test_image_cluster.py::test_color_guard_and_resize`、
    `tests/test_postprocess_drain.py::test_clusters_are_a_prerequisite_of_tagging`
