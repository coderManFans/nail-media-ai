"""部位判定规则回归：提示词必须先讲解剖结构，重打标不得覆盖人工标签。"""
import hashlib
import json
import sqlite3

from nail_media.model.tag_schema import TagsV2
from nail_media.service.tagging.tag_pipeline import run as retag
from nail_media.tool.llm.ollama_client import PART_RULES
from test_nail_part_consistency import sample


def test_prompt_states_anatomy_first_rules():
    assert "nail_part 判定顺序" in PART_RULES
    for cue in ("手指", "手掌", "指关节", "手腕", "脚趾", "脚掌", "脚跟"):
        assert cue in PART_RULES, cue
    assert "禁止仅凭甲型、颜色、款式、装饰、光泽或常见习惯默认 foot" in PART_RULES
    assert "不得照抄本段规则文字" in PART_RULES


def test_analyze_prompt_places_part_rules_before_knowledge(monkeypatch):
    from nail_media.tool.llm import ollama_client

    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": sample(nail_part="hand", description="手指展示美甲").model_dump_json()}}

    class FakeClient:
        def post(self, url, json=None):
            captured["body"] = json
            return FakeResponse()

    image = __import__("pathlib").Path("/tmp/_prompt_probe.jpg")
    from PIL import Image
    Image.new("RGB", (8, 8), "white").save(image)
    try:
        ollama_client.analyze(image, client=FakeClient())
    finally:
        image.unlink(missing_ok=True)
    content = captured["body"]["messages"][0]["content"]
    assert content.index("nail_part 判定顺序") < content.index("专业判断标准")


def test_retag_force_updates_tags_and_keeps_manual_tags(tmp_path):
    images = tmp_path / "images"
    images.mkdir()
    data = b"asset"
    sha = hashlib.sha256(data).hexdigest()
    (images / (sha + ".jpg")).write_bytes(data)
    with sqlite3.connect(tmp_path / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets(sha256 TEXT,payload TEXT)")
        db.execute("CREATE TABLE image_tags(image_sha TEXT,model TEXT,version TEXT,status TEXT,payload TEXT,PRIMARY KEY(image_sha,model,version))")
        db.execute("CREATE TABLE manual_tags(image_sha TEXT PRIMARY KEY,payload TEXT)")
        db.execute("INSERT INTO crawler_assets VALUES (?,?)", (sha, json.dumps({"path": str(images / (sha + '.jpg'))})))
        db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?)",
                   (sha, "qwen2.5vl:7b", "v2", "success",
                    json.dumps(sample(nail_part="foot", description="脚趾展示美甲").result())))
        db.execute("INSERT INTO manual_tags VALUES (?,?)", (sha, json.dumps({"nail_part": "hand"})))

    calls = []

    def analyzer(path, model):
        calls.append(path)
        return sample(nail_part="hand", description="手指展示美甲").model_dump()

    assert retag(tmp_path, analyzer=analyzer, limit=5)["processed"] == 0  # 已有标签不重跑
    report = retag(tmp_path, analyzer=analyzer, limit=5, force=True)
    assert report["processed"] == 1 and len(calls) == 1
    with sqlite3.connect(tmp_path / "catalog.sqlite3") as db:
        assert json.loads(db.execute("SELECT payload FROM image_tags").fetchone()[0])["nail_part"] == "hand"
        assert json.loads(db.execute("SELECT payload FROM manual_tags").fetchone()[0]) == {"nail_part": "hand"}


def test_conflict_correction_is_visible_in_review_reasons():
    result = sample(nail_part="foot", description="一只手的美甲成品").result()
    assert result["nail_part"] == "hand"
    assert result["nail_part_original"] == "foot"
    assert "nail_part_evidence_conflict" in result["review_reasons"]
    assert result["need_review"] and not result["recommendation_eligible"]
    assert TagsV2.model_fields["nail_part"].annotation is not None