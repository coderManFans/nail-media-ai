"""TAG-BR-005 / COS-BR-006：内容类型识别复核（含图片文字依据）与是否有人脸门槛。"""
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from nail_media.api.application import create_app
from nail_media.service.cloud.export_manifest import load_manifest_rows, qualify_image
from nail_media.service.cloud.works_manifest import load_finished_shas
from nail_media.model.tag_schema import strong_process_cues
from nail_media.service.tagging import content_type_backfill, face_backfill
from nail_media.service.tagging.tag_pipeline import run as retag
from nail_media.tool.llm import ollama_client
from nail_media.tool.vision import face as face_tool

ORIGIN = {"Origin": "http://localhost:5173"}
SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64
SHA_D = "d" * 64


def payload(**over):
    base = {
        "is_nail_art": True, "image_quality": "high", "colors": ["裸粉色"],
        "styles": [], "nail_shape": "圆甲", "nail_length": "短甲", "decorations": [],
        "finish": ["亮面"], "scenes": [], "seasons": [], "visual_evidence": "手指展示美甲",
        "inference_evidence": "", "description": "裸粉色美甲", "confidence": 0.9,
        "inference_confidence": 0.0, "content_type": "finished", "nail_part": "hand",
        "design_visibility": "clear", "style_evidence": {}, "text": "新年美甲",
        "text_source": "vision", "has_face": False, "need_review": False,
        "review_reasons": [], "recommendation_eligible": True,
    }
    base.update(over)
    return base


def make_library(root: Path):
    (root / "images").mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets(sha256 TEXT PRIMARY KEY, payload TEXT)")
        db.execute("CREATE TABLE image_tags(image_sha TEXT, model TEXT, version TEXT, status TEXT, payload TEXT)")
        db.execute("CREATE TABLE manual_tags(image_sha TEXT PRIMARY KEY, payload TEXT, updated_at TEXT)")
        db.execute("CREATE TABLE media(payload TEXT)")
        records = [
            (SHA_A, "success", payload()),
            (SHA_B, "review", payload(content_type="process", colors=[], styles=[],
                                      description="正在涂抹甲油", visual_evidence="手正在涂刷",
                                      text="这里整手需要全部刷上封层", text_source="vision",
                                      content_type_original="finished",
                                      content_type_source="evidence_correction",
                                      review_reasons=["content_type_process_evidence"],
                                      need_review=True)),
            (SHA_C, "success", payload(has_face=True, has_face_source="vision",
                                       description="含人脸的成品展示")),
            (SHA_D, "success", payload(content_type="unknown", text="", text_source="unavailable",
                                       description="", visual_evidence="", review_reasons=[])),
        ]
        for sha, status, tags in records:
            db.execute("INSERT INTO crawler_assets VALUES (?,?)",
                       (sha, json.dumps({"path": f"{sha}.jpg", "width": 100, "height": 100})))
            db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?)",
                       (sha, "qwen2.5vl:7b", "v2", status,
                        json.dumps(tags, ensure_ascii=False)))
    return create_app(root)


@pytest.fixture
def api(tmp_path, monkeypatch):
    root = tmp_path / "library"
    root.mkdir()
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    app = make_library(root)
    return {"client": TestClient(app), "root": root}


def test_queue_review_shows_recognition_basis_with_image_text(api):
    client = api["client"]
    response = client.get("/api/content-type-review/queue")
    assert response.status_code == 200
    body = response.json()
    # 只有内容类型确实未知的 D 需要人工复核；B(process)/C(finished+人脸) 类型明确
    assert body["total"] == 1
    assert [item["image_sha"] for item in body["items"]] == [SHA_D]
    item_b = client.get("/api/content-type-review/queue?filter=process").json()["items"][0]
    assert item_b["content_type"] == "process"
    assert item_b["description"] == "正在涂抹甲油"
    assert item_b["visual_evidence"] == "手正在涂刷"
    assert item_b["text"] == "这里整手需要全部刷上封层"
    assert item_b["text_source"] == "vision"
    assert item_b["has_face"] is False
    assert item_b["qualified"] is False
    assert item_b["needs_content_type_review"] is False
    item_d = body["items"][0]
    assert item_d["text_source"] == "unavailable" and item_d["text"] == ""
    stats = body["stats"]
    assert stats["qualified"] == 1 and stats["has_face"] == 1 and stats["pending_review"] == 1
    assert stats["counts"]["finished"] == 2 and stats["counts"]["process"] == 1
    assert stats["auto_corrected"] == 0


