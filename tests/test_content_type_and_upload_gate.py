"""TAG-BR-004 / COS-BR-005：内容类型识别强化 + 上传云端/小程序可见只允许 finished 成品。"""
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from nail_media.model.tag_schema import TagsV2, apply_content_correction, process_cues
from nail_media.service.cloud.export_manifest import (
    build_manifest_rows,
    load_manifest_rows,
    qualify_image,
)
from nail_media.service.cloud.works_manifest import (
    filter_finished_works,
    load_finished_shas,
)
from nail_media.service.tagging.tag_pipeline import run as retag
from test_nail_part_consistency import sample


def finished_payload(**over):
    data = sample(nail_part="hand", description="手指展示完成的紫色美甲").result()
    data["content_type"] = "finished"
    data["design_visibility"] = "clear"
    for computed in ("need_review", "review_reasons", "recommendation_eligible"):
        data.pop(computed, None)
    data.update(over)
    return data


def test_prompt_contains_content_type_process_rules(monkeypatch):
    from nail_media.tool.llm import ollama_client

    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": sample(nail_part="hand").model_dump_json()}}

    class FakeClient:
        def post(self, url, json=None):
            captured["body"] = json
            return FakeResponse()

    image = Path("/tmp/_content_prompt_probe.jpg")
    Image.new("RGB", (8, 8), "white").save(image)
    try:
        ollama_client.analyze(image, client=FakeClient())
    finally:
        image.unlink(missing_ok=True)
    content = captured["body"]["messages"][0]["content"]
    assert "CONTENT_RULES" in dir(ollama_client)
    assert "制作过程" in content and "工具" in content and "步骤" in content
    assert "这里整手需要全部刷上封层" in content
    assert content.index("content_type 判定规则") < content.index("专业判断标准")
    assert content.index("nail_part 判定顺序") < content.index("专业判断标准")


def test_finished_with_ocr_step_text_corrected_to_process():
    data = finished_payload(text="这里整手需要全部刷上封层")
    data = TagsV2.model_validate(data).result()
    assert data["content_type"] == "process"
    assert data["content_type_original"] == "finished"
    assert data["content_type_source"] == "evidence_correction"
    assert "content_type_process_evidence" in data["review_reasons"]
    assert data["styles"] == [] and data["colors"] == [] and data["style_evidence"] == {}
    assert data["need_review"] is True
    assert data["recommendation_eligible"] is False


def test_finished_description_with_operation_cues_corrected():
    raw = finished_payload(description="一只手正在涂抹紫色指甲油，指甲油瓶和刷子清晰可见",
                           visual_evidence="手指上有紫色甲油，刷头正接触甲面",
                           style_evidence={"纯色": "单一紫色"})
    result = TagsV2.model_validate(raw).result()
    assert result["content_type"] == "process"
    assert result["need_review"] and not result["recommendation_eligible"]
    assert result["styles"] == []


def test_finished_with_negated_tool_mention_not_corrected():
    raw = finished_payload(description="手部展示完成的紫色美甲，画面没有工具，没有正在进行涂抹",
                           visual_evidence="五只手指的成品美甲")
    result = TagsV2.model_validate(raw).result()
    assert result["content_type"] == "finished"
    assert not process_cues("画面没有工具，没有正在进行涂抹")


def test_pipeline_applies_ocr_step_correction_and_marks_review(tmp_path):
    images = tmp_path / "images"
    images.mkdir()
    Image.new("RGB", (120, 120), "purple").save(images / "a.jpg")
    sha = hashlib.sha256((images / "a.jpg").read_bytes()).hexdigest()
    with sqlite3.connect(tmp_path / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, payload TEXT)")
        db.execute("INSERT INTO crawler_assets VALUES (?,?)",
                   (sha, json.dumps({"path": str(images / "a.jpg")})))

    def analyzer(path, model):
        return finished_payload()

    report = retag(tmp_path, limit=5, analyzer=analyzer,
                   ocr_recognizer=lambda p: {"text": "这里整手需要全部刷上封层",
                                             "lines": [], "backend": "vision"})
    assert report["processed"] == 1
    assert report["success"] == 0 and report["review"] == 1
    with sqlite3.connect(tmp_path / "catalog.sqlite3") as db:
        status, payload = db.execute(
            "SELECT status, payload FROM image_tags "
            "WHERE model='qwen2.5vl:7b' AND version='v2'").fetchone()
    data = json.loads(payload)
    assert status == "review"
    assert data["content_type"] == "process"
    assert data["content_type_original"] == "finished"
    assert data["need_review"] and not data["recommendation_eligible"]


