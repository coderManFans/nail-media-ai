"""V3 入库策略：可选 `tag_pipeline --strategy v3`，只回写甲型/甲长。"""
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from nail_media.model.tag_schema import TagsV2
from nail_media.repository.recognition_runs import RecognitionRuns
from nail_media.service.recognition.ingest import applies, refine
from nail_media.service.recognition.service import RecognitionService
from nail_media.service.tagging import tag_pipeline


def v2_payload(**overrides):
    """用 TagsV2 本身生成合法 V2 输出，避免测试里手写字段漂移。"""
    data = {
        "is_nail_art": True, "image_quality": "high", "colors": ["裸粉色"], "styles": ["纯色"],
        "nail_shape": "未知", "nail_length": "未知", "decorations": [], "finish": ["亮面"],
        "scenes": ["日常"], "seasons": ["夏季"], "description": "手上做了裸粉色美甲",
        "visual_evidence": "可见手指与指甲", "inference_evidence": "甲面为裸粉色，整甲同色",
        "confidence": 0.9, "inference_confidence": 0.8,
        "content_type": "finished", "nail_part": "hand", "design_visibility": "clear",
        "style_evidence": {"纯色": "整甲同色"},
    }
    data.update(overrides)
    result = TagsV2(**data).result()
    # 模型原始输出不含这两个派生键（pipeline 会据此判 need_review）
    return {k: v for k, v in result.items()
            if k not in ("review_reasons", "recommendation_eligible")}


def v3_output(shape="方圆甲", length="中长甲", nails=3):
    """结论明确的识别输出（比例与甲长自洽，证据为轮廓描述）。"""
    return {
        "nail_shape": shape, "nail_length": length,
        "shape_evidence": "甲缘方、两侧圆弧", "length_evidence": "游离缘超过甲床",
        "ratio": 0.35, "measurement_status": "measured",
        "visible_nails": nails, "review_reasons": [],
    }


def v3_unknown():
    """判不出来的输出：未知 + 原因齐全。"""
    return {
        "nail_shape": "未知", "nail_length": "未知",
        "shape_evidence": "", "length_evidence": "",
        "ratio": None, "measurement_status": "unavailable", "visible_nails": 2,
        "review_reasons": ["SHAPE_UNCERTAIN", "LENGTH_UNCERTAIN", "MEASUREMENT_UNAVAILABLE"],
    }


class FakeAnalyzer:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def __call__(self, path, prompt=None, schema=None, model=None, references=()):
        self.calls.append(Path(path).name)
        return dict(self.payload)


def build(tmp_path, *, v2=None, v3=None, status="success"):
    """构造最小书库：1 张图 + 一条 V2 标签。"""
    root = tmp_path / "library"
    (root / "images").mkdir(parents=True)
    content = b"nail-image-bytes"
    sha = hashlib.sha256(content).hexdigest()
    image = root / "images" / (sha + ".jpg")
    image.write_bytes(content)
    db_path = root / "catalog.sqlite3"
    with sqlite3.connect(db_path) as db:
        db.execute("CREATE TABLE crawler_assets(sha256 TEXT PRIMARY KEY,phash TEXT,payload TEXT)")
        db.execute("CREATE TABLE image_tags(image_sha TEXT,model TEXT,version TEXT,status TEXT,payload TEXT,"
                   "updated_at TEXT,PRIMARY KEY(image_sha,model,version))")
        db.execute("CREATE TABLE manual_tags(image_sha TEXT PRIMARY KEY,payload TEXT,updated_at TEXT)")
        db.execute("INSERT INTO crawler_assets VALUES (?,?,?)",
                   (sha, "p", json.dumps({"path": str(image)})))
        db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?,NULL)",
                   (sha, "qwen2.5vl:7b", "v2", status, json.dumps(v2 or v2_payload())))
    return root, db_path, sha, image


def service(db_path, payload):
    return RecognitionService(analyzer=FakeAnalyzer(payload), runs=RecognitionRuns(db_path))


def payload_of(db_path, sha, version="v2"):
    with sqlite3.connect(db_path) as db:
        return json.loads(db.execute(
            "SELECT payload FROM image_tags WHERE image_sha=? AND version=?", (sha, version)).fetchone()[0])


def runs_count(db_path):
    with sqlite3.connect(db_path) as db:
        return db.execute("SELECT COUNT(*) FROM recognition_runs").fetchone()[0]


def test_clear_result_only_rewrites_shape_and_length(tmp_path):
    root, db_path, sha, image = build(tmp_path)
    before = payload_of(db_path, sha)
    outcome = refine(service(db_path, v3_output()), db_path, sha, image, model="qwen2.5vl:7b",
                     content_type="finished", design_visibility="clear")
    assert outcome.applied is True and outcome.reason == "applied"
    after = payload_of(db_path, sha)
    assert (after["nail_shape"], after["nail_length"]) == ("方圆甲", "中长甲")
    changed = {k for k in before if before[k] != after[k]}
    assert changed == {"nail_shape", "nail_length"}, changed
    assert outcome.applied_fields == ["nail_shape", "nail_length"]
    assert runs_count(db_path) == 1


def test_uncertain_result_keeps_tags_and_stays_in_queue(tmp_path):
    root, db_path, sha, image = build(tmp_path)
    before = payload_of(db_path, sha)
    outcome = refine(service(db_path, v3_unknown()), db_path, sha, image, model="qwen2.5vl:7b")
    assert outcome.applied is False and outcome.reason == "all_fields_unknown"
    assert payload_of(db_path, sha) == before
    assert runs_count(db_path) == 1  # 仍然留痕，供队列读取