def test_queue_filters_and_validation(api):
    client = api["client"]
    finished = client.get("/api/content-type-review/queue?filter=finished").json()
    assert {i["image_sha"] for i in finished["items"]} == {SHA_A, SHA_C}
    faces = client.get("/api/content-type-review/queue?filter=has_face").json()
    assert [i["image_sha"] for i in faces["items"]] == [SHA_C]
    process = client.get("/api/content-type-review/queue?filter=process").json()
    assert [i["image_sha"] for i in process["items"]] == [SHA_B]
    assert client.get("/api/content-type-review/queue?filter=bad").status_code == 422
    assert client.get("/api/content-type-review/queue?limit=0").status_code == 422
    assert client.get("/api/content-type-review/queue?offset=-1").status_code == 422


def test_review_writes_manual_tags_and_updates_cloud_eligibility(api):
    client, root = api["client"], api["root"]
    assert client.get("/api/cloud/status").json()["eligible_count"] == 1
    response = client.post(f"/api/content-type-review/{SHA_D}/review", headers=ORIGIN,
                           json={"content_type": "finished", "has_face": False,
                                 "note": "人工确认成品"})
    assert response.status_code == 200
    body = response.json()
    assert body["qualified"] is True and body["content_type"] == "finished"
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        saved = json.loads(db.execute(
            "SELECT payload FROM manual_tags WHERE image_sha=?", (SHA_D,)).fetchone()[0])
    assert saved["content_type"] == "finished"
    assert saved["content_type_source"] == "manual_review"
    assert saved["content_type_original"] == "unknown"
    assert saved["text_source"] == "unavailable"  # 保留只读 OCR 状态
    assert saved["has_face_source"] == "manual_review"
    # 人工结论立即成为有效标签：上传清单和状态计数都包含 D
    assert client.get("/api/cloud/status").json()["eligible_count"] == 2
    rows = load_manifest_rows(str(root / "catalog.sqlite3"), str(root / "images"))
    assert {row["sha256"] for row in rows} == {SHA_A, SHA_D}
    manual = client.get("/api/content-type-review/queue?filter=manual").json()
    assert manual["total"] == 1 and manual["items"][0]["image_sha"] == SHA_D
    # 再次人工标记人脸：不计入合格
    response = client.post(f"/api/content-type-review/{SHA_A}/review", headers=ORIGIN,
                           json={"content_type": "finished", "has_face": True})
    assert response.status_code == 200 and response.json()["qualified"] is False
    assert client.get("/api/cloud/status").json()["eligible_count"] == 1
    assert SHA_A not in load_finished_shas(str(root / "catalog.sqlite3"))


def test_review_requires_write_origin_and_valid_payload(api, monkeypatch):
    client = api["client"]
    assert client.post(f"/api/content-type-review/{SHA_D}/review",
                       json={"content_type": "finished"}).status_code == 403
    monkeypatch.delenv("NAIL_MEDIA_ENABLE_WRITES", raising=False)
    assert client.post(f"/api/content-type-review/{SHA_D}/review", headers=ORIGIN,
                       json={"content_type": "finished"}).status_code == 403
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    assert client.post(f"/api/content-type-review/{SHA_D}/review", headers=ORIGIN,
                       json={"content_type": "not-a-type"}).status_code == 422
    assert client.post("/api/content-type-review/abc/review", headers=ORIGIN,
                       json={"content_type": "finished"}).status_code == 422
    assert client.post(f"/api/content-type-review/{'e' * 64}/review", headers=ORIGIN,
                       json={"content_type": "finished"}).status_code == 404