def test_qualify_image_requires_finished_content_type():
    base = {"is_nail_art": True, "image_quality": "high", "content_type": "finished",
            "colors": ["紫色"], "styles": ["纯色"]}
    assert qualify_image("success", base)
    for bad in ("process", "product", "unrelated", "unknown", None):
        payload = dict(base)
        if bad is None:
            payload.pop("content_type")
        else:
            payload["content_type"] = bad
        assert not qualify_image("success", payload), bad
    # 缺失 content_type 的历史 v1 标签同样不允许上传
    assert not qualify_image("success", {"is_nail_art": True, "image_quality": "high"})


def test_build_manifest_only_includes_finished(tmp_path):
    tags = []
    for i, ctype in enumerate(("finished", "process", "product", "unknown", None)):
        payload = {"is_nail_art": True, "image_quality": "high", "colors": ["紫色"],
                   "styles": ["纯色"], "description": f"图{i}"}
        if ctype is not None:
            payload["content_type"] = ctype
        tags.append({"image_sha": f"s{i}", "status": "success",
                     "payload": json.dumps(payload, ensure_ascii=False)})
    rows = build_manifest_rows(tags, [], image_dir="img", prefix="nails/")
    assert [r["sha256"] for r in rows] == ["s0"]


def test_load_manifest_rows_filters_process_from_sqlite(tmp_path):
    db_path = tmp_path / "catalog.sqlite3"
    images = tmp_path / "images"
    images.mkdir()
    with sqlite3.connect(db_path) as db:
        db.execute("CREATE TABLE image_tags(image_sha TEXT, model TEXT, version TEXT, status TEXT, payload TEXT)")
        db.execute("CREATE TABLE crawler_assets(sha256 TEXT, payload TEXT)")
        db.execute("CREATE TABLE media(payload TEXT)")
        for sha, ctype in (("a" * 64, "finished"), ("b" * 64, "process")):
            payload = {"is_nail_art": True, "image_quality": "high",
                       "content_type": ctype, "colors": ["紫色"], "styles": ["纯色"],
                       "description": "紫色美甲"}
            db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?)",
                       (sha, "qwen2.5vl:7b", "v2", "success",
                        json.dumps(payload, ensure_ascii=False)))
            db.execute("INSERT INTO crawler_assets VALUES (?,?)",
                       (sha, json.dumps({"path": str(images / f"{sha}.jpg")})))
    rows = load_manifest_rows(str(db_path), str(images))
    assert [r["sha256"] for r in rows] == ["a" * 64]


def test_cloud_upload_route_excludes_process_assets(tmp_path, monkeypatch):
    from nail_media.api.application import create_app

    root = tmp_path / "library"
    (root / "images").mkdir(parents=True)
    finished_sha, process_sha = "1" * 64, "2" * 64
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE image_tags(image_sha TEXT, model TEXT, version TEXT, status TEXT, payload TEXT)")
        db.execute("CREATE TABLE crawler_assets(sha256 TEXT, payload TEXT)")
        db.execute("CREATE TABLE media(payload TEXT)")
        for sha, ctype in ((finished_sha, "finished"), (process_sha, "process")):
            payload = {"is_nail_art": True, "image_quality": "high",
                       "content_type": ctype, "colors": ["紫色"], "styles": ["纯色"],
                       "description": "紫色美甲"}
            db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?)",
                       (sha, "qwen2.5vl:7b", "v2", "success",
                        json.dumps(payload, ensure_ascii=False)))
            db.execute("INSERT INTO crawler_assets VALUES (?,?)",
                       (sha, json.dumps({"path": str(root / "images" / f"{sha}.jpg")})))
    monkeypatch.setenv("NAIL_MEDIA_ROOT", str(root))
    from nail_media.api.routers import cloud
    calls = []

    def fake_upload(rows, config):
        calls.append([r["sha256"] for r in rows])
        from nail_media.tool.cloud.cos_uploader import UploadResult
        return UploadResult(would_upload=len(rows), rows=rows)

    monkeypatch.setattr(cloud, "run_upload", fake_upload)
    client = TestClient(create_app(root))
    assert client.get("/api/cloud/status").json()["eligible_count"] == 1
    resp = client.post("/api/cloud/upload", headers={"Origin": "http://localhost:5173"},
                       json={"dry_run": True, "limit": 10, "shas": [process_sha, finished_sha]})
    assert resp.status_code == 200
    assert calls[-1] == [finished_sha]


