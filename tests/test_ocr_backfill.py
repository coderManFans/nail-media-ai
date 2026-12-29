"""历史素材补图片文字：只补文字，不动标签。"""
import json
import sqlite3

from PIL import Image

from nail_media.service.tagging import ocr_backfill


def seed(tmp_path, *, payload_extra=None):
    (tmp_path / "images").mkdir()
    Image.new("RGB", (80, 80), "pink").save(tmp_path / "images" / "a.jpg")
    tags = {"colors": ["粉色"], "styles": ["法式"], "description": "一双手",
            "need_review": False, **(payload_extra or {})}
    with sqlite3.connect(tmp_path / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
        db.execute("CREATE TABLE image_tags (image_sha TEXT, model TEXT, version TEXT, status TEXT,"
                   " payload TEXT, updated_at TEXT, PRIMARY KEY(image_sha,model,version))")
        db.execute("INSERT INTO crawler_assets VALUES (?,?,?)",
                   ("a" * 64, "0", json.dumps({"path": str(tmp_path / "images" / "a.jpg")})))
        db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?,CURRENT_TIMESTAMP)",
                   ("a" * 64, "qwen2.5vl:7b", "v2", "success", json.dumps(tags, ensure_ascii=False)))
    return tags


def test_backfill_fills_text_without_touching_tags(tmp_path):
    original = seed(tmp_path)
    report = ocr_backfill.run(tmp_path, recognizer=lambda path: {
        "text": "新年美甲 #圣诞", "lines": ["新年美甲 #圣诞"], "backend": "vision"})
    assert report["filled"] == 1 and report["processed"] == 1
    with sqlite3.connect(tmp_path / "catalog.sqlite3") as db:
        payload = json.loads(db.execute("SELECT payload FROM image_tags").fetchone()[0])
    assert payload["text"] == "新年美甲 #圣诞" and payload["text_source"] == "vision"
    assert payload["colors"] == original["colors"] and payload["styles"] == original["styles"]
    assert payload["description"] == original["description"]


def test_backfill_skips_images_already_done(tmp_path):
    seed(tmp_path, payload_extra={"text": "旧文字", "text_source": "vision"})
    report = ocr_backfill.run(tmp_path, recognizer=lambda path: {"text": "新的"})
    assert report["processed"] == 0 and ocr_backfill.pending(tmp_path) == 0


def test_unavailable_backend_is_not_recorded_as_empty_truth(tmp_path):
    seed(tmp_path)
    report = ocr_backfill.run(tmp_path, recognizer=lambda path: {"text": "", "backend": "unavailable"})
    assert report["unavailable"] == 1
    with sqlite3.connect(tmp_path / "catalog.sqlite3") as db:
        payload = json.loads(db.execute("SELECT payload FROM image_tags").fetchone()[0])
    assert payload["text_source"] == "unavailable"
    assert ocr_backfill.pending(tmp_path) == 1     # 仍然算"待补"，下次能再补


def test_pending_counts_only_missing_text(tmp_path):
    seed(tmp_path)
    assert ocr_backfill.pending(tmp_path) == 1
