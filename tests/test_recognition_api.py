"""N08 接口契约测试：结构化字段、写入防护、不返回原始 JSON 字符串。"""
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from nail_media.api.application import create_app

SHA = "c" * 64
ORIGIN = {"Origin": "http://localhost:5173"}
PAYLOAD = {"nail_shape": "方圆甲", "nail_length": "中长甲",
           "shape_evidence": "前缘平直、两角圆润", "length_evidence": "游离缘约为甲床一半",
           "ratio": 0.35, "visible_nails": 3, "measurement_status": "measured", "review_reasons": []}


def make_app(tmp_path, payload=None):
    root = tmp_path / "library"
    root.mkdir()
    db = sqlite3.connect(root / "catalog.sqlite3")
    db.execute("CREATE TABLE crawler_assets(sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
    image = tmp_path / "img.jpg"
    image.write_bytes(b"fake")
    db.execute("INSERT INTO crawler_assets VALUES (?,?,?)",
               (SHA, "p", json.dumps({"sha256": SHA, "width": 1080, "height": 1920, "path": str(image)})))
    db.commit()
    db.close()
    app = create_app(root)
    calls = []

    def fake(path, *, prompt, schema, model):
        calls.append(str(path))
        return payload if payload is not None else PAYLOAD

    app.state.ctx.recognition_analyzer = fake
    app.state.calls = calls
    return app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    return TestClient(make_app(tmp_path))


def test_skill_status_is_structured(client):
    body = client.get("/api/recognition/skill").json()
    assert body["writes_enabled"] is True
    assert body["ready"] is True
    assert body["version"] == "0.1.0" and len(body["hash"]) == 64
    assert all({"label", "approved"} == set(item) for item in body["assets"])
    assert "prompts" not in json.dumps(body)


def test_create_run_returns_labels_not_raw_json(client):
    response = client.post("/api/recognition/runs", json={"image_sha": SHA}, headers=ORIGIN)
    assert response.status_code == 200
    body = response.json()
    assert body["shape"] == "方圆甲" and body["status"] == "success"
    assert body["review_reasons"] == [] and body["issues"] == []
    assert "payload" not in body and "output" not in body


def test_write_guard_applies(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    client = TestClient(make_app(tmp_path))
    assert client.post("/api/recognition/runs", json={"image_sha": SHA}).status_code == 403
    assert client.post("/api/recognition/runs", json={"image_sha": SHA},
                       headers={"Origin": "https://evil.example"}).status_code == 403


def test_unknown_asset_is_404(client):
    response = client.post("/api/recognition/runs", json={"image_sha": "d" * 64}, headers=ORIGIN)
    assert response.status_code == 404


def test_invalid_sha_is_422(client):
    assert client.post("/api/recognition/runs", json={"image_sha": "short"}, headers=ORIGIN).status_code == 422


def test_review_run_exposes_readable_reasons(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    payload = PAYLOAD | {"visible_nails": 1}
    client = TestClient(make_app(tmp_path, payload))
    body = client.post("/api/recognition/runs", json={"image_sha": SHA}, headers=ORIGIN).json()
    assert body["status"] == "review"
    assert {"code": "SINGLE_NAIL", "label": "仅见单指，需人工确认"} in body["issues"]


def test_history_and_single_run(client):
    run_id = client.post("/api/recognition/runs", json={"image_sha": SHA}, headers=ORIGIN).json()["run_id"]
    history = client.get("/api/recognition/runs", params={"image_sha": SHA}).json()
    assert [item["run_id"] for item in history["items"]] == [run_id]
    assert client.get(f"/api/recognition/runs/{run_id}").json()["run_id"] == run_id
    assert client.get("/api/recognition/runs/missing").status_code == 404


def test_history_requires_valid_sha(client):
    assert client.get("/api/recognition/runs", params={"image_sha": "nope"}).status_code == 422


def test_service_unavailable_returns_503(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    app = make_app(tmp_path)
    app.state.ctx.recognition_analyzer = None
    monkeypatch.setattr("nail_media.api.routers.recognition.skill_loader.load",
                        lambda **kwargs: (_ for _ in ()).throw(
                            __import__("nail_media.service.recognition.skill_loader",
                                       fromlist=["SkillUnavailableError"]).SkillUnavailableError("MISSING_MANIFEST")))
    response = TestClient(app).post("/api/recognition/runs", json={"image_sha": SHA}, headers=ORIGIN)
    assert response.status_code == 503
    assert "SKILL_UNAVAILABLE" in json.dumps(response.json())


def test_openapi_still_contains_previous_paths(tmp_path):
    app = make_app(tmp_path)
    paths = set(app.openapi()["paths"])
    assert {"/api/recognition/runs", "/api/recognition/skill"} <= paths
    assert {"/api/health", "/api/assets", "/api/search"} <= paths


def test_skill_status_reports_writes_disabled(tmp_path, monkeypatch):
    monkeypatch.delenv("NAIL_MEDIA_ENABLE_WRITES", raising=False)
    body = TestClient(make_app(tmp_path)).get("/api/recognition/skill").json()
    assert body["ready"] is True and body["writes_enabled"] is False
