# Requirements — CHG-20261224-006

1. 图片文字（OCR）、描述或视觉依据出现教程/步骤字幕线索（教程、速通、划重点、手把手、教你、教学、步骤、第X步）时，自动把 finished 纠偏为 process。
2. 纠偏保留 `content_type_original=finished`、`content_type_source=evidence_correction`、复核原因与 OCR 只读字段，不提升推荐资格。
3. 对本地素材库全量重跑打标（含过程复核、OCR、人脸检测）；人工标签保持优先、不被覆盖。
