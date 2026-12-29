"""低风险自动回写：高置信且证据自洽才纠正原始部位，人工标签永不覆盖。"""
import json
import sqlite3

from nail_media.model.tag_schema import resolve_part
from nail_media.service.tagging.part_autocorrect import apply
from test_nail_part_consistency import sample


def build(root, *, candidate_part="hand", confidence=0.9, original="foot",
          description="", with_manual=False, state="review"):
    images = root / "images"
    images.mkdir(exist_ok=True)
    sha = "a" * 64
    (images / (sha + ".jpg")).write_bytes(b"x")
    tagged = sample(nail_part=original, description=description).result()
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets(sha256 TEXT,payload TEXT)")
        db.execute("CREATE TABLE image_tags(image_sha TEXT,model TEXT,version TEXT,status TEXT,payload TEXT,updated_at TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(image_sha,model,version))")
        db.execute("CREATE TABLE manual_tags(image_sha TEXT PRIMARY KEY,payload TEXT)")
        db.execute("CREATE TABLE nail_part_candidates(image_sha TEXT,source_model TEXT,review_model TEXT,source_payload TEXT,state TEXT,payload TEXT,updated_at TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(image_sha,source_model,review_model))")
        db.execute("CREATE TABLE nail_part_history(id INTEGER PRIMARY KEY,image_sha TEXT,source_model TEXT,review_model TEXT,source_payload TEXT,state TEXT,payload TEXT,updated_at TEXT DEFAULT CURRENT_TIMESTAMP)")
        db.execute("INSERT INTO crawler_assets VALUES (?,?)", (sha, json.dumps({"path": str(images / (sha + '.jpg'))})))
        db.execute("INSERT INTO image_tags(image_sha,model,version,status,payload) VALUES (?,?,?,?,?)", (sha, "qwen2.5vl:7b", "v2", "review", json.dumps(tagged)))
        db.execute("INSERT INTO nail_part_candidates(image_sha,source_model,review_model,source_payload,state,payload) VALUES (?,?,?,?,?,?)",
                   (sha, "qwen2.5vl:7b", "qwen2.5vl:7b", json.dumps(tagged), state,
                    json.dumps({"nail_part": candidate_part, "confidence": confidence,
                                "evidence": "手指清晰可见", "original_part": original})))
        if with_manual:
            db.execute("INSERT INTO manual_tags VALUES (?,?)", (sha, json.dumps({"nail_part": "foot"})))
    return sha


def stored(root, sha):
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        return json.loads(db.execute("SELECT payload FROM image_tags WHERE image_sha=?", (sha,)).fetchone()[0])


def test_high_confidence_conflict_is_written_back(tmp_path):
    sha = build(tmp_path)
    report = apply(tmp_path, min_confidence=0.8)
    assert report["applied"] == 1
    payload = stored(tmp_path, sha)
    assert payload["nail_part"] == "hand"
    assert payload["nail_part_original"] == "foot"
    assert payload["nail_part_source"] == "part_review_autocorrect"
    assert payload["nail_part_original"] == "foot"
    with sqlite3.connect(tmp_path / "catalog.sqlite3") as db:
        assert db.execute("SELECT COUNT(*) FROM nail_part_history WHERE state='autocorrected'").fetchone()[0] == 1


def test_low_confidence_is_skipped(tmp_path):
    build(tmp_path, confidence=0.79)
    report = apply(tmp_path, min_confidence=0.8)
    assert report["applied"] == 0 and report["skipped_low_confidence"] == 1


def test_manual_tag_is_never_overwritten(tmp_path):
    build(tmp_path, with_manual=True)
    report = apply(tmp_path)
    assert report["applied"] == 0 and report["skipped_manual"] == 1


def test_candidate_contradicted_by_description_is_skipped(tmp_path):
    # 原标签 foot，候选也用 foot，但描述写"两只手"：候选本身不可信，不许写回
    build(tmp_path, candidate_part="foot", original="foot")
    report = apply(tmp_path)
    assert report["applied"] == 0


def test_candidate_contradicting_primary_evidence_is_skipped(tmp_path):
    build(tmp_path, candidate_part="foot", original="hand", description="两只手展示美甲", confidence=0.95)
    report = apply(tmp_path)
    assert report["applied"] == 0 and report["skipped_contradicted"] == 1


def test_unknown_candidate_is_not_applied(tmp_path):
    build(tmp_path, candidate_part="unknown")
    report = apply(tmp_path)
    assert report["applied"] == 0 and report["skipped_not_applicable"] == 1


def test_resolve_part_promotes_single_finger_and_foot():
    assert resolve_part("unknown", "一只手指的特写，法式美甲") == ("hand", True)
    assert resolve_part("foot", "手指与手掌清晰可见") == ("hand", True)
    assert resolve_part("hand", "可见脚趾与脚跟") == ("foot", True)
    assert resolve_part("foot", "未见手指，脚趾清晰") == ("foot", False)
    assert resolve_part("both", "手与脚同时出现") == ("both", False)