"""EDIT1-BR-006 API 与审核：路由契约、写保护、开关、错误码、成品图隔离。

用真 FastAPI TestClient + tmp_path 临时素材库（迁移过的 SQLite + 真小图），
不碰生产库、不联网。开关通过环境变量 NAIL_MEDIA_EDITING_ENABLED 打开。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from nail_media.api.application import create_app
from nail_media.repository import editing_migration as migration
from nail_media.repository.editing_publications import EditingPublications
from nail_media.service.editing import executor
from nail_media.service.editing.editing_service import EditingService

ORIGIN = {"Origin": "http://localhost:5173"}
RECIPE = {
    "recipe_version": "1.0",
    "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "sharpen", "params": {"amount": 0.5}},
        {"tool": "display_export", "params": {"format": "webp", "quality": 85, "max_side": 512}},
    ],
}


def textured_bytes(size=(80, 80), seed=5) -> bytes:
    import io

    import numpy as np

    rng = np.random.default_rng(seed)
    width, height = size
    base = np.linspace(20, 210, width, dtype="float32")[None, :, None]
    noise = rng.normal(0, 8, size=(height, width, 1)).astype("float32")
    canvas = np.clip(np.repeat(base, height, axis=0) + noise, 0, 255).astype("uint8")
    buffer = io.BytesIO()
    Image.fromarray(np.repeat(canvas, 3, axis=2)).save(buffer, format="PNG")
    return buffer.getvalue()


def add_asset(root: Path, seed=5) -> str:
    data = textured_bytes(seed=seed)
    sha = hashlib.sha256(data).hexdigest()
    images = root / "images"
    images.mkdir(parents=True, exist_ok=True)
    path = images / f"{sha}.png"
    path.write_bytes(data)
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("INSERT OR REPLACE INTO crawler_assets (sha256, phash, payload) VALUES (?,?,?)",
                    (sha, "00", json.dumps({"path": str(path)})))
    return sha


@pytest.fixture
def library(tmp_path):
    root = tmp_path / "media-library"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
        con.execute("CREATE TABLE manual_tags (image_sha TEXT PRIMARY KEY, payload TEXT, updated_at REAL)")
    migration.migrate(root / "catalog.sqlite3", root=root, backup_dir=tmp_path / "backups")
    app = create_app(root)
    return {"root": root, "app": app, "tmp_path": tmp_path}


@pytest.fixture
def client(tmp_path, monkeypatch):
    """开启写保护 + 开启功能开关的客户端。"""
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    monkeypatch.setenv("NAIL_MEDIA_EDITING_ENABLED", "1")
    root = tmp_path / "media-library"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
    migration.migrate(root / "catalog.sqlite3", root=root, backup_dir=tmp_path / "backups")
    app = create_app(root)
    sha = add_asset(root)
    client = TestClient(app)
    recipe = client.post("/api/editing/recipes", json={"name": "基础", "recipe": RECIPE},
                         headers=ORIGIN).json()
    return {"client": client, "root": root, "sha": sha, "recipe": recipe,
            "app": app, "tmp_path": tmp_path}


def post(client, path, body=None, headers=None):
    return client.post(path, json=body if body is not None else {}, headers=headers or ORIGIN)


# --- 能力与开关 -----------------------------------------------------------

def test_capabilities_is_readable_even_when_disabled(tmp_path, monkeypatch):
    monkeypatch.delenv("NAIL_MEDIA_EDITING_ENABLED", raising=False)
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    root = tmp_path / "library"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
    migration.migrate(root / "catalog.sqlite3", root=root, backup_dir=tmp_path / "b")
    client = TestClient(create_app(root))
    response = client.get("/api/editing/capabilities")
    assert response.status_code == 200
    body = response.json()
    assert body["enabled"] is False
    assert {tool["id"] for tool in body["tools"]} == {
        "quality_inspect", "crop", "resize", "sharpen", "denoise", "super_resolution",
        "watermark_removal", "text_removal", "smart_crop", "background_blur",
        "background_remove", "display_export"}
    for tool in body["tools"]:
        assert {"id", "version", "available"} <= set(tool)
        if not tool["available"]:
            assert tool["reason"]


def test_feature_off_returns_503_for_every_other_endpoint(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    monkeypatch.setenv("NAIL_MEDIA_EDITING_ENABLED", "0")
    root = tmp_path / "library"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
    migration.migrate(root / "catalog.sqlite3", root=root, backup_dir=tmp_path / "b")
    client = TestClient(create_app(root))
    checks = [
        ("GET", "/api/editing/recipes", None),
        ("GET", "/api/editing/tasks", None),
        ("GET", "/api/editing/tasks/abc", None),
        ("GET", "/api/editing/assets/" + "a" * 64 + "/derivatives", None),
        ("GET", "/api/editing/derivatives", None),
        ("GET", "/api/editing/derivatives/abc/image", None),
        ("POST", "/api/editing/recipes", {"name": "x", "recipe": RECIPE}),
    ]
    for method, path, body in checks:
        response = (client.get(path) if method == "GET"
                    else client.post(path, json=body, headers=ORIGIN))
        assert response.status_code == 503, (method, path, response.text)
        assert response.json()["detail"]["code"] == "FEATURE_DISABLED"
    assert client.get("/api/editing/capabilities").json()["enabled"] is False
    # 既有接口不受影响
    assert client.get("/api/health").status_code == 200


def test_env_flag_values(monkeypatch):
    from nail_media.service.editing.editing_service import feature_enabled

    for value, expected in (("1", True), ("true", True), ("on", True), ("yes", True),
                            ("0", False), ("false", False), ("off", False)):
        monkeypatch.setenv("NAIL_MEDIA_EDITING_ENABLED", value)
        assert feature_enabled() is expected, value


# --- 写保护 ---------------------------------------------------------------

def test_writes_require_env_and_allowed_origin(client, monkeypatch):
    http = client["client"]
    body = {"name": "x", "recipe": RECIPE}
    # 缺 Origin
    assert http.post("/api/editing/recipes", json=body).status_code == 403
    # 非法 Origin
    assert http.post("/api/editing/recipes", json=body,
                     headers={"Origin": "http://evil.example"}).status_code == 403
    # 关掉写开关
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "0")
    assert http.post("/api/editing/recipes", json=body, headers=ORIGIN).status_code == 403
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    assert http.post("/api/editing/recipes", json=body, headers=ORIGIN).status_code == 201
    # 写保护覆盖所有写接口
    for method, path, payload in (
        ("post", f"/api/editing/tasks", {"source_shas": [client["sha"]],
                                         "recipe_id": client["recipe"]["id"],
                                         "request_key": "k"}),
        ("post", "/api/editing/tasks/x/cancel", {}),
        ("post", "/api/editing/runs/x/retry", {"request_key": "k"}),
        ("post", "/api/editing/derivatives/x/review", {"decision": "APPROVED"}),
    ):
        monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "0")
        assert getattr(http, method)(path, json=payload, headers=ORIGIN).status_code == 403
        monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    # 读接口不需要写开关
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "0")
    assert http.get("/api/editing/tasks").status_code == 200


# --- 方案 -----------------------------------------------------------------

def test_create_recipe_returns_201_and_rejects_unknown_or_invalid(client):
    http = client["client"]
    created = http.post("/api/editing/recipes", json={"name": "基础", "recipe": RECIPE},
                        headers=ORIGIN)
    assert created.status_code == 201
    body = created.json()
    assert set(body) == {"id", "name", "version", "recipe", "created_at"}
    assert body["name"] == "基础"
    assert body["version"] == 2 and body["recipe"] == RECIPE       # fixture 已建 v1

    extra = http.post("/api/editing/recipes",
                      json={"name": "x", "recipe": RECIPE, "unexpected": 1}, headers=ORIGIN)
    assert extra.status_code == 422
    bad = http.post("/api/editing/recipes", json={"name": "x", "recipe": {"recipe_version": "1.0",
                                                                          "steps": []}}, headers=ORIGIN)
    assert bad.status_code == 422
    assert bad.json()["detail"]["code"] == "INVALID" and bad.json()["detail"]["retryable"] is False
    missing_export = http.post("/api/editing/recipes", headers=ORIGIN, json={
        "name": "x", "recipe": {"recipe_version": "1.0",
                                "steps": [{"tool": "quality_inspect", "params": {}}]}})
    assert missing_export.status_code == 422
    empty_name = http.post("/api/editing/recipes", json={"name": "", "recipe": RECIPE},
                           headers=ORIGIN)
    assert empty_name.status_code == 422


def test_list_recipes_pagination_and_bounds(client):
    http = client["client"]
    for index in range(3):
        post(http, "/api/editing/recipes", {"name": f"方案{index}", "recipe": RECIPE})
    page = http.get("/api/editing/recipes", params={"limit": 2, "offset": 0}).json()
    assert page["total"] == 4 and len(page["items"]) == 2
    assert page["limit"] == 2 and page["offset"] == 0
    assert len(http.get("/api/editing/recipes", params={"limit": 2, "offset": 2}).json()["items"]) == 2
    assert http.get("/api/editing/recipes", params={"limit": 0}).status_code == 422
    assert http.get("/api/editing/recipes", params={"limit": 101}).status_code == 422
    assert http.get("/api/editing/recipes", params={"offset": -1}).status_code == 422


# --- 任务 -----------------------------------------------------------------

def test_create_task_returns_202_and_is_idempotent(client):
    http = client["client"]
    body = {"source_shas": [client["sha"]], "recipe_id": client["recipe"]["id"],
            "request_key": "ui-1"}
    first = post(http, "/api/editing/tasks", body)
    assert first.status_code == 202
    created = first.json()
    assert set(created) >= {"id", "status", "runs"}
    assert created["status"] == "QUEUED" and len(created["runs"]) == 1

    replay = post(http, "/api/editing/tasks", body)
    assert replay.status_code == 202 and replay.json()["id"] == created["id"]
    assert replay.json()["created"] is False

    conflict = post(http, "/api/editing/tasks", {**body, "source_shas": [add_asset(client["root"], seed=8)]})
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "CONFLICT"

    forced = post(http, "/api/editing/tasks", {**body, "request_key": "ui-2", "force": True})
    assert forced.status_code == 202 and forced.json()["id"] != created["id"]


def test_create_task_validation_errors(client):
    http = client["client"]
    good = {"source_shas": [client["sha"]], "recipe_id": client["recipe"]["id"],
            "request_key": "valid"}
    assert post(http, "/api/editing/tasks", {**good, "extra": 1}).status_code == 422
    assert post(http, "/api/editing/tasks", {**good, "source_shas": []}).status_code == 422
    assert post(http, "/api/editing/tasks",
                {**good, "source_shas": ["a" * 64] * 101}).status_code == 422
    assert post(http, "/api/editing/tasks", {**good, "source_shas": ["bad-sha"]}).status_code == 422
    unknown_recipe = post(http, "/api/editing/tasks", {**good, "recipe_id": "nope"})
    assert unknown_recipe.status_code == 404
    assert unknown_recipe.json()["detail"]["code"] == "NOT_FOUND"
    assert post(http, "/api/editing/tasks", {**good, "request_key": ""}).status_code == 422
    missing_asset = post(http, "/api/editing/tasks", {**good, "source_shas": ["f" * 64]})
    assert missing_asset.status_code == 422


def test_get_task_detail_and_404(client):
    http = client["client"]
    task = post(http, "/api/editing/tasks", {
        "source_shas": [client["sha"]], "recipe_id": client["recipe"]["id"],
        "request_key": "detail"}).json()
    detail = http.get(f"/api/editing/tasks/{task['id']}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["id"] == task["id"] and body["status"] == "QUEUED"
    assert len(body["runs"]) == 1 and body["runs"][0]["source_sha"] == client["sha"]
    assert body["runs"][0]["steps"] == []
    missing = http.get("/api/editing/tasks/does-not-exist")
    assert missing.status_code == 404 and missing.json()["detail"]["code"] == "NOT_FOUND"


def test_list_tasks_filters_and_pagination(client):
    http = client["client"]
    for index in range(2):
        post(http, "/api/editing/tasks", {
            "source_shas": [client["sha"]], "recipe_id": client["recipe"]["id"],
            "request_key": f"list-{index}", "force": True})
    listing = http.get("/api/editing/tasks", params={"limit": 1}).json()
    assert listing["total"] == 2 and len(listing["items"]) == 1
    assert http.get("/api/editing/tasks", params={"status": "QUEUED"}).json()["total"] == 2
    assert http.get("/api/editing/tasks", params={"status": "SUCCEEDED"}).json()["total"] == 0
    bad = http.get("/api/editing/tasks", params={"status": "BOGUS"})
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "INVALID"


def test_cancel_task_202_then_409_when_terminal(client):
    http = client["client"]
    task = post(http, "/api/editing/tasks", {
        "source_shas": [client["sha"]], "recipe_id": client["recipe"]["id"],
        "request_key": "cancel-me"}).json()
    cancelled = post(http, f"/api/editing/tasks/{task['id']}/cancel", {})
    assert cancelled.status_code == 202 and cancelled.json()["cancel_requested"] == 1
    # 未知字段拒绝
    assert post(http, f"/api/editing/tasks/{task['id']}/cancel", {"why": "no"}).status_code == 422
    executor.execute_run(client["root"], task["runs"][0])
    again = post(http, f"/api/editing/tasks/{task['id']}/cancel", {})
    assert again.status_code == 409 and again.json()["detail"]["code"] == "CONFLICT"
    assert post(http, "/api/editing/tasks/missing/cancel", {}).status_code == 404


def test_retry_run_requires_failed_or_cancelled(client):
    http = client["client"]
    task = post(http, "/api/editing/tasks", {
        "source_shas": [client["sha"]], "recipe_id": client["recipe"]["id"],
        "request_key": "retry-api"}).json()
    run_id = task["runs"][0]
    queued = post(http, f"/api/editing/runs/{run_id}/retry", {"request_key": "r1"})
    assert queued.status_code == 409                     # QUEUED 不能重试
    assert post(http, f"/api/editing/runs/{run_id}/retry", {"request_key": "r1", "x": 1}).status_code == 422
    post(http, f"/api/editing/tasks/{task['id']}/cancel", {})
    executor.execute_run(client["root"], run_id)         # 变成 CANCELLED
    retried = post(http, f"/api/editing/runs/{run_id}/retry", {"request_key": "r2"})
    assert retried.status_code == 202
    assert retried.json()["status"] == "QUEUED" and retried.json()["id"] != run_id
    # 任务从终态 CANCELLED 回到 QUEUED，旧的取消意图被清掉（新运行不会被立刻取消）
    task_after = http.get(f"/api/editing/tasks/{task['id']}").json()
    assert task_after["status"] == "QUEUED" and task_after["cancel_requested"] == 0
    assert post(http, "/api/editing/runs/missing/retry", {"request_key": "r3"}).status_code == 404


# --- 成品、图片与审核 -----------------------------------------------------

def run_task_to_success(client):
    http = client["client"]
    task = post(http, "/api/editing/tasks", {
        "source_shas": [client["sha"]], "recipe_id": client["recipe"]["id"],
        "request_key": "run-" + client["sha"][:6]}).json()
    result = executor.execute_run(client["root"], task["runs"][0])
    assert result["status"] == "SUCCEEDED", result
    return task, result["derivative_id"]


def test_derivatives_list_and_bounds(client):
    _, derivative_id = run_task_to_success(client)
    http = client["client"]
    listing = http.get(f"/api/editing/assets/{client['sha']}/derivatives").json()
    assert listing["total"] == 1 and listing["items"][0]["id"] == derivative_id
    assert listing["items"][0]["review_status"] == "PENDING"
    assert listing["items"][0]["quality_report"]["ok"] is True
    assert http.get(f"/api/editing/assets/{client['sha']}/derivatives",
                    params={"limit": 0}).status_code == 422
    assert http.get("/api/editing/assets/not-a-sha/derivatives").status_code == 422
    empty = http.get(f"/api/editing/assets/{'b' * 64}/derivatives").json()
    assert empty["total"] == 0 and empty["items"] == []


def test_derivative_image_serves_bytes_and_blocks_traversal(client, tmp_path):
    _, derivative_id = run_task_to_success(client)
    http = client["client"]
    response = http.get(f"/api/editing/derivatives/{derivative_id}/image")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/webp")
    assert response.content[:4] == b"RIFF"               # WebP 容器头
    assert http.get("/api/editing/derivatives/missing/image").status_code == 404

    # 篡改登记路径为逃逸路径 / symlink：都必须 404（只认 root/derivatives 内真实文件）
    db = client["root"] / "catalog.sqlite3"
    with sqlite3.connect(db) as con:
        con.execute("UPDATE asset_derivative SET local_path=? WHERE id=?",
                    ("../outside.webp", derivative_id))
    assert http.get(f"/api/editing/derivatives/{derivative_id}/image").status_code == 404

    outside = tmp_path / "outside.webp"
    Image.new("RGB", (8, 8)).save(outside, format="WEBP")
    link = client["root"] / "derivatives" / "link.webp"
    link.parent.mkdir(parents=True, exist_ok=True)
    if link.exists() or link.is_symlink():
        link.unlink()
    link.symlink_to(outside)
    with sqlite3.connect(db) as con:
        con.execute("UPDATE asset_derivative SET local_path=? WHERE id=?",
                    ("derivatives/link.webp", derivative_id))
    assert http.get(f"/api/editing/derivatives/{derivative_id}/image").status_code == 404


def test_review_endpoint_states_and_validation(client):
    _, derivative_id = run_task_to_success(client)
    http = client["client"]
    without_reason = post(http, f"/api/editing/derivatives/{derivative_id}/review",
                          {"decision": "REJECTED"})
    assert without_reason.status_code == 422
    assert without_reason.json()["detail"]["code"] == "INVALID"
    assert post(http, f"/api/editing/derivatives/{derivative_id}/review",
                {"decision": "MAYBE"}).status_code == 422
    assert post(http, f"/api/editing/derivatives/{derivative_id}/review",
                {"decision": "APPROVED", "unknown": 1}).status_code == 422
    rejected = post(http, f"/api/editing/derivatives/{derivative_id}/review",
                    {"decision": "REJECTED", "reason": "构图不佳"})
    assert rejected.status_code == 200
    assert rejected.json()["review_status"] == "REJECTED"
    assert rejected.json()["review_reason"] == "构图不佳"
    approved = post(http, f"/api/editing/derivatives/{derivative_id}/review",
                    {"decision": "APPROVED"})
    assert approved.status_code == 200 and approved.json()["review_status"] == "APPROVED"
    assert approved.json()["reviewed_at"].endswith("+00:00")
    assert post(http, "/api/editing/derivatives/missing/review",
                {"decision": "APPROVED"}).status_code == 404


def test_review_is_blocked_while_publishing(client):
    _, derivative_id = run_task_to_success(client)
    http = client["client"]
    publications = EditingPublications(client["root"] / "catalog.sqlite3")
    publications.create(
        derivative_id, "cloud_" + client["sha"][:12], 0,
        old_url="https://x.cos.myqcloud.com/nails/" + client["sha"] + ".jpg",
        new_url="https://x.cos.myqcloud.com/nails/derivatives/" + client["sha"] + "/out.webp",
        object_key="nails/derivatives/" + client["sha"] + "/out.webp",
        expected_manifest_sha="a" * 64, backup_path="backups/works.json")
    blocked = post(http, f"/api/editing/derivatives/{derivative_id}/review",
                   {"decision": "REJECTED", "reason": "改主意"})
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "CONFLICT"


# --- 契约与回归 -----------------------------------------------------------

def test_editing_routes_are_registered_and_openapi_grew_by_eleven(client):
    http = client["client"]
    paths = http.get("/openapi.json").json()["paths"]
    editing = [path for path in paths if path.startswith("/api/editing")]
    # E06 注册 9 条路径 / 11 个操作；E07 追加 publish + rollback；E13 追加列表 → 15 条路径；
    # 二期 A07 追加 models 与 plans（create/get/confirm）→ 19 条路径
    assert len(editing) == 19
    operations = [(method.upper(), path) for path, item in paths.items()
                  for method in item if method in ("get", "post", "put", "patch", "delete")]
    # DEPLOY-BR-003 追加 GET /api/ai/status → 71；二期 A07 追加 4 个操作 → 75；云端对账追加 2 个操作 → 77
    assert len(operations) == 77
    assert ("GET", "/api/editing/models") in operations
    assert ("POST", "/api/editing/plans") in operations
    assert ("GET", "/api/editing/plans/{plan_id}") in operations
    assert ("POST", "/api/editing/plans/{plan_id}/confirm") in operations
    assert ("POST", "/api/editing/derivatives/{derivative_id}/publish") in operations
    assert ("POST", "/api/editing/publications/{publication_id}/rollback") in operations
    assert ("POST", "/api/editing/tasks/{task_id}/cancel") in operations
    assert ("GET", "/api/editing/derivatives/{derivative_id}/image") in operations


def test_structured_errors_never_leak_tracebacks(client):
    http = client["client"]
    for response in (
        http.get("/api/editing/tasks/missing"),
        post(http, "/api/editing/tasks", {"source_shas": [client["sha"]],
                                          "recipe_id": "missing", "request_key": "k"}),
    ):
        detail = response.json()["detail"]
        assert set(detail) == {"code", "message", "retryable"}
        assert "Traceback" not in detail["message"]
        assert isinstance(detail["retryable"], bool)


def test_existing_endpoints_still_work_with_editing_enabled(client):
    http = client["client"]
    assert http.get("/api/health").status_code == 200
    assert http.get("/api/assets", params={"limit": 1}).status_code == 200
    assert http.get("/api/statistics").status_code == 200
    assert http.get("/api/tag-dictionary").status_code == 200
    assert http.get("/api/pipeline").status_code == 200