def test_filter_finished_works_and_manual_override(tmp_path):
    db_path = tmp_path / "catalog.sqlite3"
    with sqlite3.connect(db_path) as db:
        db.execute("CREATE TABLE image_tags(image_sha TEXT, model TEXT, version TEXT, status TEXT, payload TEXT)")
        db.execute("CREATE TABLE manual_tags(image_sha TEXT PRIMARY KEY, payload TEXT)")
        for sha, ctype in (("a" * 64, "finished"), ("b" * 64, "process"), ("c" * 64, "finished")):
            db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?)",
                       (sha, "qwen2.5vl:7b", "v2", "success",
                        json.dumps({"content_type": ctype})))
        db.execute("INSERT INTO manual_tags VALUES (?,?)",
                   ("c" * 64, json.dumps({"content_type": "process"})))
    finished = load_finished_shas(str(db_path))
    assert finished == {"a" * 64}
    base = "https://example.cos.ap-shanghai.myqcloud.com/nails/"
    works = [
        {"id": "w_a", "images": [base + "a" * 64 + ".jpg"]},
        {"id": "w_b", "images": [base + "b" * 64 + ".jpg"]},
        {"id": "w_c", "images": [base + "c" * 64 + ".jpg"]},
        {"id": "w_missing", "images": [base + "d" * 64 + ".jpg"]},
    ]
    kept, excluded = filter_finished_works(works, finished)
    assert [w["id"] for w in kept] == ["w_a"]
    assert excluded == 3


def test_publish_works_script_excludes_non_finished(tmp_path, capsys):
    import importlib.util

    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location(
        "publish_works_content_gate", root / "scripts" / "publish_works.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    db_path = tmp_path / "catalog.sqlite3"
    with sqlite3.connect(db_path) as db:
        db.execute("CREATE TABLE image_tags(image_sha TEXT, model TEXT, version TEXT, status TEXT, payload TEXT)")
        for sha, ctype in (("a" * 64, "finished"), ("b" * 64, "process")):
            db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?)",
                       (sha, "qwen2.5vl:7b", "v2", "success",
                        json.dumps({"content_type": ctype})))
    base = "https://example.cos.ap-shanghai.myqcloud.com/nails/"
    source = tmp_path / "works.json"
    source.write_text(json.dumps([
        {"id": "w_a", "images": [base + "a" * 64 + ".jpg"]},
        {"id": "w_b", "images": [base + "b" * 64 + ".jpg"]},
    ]), encoding="utf-8")
    assert module.main(["--source", str(source), "--db", str(db_path), "--dry-run"]) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["works"] == 1 and out["excluded_not_finished"] == 1


def _image_fixture(tmp_path):
    images = tmp_path / "images"
    images.mkdir()
    Image.new("RGB", (120, 120), "purple").save(images / "a.jpg")
    sha = hashlib.sha256((images / "a.jpg").read_bytes()).hexdigest()
    with sqlite3.connect(tmp_path / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, payload TEXT)")
        db.execute("INSERT INTO crawler_assets VALUES (?,?)",
                   (sha, json.dumps({"path": str(images / "a.jpg")})))
    return sha


def _stored_tag(tmp_path):
    with sqlite3.connect(tmp_path / "catalog.sqlite3") as db:
        return db.execute(
            "SELECT status, payload FROM image_tags "
            "WHERE model='qwen2.5vl:7b' AND version='v2'").fetchone()