def test_qualify_image_excludes_face():
    base = {"is_nail_art": True, "image_quality": "high", "content_type": "finished"}
    assert qualify_image("success", base)
    assert not qualify_image("success", {**base, "has_face": True})


def test_face_detector_reports_unavailable_without_vision(monkeypatch):
    monkeypatch.setattr(face_tool, "_modules", lambda: None)
    monkeypatch.setenv("NAIL_MEDIA_FACE_PROVIDER", "unavailable")
    assert face_tool.available() is False
    assert face_tool.detect("/tmp/does-not-matter.jpg") == {
        "has_face": False, "faces": 0, "backend": "unavailable"}


def test_prompt_requires_has_face_judgement(monkeypatch):
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            data = payload(nail_part="hand", content_type="finished", design_visibility="clear")
            for key in ("need_review", "review_reasons", "recommendation_eligible",
                        "text_source", "has_face_source"):
                data.pop(key, None)
            return {"message": {"content": json.dumps(data)}}

    class FakeClient:
        def post(self, url, json=None):
            captured["body"] = json
            return FakeResponse()

    image = Path("/tmp/_face_prompt_probe.jpg")
    Image.new("RGB", (8, 8), "white").save(image)
    try:
        ollama_client.analyze(image, client=FakeClient())
    finally:
        image.unlink(missing_ok=True)
    content = captured["body"]["messages"][0]["content"]
    assert "has_face 判定规则" in content
    assert "只有手、手指、脚、背影" in content
    assert "has_face" in captured["body"]["format"]["properties"]
    assert list(captured["body"]["format"]["properties"]).index("content_type") < list(
        captured["body"]["format"]["properties"]).index("styles")


def test_pipeline_sets_has_face_flag(tmp_path):
    images = tmp_path / "images"
    images.mkdir()
    Image.new("RGB", (80, 80), "pink").save(images / "a.jpg")
    raw = payload()
    sha = hashlib.sha256((images / "a.jpg").read_bytes()).hexdigest()
    with sqlite3.connect(tmp_path / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, payload TEXT)")
        db.execute("INSERT INTO crawler_assets VALUES (?,?)",
                   (sha, json.dumps({"path": str(images / "a.jpg")})))

    def analyzer(path, model):
        data = dict(raw)
        for key in ("need_review", "review_reasons", "recommendation_eligible",
                    "text_source", "has_face"):
            data.pop(key, None)
        return data

    report = retag(tmp_path, limit=5, analyzer=analyzer,
                   ocr_recognizer=lambda p: {"text": "新年美甲", "lines": [], "backend": "vision"},
                   process_verifier=lambda p, m: {"process": False, "reason": "", "objects": []},
                   face_detector=lambda p: {"has_face": True, "faces": 1, "backend": "vision"})
    assert report["processed"] == 1
    with sqlite3.connect(tmp_path / "catalog.sqlite3") as db:
        data = json.loads(db.execute("SELECT payload FROM image_tags").fetchone()[0])
    assert data["has_face"] is True and data["has_face_source"] == "vision"
    assert data["recommendation_eligible"] is False


