"""V3 专项识别输出契约（甲型/甲长）。

与 `skills/nail-image-recognition/schemas/output.schema.json` 保持一致；
`TagsV2` 仍是全字段展示投影，本契约只承载甲型甲长专项结果。
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SHAPES = ("短圆甲", "圆甲", "杏仁甲", "方甲", "方圆甲", "尖甲", "棺材甲", "未知")
LENGTHS = ("短甲", "中长甲", "长甲", "未知")

# 审核原因码（稳定字符串，前后端共用；模型只能从这些码中选择）
SINGLE_NAIL = "SINGLE_NAIL"
MIXED = "MIXED"
SHAPE_UNCERTAIN = "SHAPE_UNCERTAIN"
LENGTH_UNCERTAIN = "LENGTH_UNCERTAIN"
MEASUREMENT_UNAVAILABLE = "MEASUREMENT_UNAVAILABLE"
NON_FINISHED = "NON_FINISHED"
REASON_CODES = (SINGLE_NAIL, MIXED, SHAPE_UNCERTAIN, LENGTH_UNCERTAIN,
                MEASUREMENT_UNAVAILABLE, NON_FINISHED)


class RecognitionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", title="NailRecognitionOutput")

    nail_shape: Literal[SHAPES]
    nail_length: Literal[LENGTHS]
    shape_evidence: str = Field(default="", max_length=500)
    length_evidence: str = Field(default="", max_length=500)
    ratio: float | None = Field(default=None, ge=0)
    visible_nails: int = Field(default=0, ge=0, le=20)
    measurement_status: Literal["measured", "unavailable"] = "unavailable"
    review_reasons: list[Literal[REASON_CODES]] = Field(default_factory=list, max_length=10)

    def normalized(self):
        """去重审核原因并按字典序稳定排序，便于快照比对。"""
        data = self.model_dump()
        data["review_reasons"] = sorted(set(data["review_reasons"]))
        return data


class RecognitionRun(BaseModel):
    """一次推理的运行记录（append-only，对应 recognition_runs 表）。"""

    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(min_length=1, max_length=64)
    image_sha: str = Field(pattern=r"^[a-f0-9]{64}$")
    model: str = Field(min_length=1, max_length=100)
    strategy_version: str = Field(min_length=1, max_length=100)
    skill_hash: str = Field(min_length=1, max_length=100)
    status: Literal["success", "review", "failed"]
    output: RecognitionOutput | None = None
    # 审计用：多图降级、比例被覆盖、测量不可及原因等稳定标记（不参与业务判定）
    flags: list[str] = Field(default_factory=list, max_length=10)