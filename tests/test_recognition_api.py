"""识别复核接口契约：结构化字段、中文标签、写入防护、不返回原始 JSON 字符串。

识别的运行记录由打标主链路产生（`tag_pipeline --strategy v3`），
所以这里直接往 `recognition_runs` 里播种，不再经由"单张试跑"接口。
"""
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from nail_media.api.application import create_app
from nail_media.repository.recognition_runs import RecognitionRuns

SHA = "c" * 64
ORIGIN = {"Origin": "http://localhost:5173"}
UNKNOWN_OUTPUT = {"nail_shape": "未知", "nail_length": "未知", "shape_evidence": "",
                  "length_evidence": "", "ratio": None, "visible_nails": 2,
                  "measurement_status": "unavailable",
                  "review_reasons": ["SHAPE_UNCERTAIN", "LENGTH_UNCERTAIN", "MEASUREMENT_UNAVAILABLE"]}
KNOWN_OUTPUT = {"nail_shape": "方圆甲", "nail_length": "中长甲",
                "shape_evidence": "前缘平直、两角圆润", "length_evidence": "游离缘约为甲床一半",
                "ratio": 0.35, "visible_nails": 3, "measurement_status": "measured",
                "review_reasons": []}


def make_app(tmp_path, shas=(SHA,)):
    root = tmp_path / "library"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets(sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
        image = tmp_path / "img.jpg"
        image.write_bytes(b"fake")
        for sha in shas:
            db.execute("INSERT INTO crawler_assets VALUES (?,?,?)",
                       (sha, "p", json.dumps({"path": str(image)})))
    return create_app(root)


def seed(app, sha=SHA, run_id="run-1", output=None, status="success", created=None):
    """直接播种一条运行记录（模拟打标主链路的产出）。"""
    store = RecognitionRuns(app.state.ctx.root / "catalog.sqlite3")
    store.ensure()
    with store.connect() as db:
        db.execute("INSERT INTO recognition_runs(run_id,image_sha,model,strategy_version,skill_hash,status,"
                   "output,issues,error,created) VALUES (?,?,?,?,?,?,?,?,?,?)",
                   (run_id, sha, "qwen2.5vl:7b", "v3:abc", "h", status,
                    json.dumps(output if output is not None else UNKNOWN_OUTPUT),
                    json.dumps([]), None, created if created is not None else 1.0))
    return run_id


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


def test_skill_status_reports_writes_disabled(tmp_path, monkeypatch):
    monkeypatch.delenv("NAIL_MEDIA_ENABLE_WRITES", raising=False)
    app = make_app(tmp_path)
    # 前端据此提前提示，而不是等用户点提交后才吃 403
    assert TestClient(app).get("/api/recognition/skill").json()["writes_enabled"] is False


def test_no_single_image_trial_endpoints_remain(client):
    """单张试跑入口已删除：不应再暴露创建/列表/详情运行接口。"""
    paths = client.get("/openapi.json").json()["paths"]
    assert "/api/recognition/runs" not in paths
    assert "/api/recognition/runs/{run_id}" not in paths
    assert {"/api/recognition/skill", "/api/recognition/queue",
            "/api/recognition/runs/{run_id}/review"} <= set(paths)


def test_queue_lists_unknown_runs_with_labels_not_raw_codes(client, tmp_path):
    seed(client.app)
    body = client.get("/api/recognition/queue").json()
    assert body["total"] == 1
    item = body["items"][0]
    assert item["shape"] == "未知" and item["status_label"] == "可入库候选"
    assert item["review_reasons"][0]["label"] == "甲型证据不足"
    # 稳定码保留在 payload 里（UI-012），但必须同时带中文标签，界面不得直接展示码
    assert item["review_reasons"][0]["code"] == "SHAPE_UNCERTAIN"
    assert "output" not in item and "payload" not in json.dumps(body, ensure_ascii=False)


def test_queue_excludes_known_results(client):
    seed(client.app, output=KNOWN_OUTPUT)
    assert client.get("/api/recognition/queue").json()["total"] == 0


def test_review_requires_write_flag_and_origin(tmp_path, monkeypatch):
    monkeypatch.delenv("NAIL_MEDIA_ENABLE_WRITES", raising=False)
    app = make_app(tmp_path)
    seed(app)
    client = TestClient(app)
    path = "/api/recognition/runs/run-1/review"
    assert client.post(path, json={"decision": "rejected"}, headers=ORIGIN).status_code == 403

    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    assert client.post(path, json={"decision": "rejected"}).status_code == 403  # 缺 Origin
    assert client.post(path, json={"decision": "rejected"},
                       headers={"Origin": "http://evil.example"}).status_code == 403
    assert client.post(path, json={"decision": "rejected"}, headers=ORIGIN).status_code == 200


def test_review_corrected_needs_both_fields(client):
    seed(client.app)
    path = "/api/recognition/runs/run-1/review"
    assert client.post(path, json={"decision": "corrected", "nail_shape": "方圆甲"},
                       headers=ORIGIN).status_code == 422
    body = client.post(path, json={"decision": "corrected", "nail_shape": "方圆甲",
                                   "nail_length": "中长甲"}, headers=ORIGIN).json()
    assert body == {"run_id": "run-1", "decision": "corrected",
                    "shape": "方圆甲", "length": "中长甲"}


def test_review_rejects_unknown_decision_and_enums(client):
    seed(client.app)
    path = "/api/recognition/runs/run-1/review"
    assert client.post(path, json={"decision": "approved"}, headers=ORIGIN).status_code == 422
    assert client.post(path, json={"decision": "corrected", "nail_shape": "鱼尾甲",
                                   "nail_length": "中长甲"}, headers=ORIGIN).status_code == 422


def test_review_of_missing_run_is_404(client):
    assert client.post("/api/recognition/runs/absent/review", json={"decision": "rejected"},
                       headers=ORIGIN).status_code == 404


def test_reviewed_run_leaves_the_queue(client):
    seed(client.app)
    assert client.get("/api/recognition/queue").json()["total"] == 1
    client.post("/api/recognition/runs/run-1/review", json={"decision": "rejected"}, headers=ORIGIN)
    assert client.get("/api/recognition/queue").json()["total"] == 0


def test_queue_pagination_and_dedupe(tmp_path, monkeypatch):
    """翻页按素材计；同一素材重复识别不会重复进队列。"""
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    shas = [f"{index:064x}" for index in range(3)]
    app = make_app(tmp_path, shas=shas)
    client = TestClient(app)
    for index, sha in enumerate(shas):
        seed(app, sha=sha, run_id=f"run-{index}", created=float(index + 1))
    seed(app, sha=shas[0], run_id="run-extra", created=9.0)  # 重复识别同一素材
    first = client.get("/api/recognition/queue", params={"limit": 2}).json()
    assert first["total"] == 3 and len(first["items"]) == 2
    assert all(item["status_label"] for item in first["items"])
    second = client.get("/api/recognition/queue", params={"limit": 2, "offset": 2}).json()
    assert second["total"] == 3 and len(second["items"]) == 1
    assert {item["run_id"] for item in first["items"]} | {item["run_id"] for item in second["items"]} \
        == {"run-0", "run-1", "run-2", "run-extra"} - {"run-0"}


def test_queue_handles_missing_catalog(tmp_path):
    root = tmp_path / "empty"
    root.mkdir()
    response = TestClient(create_app(root)).get("/api/recognition/queue")
    assert response.status_code == 503
    assert response.json()["detail"] == "Catalog not initialized"
