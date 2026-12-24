# 任务

- [x] T01 主提示词强化 + schema 顺序调整 + 二次复核 `verify_process`
- [x] T02 标签规则纠偏 `process_cues`/`apply_content_correction` + 复核异常进入 review
- [x] T03 打标链路接入二次复核与 OCR 纠偏；新增 `shas` 过滤与 `--sha`
- [x] T04 上传清单只有 finished 成品（`qualify_image`）
- [x] T05 云端作品清单发布过滤非 finished（`load_finished_shas`/`filter_finished_works`/`publish_works.py`）
- [x] T06 测试与回归；两个真实误判样本定向重打标为 process
- [ ] T07 真实 COS 重新发布作品清单（需负责人显式授权，未执行）
