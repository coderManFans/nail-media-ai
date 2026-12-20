# video-processing
状态：DRAFT / 规则已补（部分待验收）
目标范围：视频校验、抽帧、质量过滤。
当前实现线索见索引；存在代码不等于验收通过。规则下的测试节点是已验证的执行证据，规则状态随证据更新，未列证据的条款视为未验收。

## 稳定规则
- VIDEO-BR-001 视频只接受受支持的容器格式，且来源必须属于该平台的合法域名；不匹配即拒绝。
  - 证据：`tests/test_video_assets.py::test_rejects_wrong_platform_and_unsupported_file`
- VIDEO-BR-002 视频入库按 SHA256 去重，重复来源只追加来源记录，不重复占空间。
  - 证据：`tests/test_video_assets.py::test_import_deduplicates_and_exports`
- VIDEO-BR-003 抽帧必须幂等且可恢复：已抽过的视频跳过，失败可单独重跑，抽出的帧按普通图片进入打标。
  - 证据：`tests/test_video_frames.py::test_frames_filter_and_resume`
