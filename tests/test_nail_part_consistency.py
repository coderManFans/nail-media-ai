from nail_media.model.tag_schema import TagsV2

def sample(**changes):
    return TagsV2.model_validate(dict(is_nail_art=True,image_quality="high",colors=["粉色"],styles=[],nail_shape="圆甲",nail_length="短甲",decorations=[],finish=[],scenes=[],seasons=[],visual_evidence="",inference_evidence="",description="",confidence=1.0,inference_confidence=0.0,content_type="finished",nail_part="foot",design_visibility="clear",style_evidence={}) | changes)

def test_conflicting_part_is_corrected_by_evidence():
    # 证据（两只手）与结论（foot）矛盾：按解剖证据纠正为 hand，并保留原值与复核原因
    result=sample(description="两只手展示美甲").result()
    assert result["need_review"]
    assert not result["recommendation_eligible"]
    assert "nail_part_evidence_conflict" in result["review_reasons"]
    assert result["nail_part"]=="hand"
    assert result["nail_part_original"]=="foot"
    assert result["nail_part_source"]=="evidence_correction"


def test_single_finger_closeup_is_promoted_to_hand():
    # 单指特写（看不到手掌）也判手部：手部素材远多于足部
    result=sample(nail_part="unknown",description="一只手指的特写，指甲上有法式设计").result()
    assert result["nail_part"]=="hand"
    assert result["nail_part_source"]=="evidence_correction"


def test_no_cue_keeps_model_unknown():
    result=sample(nail_part="unknown",description="一张甲片产品图").result()
    assert result["nail_part"]=="unknown"
    assert "nail_part_unknown" in result["review_reasons"]

def test_consistent_hand_not_flagged():
    result=sample(nail_part="hand",description="手指展示美甲").result()
    assert "nail_part_evidence_conflict" not in result["review_reasons"]
    assert result["nail_part"]=="hand"


def test_consistent_foot_not_flagged():
    result=sample(nail_part="foot",description="脚趾展示美甲").result()
    assert "nail_part_evidence_conflict" not in result["review_reasons"]
    assert result["nail_part"]=="foot"

def test_unknown_requires_review():
    assert "nail_part_unknown" in sample(nail_part="unknown").result()["review_reasons"]


def test_finger_evidence_conflict():
    from nail_media.model.tag_schema import part_evidence_conflict
    assert part_evidence_conflict("foot","多只手指展示美甲")
    assert part_evidence_conflict("hand","可见脚趾")
    assert not part_evidence_conflict("foot","未见手指，脚趾清晰")
    assert not part_evidence_conflict("hand","fingers visible")