def test_face_backfill_updates_existing_tags_only(tmp_path):
    images = tmp_path / "images"
    images.mkdir()
    Image.new("RGB", (80, 80), "pink").save(images / "a.jpg")
    sha = hashlib.sha256((images / "a.jpg").read_bytes()).hexdigest()
    with sqlite3.connect(tmp_path / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, payload TEXT)")
        db.execute("CREATE TABLE image_tags (image_sha TEXT, model TEXT, version TEXT, status TEXT, payload TEXT, updated_at TEXT)")
        db.execute("CREATE TABLE manual_tags (image_sha TEXT PRIMARY KEY, payload TEXT)")
        db.execute("INSERT INTO crawler_assets VALUES (?,?)",
                   (sha, json.dumps({"path": str(images / "a.jpg")})))
        old = payload()
        old.pop("has_face")
        db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?,?)",
                   (sha, "qwen2.5vl:7b", "v2", "success",
                    json.dumps(old, ensure_ascii=False), None))
        db.execute("INSERT INTO manual_tags VALUES (?,?)",
                   (sha, json.dumps({"content_type": "process"})))
    report = face_backfill.run(
        tmp_path, detector=lambda p: {"has_face": True, "faces": 1, "backend": "vision"})
    assert report["processed"] == 1 and report["has_face"] == 1
    with sqlite3.connect(tmp_path / "catalog.sqlite3") as db:
        data = json.loads(db.execute("SELECT payload FROM image_tags").fetchone()[0])
        manual = json.loads(db.execute("SELECT payload FROM manual_tags").fetchone()[0])
    assert data["has_face"] is True and data["has_face_source"] == "vision"
    assert data["content_type"] == "finished" and data["recommendation_eligible"] is False
    assert manual == {"content_type": "process"}  # 人工标签保持不动
    skipped = face_backfill.run(
        tmp_path, detector=lambda p: {"has_face": False, "faces": 0, "backend": "unavailable"})
    assert skipped["skipped"] == 1 and skipped["unavailable"] == 1


def test_strong_process_cues_requires_explicit_process_evidence():
    assert strong_process_cues("画面中正在使用工具处理指甲胶，戴着黑色手套")
    assert strong_process_cues("图片显示的是美甲制作过程")
    assert strong_process_cues("星月漩涡描眼 教程")
    assert strong_process_cues("照灯后可以再叠加一层07")
    assert not strong_process_cues("背景中可以看到一些美甲工具和产品")
    assert not strong_process_cues("手指上拿着一个黑色的物体，展示成品美甲")
    assert not strong_process_cues("没有正在涂抹，也没有工具")


def test_backfill_auto_corrects_only_determinable_unqualified_ai_tags(tmp_path):
    sha_a, sha_b, sha_c, sha_d = "a" * 64, "b" * 64, "c" * 64, "d" * 64
    with sqlite3.connect(tmp_path / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets(sha256 TEXT PRIMARY KEY, payload TEXT)")
        db.execute("CREATE TABLE image_tags(image_sha TEXT, model TEXT, version TEXT, status TEXT, payload TEXT, updated_at TEXT)")
        db.execute("CREATE TABLE manual_tags(image_sha TEXT PRIMARY KEY, payload TEXT)")
        rows = [
            # A: 已合格的成品，即使描述提到工具也不能被改动
            (sha_a, "success", payload(description="背景中可以看到一些美甲工具和产品")),
            # B: 未合格且证据明确是制作过程 → 自动改为 process
            (sha_b, "review", payload(
                description="美甲师戴着白色手套正在使用工具处理指甲胶",
                visual_evidence="手部戴着黑色手套正在操作",
                text="取一点软糖胶加07这个颜色调和 用来捏姜饼人",
                text_source="vision", review_reasons=["potential_style_conflict"])),
            # C: 有人工标签，绝不能覆盖
            (sha_c, "review", payload(description="正在使用工具处理指甲胶")),
            # D: 未合格但只是款式依据冲突，内容类型成品是明确的
            (sha_d, "review", payload(
                description="手指上涂有红色和透明的渐变指甲油，展示完整美甲",
                review_reasons=["potential_style_conflict"])),
        ]
        for sha, status, tags in rows:
            db.execute("INSERT INTO crawler_assets VALUES (?,?)",
                       (sha, json.dumps({"path": f"{sha}.jpg"})))
            db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?,?)",
                       (sha, "qwen2.5vl:7b", "v2", status,
                        json.dumps(tags, ensure_ascii=False), None))
        db.execute("INSERT INTO manual_tags VALUES (?,?)",
                   (sha_c, json.dumps({"content_type": "finished"}, ensure_ascii=False)))
    report = content_type_backfill.run(tmp_path)
    assert report["scanned"] == 4
    assert report["corrected"] == 1
    assert report["skipped_manual"] == 1
    assert not report["errors"]
    with sqlite3.connect(tmp_path / "catalog.sqlite3") as db:
        saved = {sha: json.loads(raw) for sha, raw in db.execute(
            "SELECT image_sha, payload FROM image_tags")}
        manual = json.loads(db.execute(
            "SELECT payload FROM manual_tags WHERE image_sha=?", (sha_c,)).fetchone()[0])
    assert saved[sha_a]["content_type"] == "finished"  # 已合格素材保持不动
    corrected = saved[sha_b]
    assert corrected["content_type"] == "process"
    assert corrected["content_type_original"] == "finished"
    assert corrected["content_type_source"] == "auto_content_type"
    assert corrected["text"] == "取一点软糖胶加07这个颜色调和 用来捏姜饼人"
    assert corrected["text_source"] == "vision"
    assert corrected["colors"] == [] and corrected["styles"] == []
    assert corrected["need_review"] is True and corrected["recommendation_eligible"] is False
    assert "content_type_process_evidence" in corrected["review_reasons"]
    assert saved[sha_c]["content_type"] == "finished"  # 人工标签不被回填覆盖
    assert manual == {"content_type": "finished"}
    assert saved[sha_d]["content_type"] == "finished"  # 类型明确，不改写