def test_process_verifier_corrects_finished_to_process(tmp_path):
    _image_fixture(tmp_path)
    report = retag(tmp_path, limit=5, analyzer=lambda p, m: finished_payload(),
                   ocr_recognizer=lambda p: {"text": "", "lines": [], "backend": "vision"},
                   process_verifier=lambda p, m: {"process": True,
                                                  "reason": "画面中有美甲工具和未完成涂抹",
                                                  "objects": ["打磨机"]})
    assert report["processed"] == 1 and report["review"] == 1
    status, payload = _stored_tag(tmp_path)
    data = json.loads(payload)
    assert status == "review"
    assert data["content_type"] == "process"
    assert data["content_type_original"] == "finished"
    assert data["content_type_source"] == "process_verification"
    assert data["need_review"] and not data["recommendation_eligible"]
    assert data["styles"] == []


def test_process_verifier_false_keeps_finished(tmp_path):
    _image_fixture(tmp_path)
    report = retag(tmp_path, limit=5, analyzer=lambda p, m: finished_payload(),
                   ocr_recognizer=lambda p: {"text": "", "lines": [], "backend": "vision"},
                   process_verifier=lambda p, m: {"process": False,
                                                  "reason": "纯成品展示", "objects": []})
    assert report["processed"] == 1 and report["success"] == 1
    status, payload = _stored_tag(tmp_path)
    assert status == "success" and json.loads(payload)["content_type"] == "finished"


def test_process_verifier_error_marks_review(tmp_path):
    _image_fixture(tmp_path)

    def broken(p, m):
        raise RuntimeError("ollama down")

    report = retag(tmp_path, limit=5, analyzer=lambda p, m: finished_payload(),
                   ocr_recognizer=lambda p: {"text": "", "lines": [], "backend": "vision"},
                   process_verifier=broken)
    assert report["processed"] == 1 and report["review"] == 1
    assert report["verification_errors"] == [{"error": "RuntimeError"}]
    status, payload = _stored_tag(tmp_path)
    data = json.loads(payload)
    assert status == "review"
    assert "process_verification_unavailable" in data["review_reasons"]
    assert data["need_review"] and not data["recommendation_eligible"]


def test_process_verification_contract_client():
    from nail_media.tool.llm import ollama_client

    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": json.dumps(
                {"process": True, "reason": "有工具", "objects": ["刷子"]})}}

    class FakeClient:
        def post(self, url, json=None):
            captured["body"] = json
            return FakeResponse()

    image = Path("/tmp/_verify_process_probe.jpg")
    Image.new("RGB", (8, 8), "white").save(image)
    try:
        verdict = ollama_client.verify_process(image, client=FakeClient())
    finally:
        image.unlink(missing_ok=True)
    assert verdict["process"] is True
    assert captured["body"]["format"] is ollama_client.PROCESS_VERIFY_SCHEMA
    assert "施工器物" in captured["body"]["messages"][0]["content"]


def test_pipeline_sha_filter_limits_retag(tmp_path):
    images = tmp_path / "images"
    images.mkdir()
    shas = []
    with sqlite3.connect(tmp_path / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, payload TEXT)")
        for name, color in (("a.jpg", "purple"), ("b.jpg", "pink")):
            Image.new("RGB", (80, 80), color).save(images / name)
            sha = hashlib.sha256((images / name).read_bytes()).hexdigest()
            shas.append(sha)
            db.execute("INSERT INTO crawler_assets VALUES (?,?)",
                       (sha, json.dumps({"path": str(images / name)})))
    report = retag(tmp_path, limit=5, force=True, shas=[shas[0]],
                   analyzer=lambda p, m: finished_payload(),
                   ocr_recognizer=lambda p: {"text": "", "lines": [], "backend": "vision"},
                   process_verifier=lambda p, m: {"process": False, "reason": "", "objects": []})
    assert report["processed"] == 1
    with sqlite3.connect(tmp_path / "catalog.sqlite3") as db:
        rows = db.execute("SELECT image_sha FROM image_tags").fetchall()
    assert [r[0] for r in rows] == [shas[0]]
