"""识别结果校验（独立业务工具，不依赖 Skill 生命周期）。

只做确定性检查：契约、未知/证据一致性、可测量性、轮廓证据与长度一致性。
不推断真实概率，不使用模型自评置信度。
"""
from nail_media.model.recognition_schema import (
    LENGTH_UNCERTAIN,
    MIXED,
    MEASUREMENT_UNAVAILABLE,
    SHAPE_UNCERTAIN,
    SINGLE_NAIL,
)

CONTOUR_CUES = ("前缘", "角", "侧边", "末端", "轮廓", "收窄", "平直", "圆弧", "甲缘", "游离缘")

# 阈值唯一来源在 geometry（N05）；此处仅复用，避免两处口径漂移。
from nail_media.tool.vision.geometry import expected_length  # noqa: E402,F401


def validate(output, *, content_type=None, design_visibility=None):
    """返回稳定排序的问题码列表；空列表表示可入库为候选。"""
    issues = set()
    data = output.model_dump() if hasattr(output, "model_dump") else dict(output)

    shape = data.get("nail_shape")
    length = data.get("nail_length")
    visible = data.get("visible_nails", 0)
    ratio = data.get("ratio")
    status = data.get("measurement_status")
    reasons = set(data.get("review_reasons") or [])
    shape_evidence = (data.get("shape_evidence") or "").strip()
    length_evidence = (data.get("length_evidence") or "").strip()

    # REC-BR-001：非清晰成品不得输出类别
    if content_type is not None and content_type != "finished":
        if shape != "未知" or length != "未知":
            issues.add("NON_FINISHED_HAS_CLASS")
    if design_visibility is not None and design_visibility != "clear":
        if shape != "未知" or length != "未知":
            issues.add("NOT_CLEAR_HAS_CLASS")

    # REC-BR-003：可见指甲数量与证据要求
    if visible == 0 and (shape != "未知" or length != "未知"):
        issues.add("NO_VISIBLE_NAIL")
    if content_type == "finished" and visible == 0:
        issues.add("FINISHED_WITHOUT_VISIBLE_NAIL")
    if visible == 0 and SINGLE_NAIL in reasons:
        issues.add("SINGLE_NAIL_WITH_ZERO_VISIBLE")
    if visible == 1 and shape != "未知" and SINGLE_NAIL not in reasons:
        issues.add("SINGLE_NAIL_NOT_MARKED")
    if visible > 1 and MIXED in reasons and shape != "未知":
        issues.add("MIXED_WITH_SINGLE_CLASS")

    # REC-BR-002：甲型证据必须是轮廓，不得用颜色/款式/装饰
    if shape != "未知":
        if not shape_evidence:
            issues.add("MISSING_SHAPE_EVIDENCE")
        elif not any(cue in shape_evidence for cue in CONTOUR_CUES):
            issues.add("SHAPE_EVIDENCE_NOT_CONTOUR")

    # 甲长证据与可测量性
    if length != "未知" and not length_evidence:
        issues.add("MISSING_LENGTH_EVIDENCE")
    if (ratio is None) != (status == "unavailable"):
        issues.add("MEASUREMENT_CONFLICT")
    if ratio is not None:
        expected = expected_length(ratio)
        if length != "未知" and expected and expected != length:
            issues.add("LENGTH_RATIO_MISMATCH")

    # 未知必须给出可解释的审核原因
    if shape == "未知" and not (reasons & {SHAPE_UNCERTAIN, "NON_FINISHED", "NO_VISIBLE_NAIL"}):
        issues.add("UNKNOWN_SHAPE_WITHOUT_REASON")
    if length == "未知" and not (reasons & {LENGTH_UNCERTAIN, MEASUREMENT_UNAVAILABLE, "NON_FINISHED"}):
        issues.add("UNKNOWN_LENGTH_WITHOUT_REASON")
    if status == "unavailable" and MEASUREMENT_UNAVAILABLE not in reasons:
        issues.add("MEASUREMENT_REASON_MISSING")

    return sorted(issues)