def test_queue_only_lists_unknown_content_type_and_reports_auto_correction(api):
    client = api["client"]
    body = client.get("/api/content-type-review/queue?filter=all").json()
    review_shas = {item["image_sha"] for item in body["items"]
                   if item["needs_content_type_review"]}
    assert review_shas == {SHA_D}
    by_sha = {item["image_sha"]: item for item in body["items"]}
    assert by_sha[SHA_A]["needs_content_type_review"] is False
    assert by_sha[SHA_B]["needs_content_type_review"] is False
    assert by_sha[SHA_C]["needs_content_type_review"] is False
    assert body["stats"]["pending_review"] == 1


def test_frontend_content_type_review_ui_contract():
    root = Path(__file__).resolve().parent.parent / "frontend" / "src"
    recognition = (root / "views" / "Recognition.vue").read_text(encoding="utf-8")
    component = (root / "components" / "recognition" / "ContentTypeReview.vue").read_text(encoding="utf-8")
    cloud = (root / "views" / "CloudUpload.vue").read_text(encoding="utf-8")
    labels = (root / "labels.ts").read_text(encoding="utf-8")
    assert "内容类型复核" in recognition and "ContentTypeReview" in recognition
    assert "图片文字" in component and "是否有人脸" in component
    assert "合格图片 = 内容类型「美甲成品」且未检出人脸" in component
    assert "自动纠正" in component and "只展示确实无法判断内容类型" in component
    assert "已自动纠偏" in component
    assert "content-type-review/queue" in (root / "api" / "contentTypeReview.ts").read_text(encoding="utf-8")
    assert "JSON.stringify(scope.row" not in component  # UI-002 不展示原始 JSON
    assert "has_face:'是否有人脸'" in labels
    assert "未检出人脸" in cloud


def test_deleted_marked_assets_excluded_from_upload_manifest(tmp_path):
    db = tmp_path / "catalog.sqlite3"
    images = tmp_path / "images"
    images.mkdir()
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE image_tags(image_sha TEXT, model TEXT, version TEXT, status TEXT, payload TEXT)")
        con.execute("CREATE TABLE crawler_assets(sha256 TEXT, payload TEXT)")
        con.execute("CREATE TABLE media(payload TEXT)")
        con.execute("CREATE TABLE asset_deletion_marks(sha256 TEXT, deleted_at REAL, reason TEXT, purged_at REAL)")
        for sha in (SHA_A, SHA_D):
            con.execute("INSERT INTO image_tags VALUES (?,?,?,?,?)",
                        (sha, "qwen2.5vl:7b", "v2", "success",
                         json.dumps(payload(has_face=False), ensure_ascii=False)))
            con.execute("INSERT INTO crawler_assets VALUES (?,?)",
                        (sha, json.dumps({"path": str(images / f"{sha}.jpg")})))
        con.execute("INSERT INTO asset_deletion_marks VALUES (?,?,?,NULL)",
                    (SHA_A, 1.0, "deleted"))
    rows = load_manifest_rows(str(db), str(images))
    assert [row["sha256"] for row in rows] == [SHA_D]


