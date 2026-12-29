"""图片文字（打标时识别）：schema 规范化、提示词约束、链路透传。"""
import json
import sqlite3

from PIL import Image
from pydantic import ValidationError

from nail_media.model.tag_schema import TagsV2, normalize_text
from nail_media.service.tagging import tag_pipeline
from nail_media.tool.llm import ollama_client


def valid(**over):
    base = dict(is_nail_art=False, image_quality="unknown", colors=[], styles=[],
                nail_shape="未知", nail_length="未知", decorations=[], finish=[],
                scenes=[], seasons=[], visual_evidence="", inference_evidence="",
                description="", confidence=0.5, inference_confidence=0.0,
                content_type="unknown", nail_part="unknown", design_visibility="unknown",
                style_evidence={}, text="")
    return {**base, **over}


def test_text_defaults_to_empty_for_old_payloads():
    data = valid()
    data.pop("text")
    assert TagsV2.model_validate(data).result()["text"] == ""


def test_text_is_normalised_and_single_line():
    data = valid(text="  新年美甲\n\n#圣诞  \u200b水印 ")
    assert TagsV2.model_validate(data).result()["text"] == "新年美甲 #圣诞 水印"


def test_text_is_truncated_to_the_limit():
    result = TagsV2.model_validate(valid(text="美" * 500)).result()
    assert len(result["text"]) == 300


def test_text_never_becomes_null():
    assert normalize_text(None) == ""
    assert TagsV2.model_validate(valid(text="")).result()["text"] == ""


def test_model_prompt_does_not_ask_for_text():
    """文字改由本地 OCR 负责：不要让视觉模型"顺便猜字"，那才是幻觉来源。"""
    assert not hasattr(ollama_client, "TEXT_RULES")
    assert "text" not in ollama_client.Tags.model_json_schema().get("required", [])


def test_ocr_backend_reports_unavailable_instead_of_pretending_no_text(monkeypatch):
    from nail_media.tool.vision import ocr
    monkeypatch.setattr(ocr, "_modules", lambda: None)
    monkeypatch.setenv("NAIL_MEDIA_OCR_PROVIDER", "unavailable")
    outcome = ocr.recognize("/tmp/does-not-matter.png")
    assert outcome == {"text": "", "lines": [], "backend": "unavailable"}
    assert ocr.available() is False


def test_ocr_reads_chinese_text_from_a_real_image(tmp_path):
    """走真实 Vision 框架识别一张画了中文的图（macOS 才有）。"""
    from nail_media.tool.vision import ocr
    if not ocr.available():
        return
    from pathlib import Path
    from PIL import ImageDraw, ImageFont
    font_path = Path("/System/Library/Fonts/PingFang.ttc")
    if not font_path.is_file():
        return
    image = tmp_path / "text.png"
    canvas = Image.new("RGB", (900, 300), "white")
    font = ImageFont.truetype(str(font_path), 96)
    ImageDraw.Draw(canvas).text((40, 80), "新年美甲", fill="black", font=font)
    canvas.save(image)
    outcome = ocr.recognize(image)
    assert outcome["backend"] in ocr.AVAILABLE_BACKENDS
    assert "美甲" in outcome["text"] or "新年" in outcome["text"]


def test_tagging_stores_text_in_a_single_model_call(tmp_path):
    """一次 VLM 调用同时拿标签和文字：调用次数必须仍然是每张 1 次。"""
    root = tmp_path
    (root / "images").mkdir()
    Image.new("RGB", (120, 120), "pink").save(root / "images" / "a.jpg")
    from nail_media.model.video_assets import sha256_file
    sha = sha256_file(root / "images" / "a.jpg")
    db = sqlite3.connect(root / "catalog.sqlite3")
    db.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
    db.execute("INSERT INTO crawler_assets VALUES (?,?,?)",
               (sha, "0", json.dumps({"path": str(root / "images" / "a.jpg")})))
    db.commit()
    db.close()
    calls = []

    def analyzer(path, model):
        calls.append(model)
        return valid()

    def recognizer(path):
        return {"text": "新年美甲 #冬季", "lines": ["新年美甲 #冬季"], "backend": "vision"}

    report = tag_pipeline.run(root, limit=5, analyzer=analyzer, ocr_recognizer=recognizer)
    assert len(calls) == 1 and report["processed"] == 1
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        payload = json.loads(db.execute(
            "SELECT payload FROM image_tags WHERE model='qwen2.5vl:7b' AND version='v2'").fetchone()[0])
    assert payload["text"] == "新年美甲 #冬季"
    assert payload["text_source"] == "vision"



def test_ocr_failure_does_not_break_tagging(tmp_path):
    """OCR 挂掉时标签照常保存，但明确标注 text_source=unavailable。"""
    root = tmp_path
    (root / "images").mkdir()
    Image.new("RGB", (120, 120), "pink").save(root / "images" / "a.jpg")
    from nail_media.model.video_assets import sha256_file
    sha = sha256_file(root / "images" / "a.jpg")
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
        db.execute("INSERT INTO crawler_assets VALUES (?,?,?)",
                   (sha, "0", json.dumps({"path": str(root / "images" / "a.jpg")})))

    def boom(path):
        raise RuntimeError("vision crashed")

    report = tag_pipeline.run(root, limit=1, analyzer=lambda p, m: valid(), ocr_recognizer=boom)
    assert report["processed"] == 1 and report["ocr_errors"]
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        payload = json.loads(db.execute("SELECT payload FROM image_tags").fetchone()[0])
    assert payload["text"] == "" and payload["text_source"] == "unavailable"


def _payload(**overrides):
    base = dict(is_nail_art=True, image_quality="high", colors=["粉色"], styles=["猫眼", "渐变"],
                decorations=[], finish=["亮面"], scenes=[], seasons=[], nail_shape="方圆甲",
                nail_length="中长甲", visual_evidence="v", inference_evidence="",
                inference_confidence=0.9, description="d", confidence=0.9,
                content_type="finished", nail_part="hand", design_visibility="clear", text="")
    return {**base, **overrides}


def test_style_evidence_count_does_not_decide_validity():
    """真实事故：模型给第 7 个款式写了依据，整条标签被判校验失败、素材算失败。

    键数不该决定成败——真正生效的款式由 styles（≤6）决定。
    """
    from nail_media.model.tag_schema import TagsV2
    tags = TagsV2(**_payload(style_evidence={f"款式{i}": "依据" for i in range(7)}))
    assert len(tags.style_evidence) == 7


def test_long_style_evidence_is_trimmed_not_rejected():
    from nail_media.model.tag_schema import EVIDENCE_LIMIT, TagsV2
    tags = TagsV2(**_payload(style_evidence={"猫眼": "很长" * 500}))
    assert len(tags.style_evidence["猫眼"]) == EVIDENCE_LIMIT


def test_evidence_is_still_required_for_each_chosen_style():
    from nail_media.model.tag_schema import TagsV2
    reasons = TagsV2(**_payload(style_evidence={"猫眼": "有光带"})).result()["review_reasons"]
    assert "missing_style_evidence:渐变" in reasons