def test_manual_tags_are_never_overwritten(tmp_path):
    root, db_path, sha, image = build(tmp_path)
    manual = {"nail_shape": "方甲", "nail_length": "短甲"}
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO manual_tags VALUES (?,?,NULL)", (sha, json.dumps(manual)))
    before = payload_of(db_path, sha)
    outcome = refine(service(db_path, v3_output()), db_path, sha, image, model="qwen2.5vl:7b")
    assert outcome.applied is False and outcome.reason == "manual_tags_protected"
    assert payload_of(db_path, sha) == before


@pytest.mark.parametrize("overrides,reason", [
    ({"content_type": "product"}, "not_nail_art"),
    ({"content_type": "unrelated"}, "not_nail_art"),
    ({"nail_part": "unknown"}, "part_not_confident"),
    ({"design_visibility": "partial"}, "design_not_clear"),
])
def test_write_back_is_limited_to_well_defined_assets(overrides, reason):
    tags = {"content_type": "finished", "nail_part": "hand", "design_visibility": "clear"}
    allowed, actual = applies({**tags, **overrides})
    assert allowed is False and actual == reason


def test_partial_result_writes_only_the_field_it_knows(tmp_path):
    """只判出甲型、甲长未知时，甲长保留 V2 原值，不写入「未知」。"""
    root, db_path, sha, image = build(tmp_path)
    with sqlite3.connect(db_path) as db:
        db.execute("UPDATE image_tags SET payload=?",
                   (json.dumps(v2_payload(nail_shape="未知", nail_length="中长甲")),))
    before = payload_of(db_path, sha)
    output = v3_output(length="未知")
    output["ratio"] = None
    output["measurement_status"] = "unavailable"
    output["review_reasons"] = ["LENGTH_UNCERTAIN", "MEASUREMENT_UNAVAILABLE"]
    outcome = refine(service(db_path, output), db_path, sha, image, model="qwen2.5vl:7b")
    assert outcome.applied is True and outcome.applied_fields == ["nail_shape"]
    after = payload_of(db_path, sha)
    assert after["nail_shape"] == "方圆甲"
    assert after["nail_length"] == before["nail_length"] == "中长甲"


def test_process_shots_may_receive_length_but_not_claim_finished_only_rules():
    """过程图允许回写甲长（V2 已判定为美甲过程且清晰），但仍受 `conclusive` 约束。"""
    tags = {"content_type": "process", "nail_part": "hand", "design_visibility": "clear"}
    assert applies(tags) == (True, "ok")


def test_pipeline_v2_strategy_is_byte_identical(tmp_path):
    """默认策略不得产生任何 V3 数据。"""
    root, db_path, sha, image = build(tmp_path)

    def analyzer(path, model):
        return v2_payload()

    tag_pipeline.run(root, limit=5, analyzer=analyzer)
    with sqlite3.connect(db_path) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "recognition_runs" not in tables
    assert payload_of(db_path, sha)["nail_shape"] == "未知"


def test_pipeline_v3_strategy_applies_clear_result(tmp_path):
    root, db_path, sha, image = build(tmp_path)
    with sqlite3.connect(db_path) as db:  # 清空，让 pipeline 自己打 V2 标签
        db.execute("DELETE FROM image_tags")

    def analyzer(path, model):
        return v2_payload()

    report = tag_pipeline.run(root, limit=5, analyzer=analyzer, strategy="v3",
                              recognition_service=service(db_path, v3_output()))
    assert report["success"] == 1
    assert report["v3"]["runs"] == 1 and report["v3"]["applied"] == 1
    assert report["v3"]["fields"] == {"nail_shape": 1, "nail_length": 1}
    assert payload_of(db_path, sha)["nail_length"] == "中长甲"


def test_pipeline_v3_failure_does_not_break_v2_tagging(tmp_path):
    root, db_path, sha, image = build(tmp_path)
    with sqlite3.connect(db_path) as db:
        db.execute("DELETE FROM image_tags")

    class Boom:
        def __call__(self, *args, **kwargs):
            raise RuntimeError("model offline")

    def analyzer(path, model):
        return v2_payload()

    report = tag_pipeline.run(root, limit=5, analyzer=analyzer, strategy="v3",
                              recognition_service=RecognitionService(analyzer=Boom(), runs=RecognitionRuns(db_path)))
    assert report["success"] == 1                      # V2 结果照常写入
    assert report["v3"]["applied"] == 0
    assert report["v3"]["review"] == 1                 # 失败也进队列
    assert payload_of(db_path, sha)["nail_shape"] == "未知"   # V3 不回写
    assert runs_count(db_path) == 1                    # 失败留痕


def test_pipeline_rejects_unknown_strategy(tmp_path):
    root, _, _, _ = build(tmp_path)
    with pytest.raises(ValueError):
        tag_pipeline.run(root, limit=1, strategy="v4")


def test_v3_enums_come_from_the_v2_model(tmp_path):
    """回写值域必须与 V2 枚举一致，防止两套常量漂移（REC-BR-002）。"""
    from nail_media.model.recognition_schema import LENGTHS, SHAPES
    from nail_media.service.recognition.ingest import LENGTH_ENUM, SHAPE_ENUM

    assert SHAPE_ENUM == set(SHAPES)
    assert LENGTH_ENUM == set(LENGTHS)
    from nail_media.service.recognition.ingest import write_back
    root, db_path, sha, _ = build(tmp_path)
    with sqlite3.connect(db_path) as db:
        with pytest.raises(ValueError):
            write_back(db, sha, "qwen2.5vl:7b", {"nail_shape": "鱼尾甲"})
        with pytest.raises(ValueError):
            write_back(db, sha, "qwen2.5vl:7b", {"colors": ["裸粉色"]})