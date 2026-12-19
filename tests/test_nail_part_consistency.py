from nail_media.model.tag_schema import TagsV2

def sample(**changes):
    return TagsV2.model_validate(dict(is_nail_art=True,image_quality="high",colors=["粉色"],styles=[],nail_shape="圆甲",nail_length="短甲",decorations=[],finish=[],scenes=[],seasons=[],visual_evidence="",inference_evidence="",description="两只手展示美甲",confidence=1.0,inference_confidence=0.0,content_type="finished",nail_part="foot",design_visibility="clear",style_evidence={}) | changes)

def test_conflicting_part_requires_review_even_at_full_confidence():
    result=sample().result()
    assert result["need_review"]
    assert not result["recommendation_eligible"]
    assert "nail_part_evidence_conflict" in result["review_reasons"]
    assert result["nail_part"]=="foot"

def test_consistent_hand_not_flagged():
    assert "nail_part_evidence_conflict" not in sample(nail_part="hand").result()["review_reasons"]

def test_unknown_requires_review():
    assert "nail_part_unknown" in sample(nail_part="unknown").result()["review_reasons"]


def test_finger_evidence_conflict():
    from nail_media.model.tag_schema import part_evidence_conflict
    assert part_evidence_conflict("foot","多只手指展示美甲")
    assert part_evidence_conflict("hand","可见脚趾")
    assert not part_evidence_conflict("foot","未见手指，脚趾清晰")
    assert not part_evidence_conflict("hand","fingers visible")