def test_finished_with_tutorial_caption_is_corrected_to_process():
    from nail_media.model.tag_schema import TagsV2

    raw = payload()
    for key in ("need_review", "review_reasons", "recommendation_eligible", "text_source"):
        raw.pop(key, None)
    raw.update(text="#紫色渐变猫眼教程 30S速通 划重点！！",
               description="手指上涂有紫色渐变猫眼美甲，展示完成效果")
    result = TagsV2.model_validate(raw).result()
    assert result["content_type"] == "process"
    assert result["content_type_original"] == "finished"
    assert result["content_type_source"] == "evidence_correction"
    assert "content_type_process_evidence" in result["review_reasons"]
    assert result["need_review"] is True
    assert result["recommendation_eligible"] is False
    assert strong_process_cues("今天是简易版飘带星星猫眼教程")
    assert strong_process_cues("#紫色渐变猫眼教程 30S速通 划重点！！")
    assert strong_process_cues("手把手教你做猫眼")
    assert strong_process_cues("紫气东来美甲轻松搞定")
    assert strong_process_cues("30秒学会这个星月漩涡猫眼美甲")
    raw["text"] = "紫气东来美甲轻松搞定"
    result2 = TagsV2.model_validate(raw).result()
    assert result2["content_type"] == "process"


def test_style_evidence_backfill_restores_missing_reasons_and_protects_manual(tmp_path):
    from nail_media.service.tagging import style_evidence_backfill
    sha_a, sha_b = "a" * 64, "b" * 64
    with sqlite3.connect(tmp_path / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE image_tags(image_sha TEXT, model TEXT, version TEXT, status TEXT, payload TEXT, updated_at TEXT)")
        db.execute("CREATE TABLE manual_tags(image_sha TEXT PRIMARY KEY, payload TEXT)")
        broken = payload(styles=["渐变"], style_evidence={},
                         review_reasons=["missing_style_evidence:渐变"],
                         need_review=True, recommendation_eligible=False)
        db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?,?)",
                   (sha_a, "qwen2.5vl:7b", "v2", "review",
                    json.dumps(broken, ensure_ascii=False), None))
        db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?,?)",
                   (sha_b, "qwen2.5vl:7b", "v2", "review",
                    json.dumps(broken, ensure_ascii=False), None))
        db.execute("INSERT INTO manual_tags VALUES (?,?)",
                   (sha_b, json.dumps({"content_type": "finished"})))
    report = style_evidence_backfill.run(tmp_path)
    assert report["updated"] == 1 and report["skipped_manual"] == 1
    with sqlite3.connect(tmp_path / "catalog.sqlite3") as db:
        status_a, raw_a = db.execute(
            "SELECT status, payload FROM image_tags WHERE image_sha=?", (sha_a,)).fetchone()
        status_b, raw_b = db.execute(
            "SELECT status, payload FROM image_tags WHERE image_sha=?", (sha_b,)).fetchone()
    data_a = json.loads(raw_a)
    assert status_a == "success"
    assert data_a["style_evidence"]["渐变"]
    assert "missing_style_evidence:渐变" not in data_a["review_reasons"]
    assert data_a["recommendation_eligible"] is True
    # 人工标签对应的 AI 行不被改写
    assert status_b == "review" and json.loads(raw_b)["style_evidence"] == {}
