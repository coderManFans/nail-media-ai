"""EDIT1-BR-013：素材列表只读筛选已批准加工成品（GET /api/editing/derivatives）。

用真 FastAPI TestClient + tmp_path 隔离库；不碰生产库、不联网、不发布云端。
"""
from __future__ import annotations

import hashlib
import io
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from nail_media.api.application import create_app
from nail_media.repository import editing_migration as migration
from nail_media.service.editing import executor

ORIGIN = {"Origin": "http://localhost:5173"}
RECIPE = {
    "recipe_version": "1.0",
    "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "sharpen", "params": {"amount": 0.4}},
        {"tool": "display_export", "params": {"format": "webp", "quality": 85, "max_side": 512}},
    ],
}


def textured_bytes(seed=5) -> bytes:
    import numpy as np

    rng = np.random.default_rng(seed)
    base = np.linspace(20, 210, 64, dtype="float32")[None, :, None]
    noise = rng.normal(0, 6, size=(64, 64, 1)).astype("float32")
    canvas = np.clip(np.repeat(base, 64, axis=0) + noise, 0, 255).astype("uint8")
    buffer = io.BytesIO()
    Image.fromarray(np.repeat(canvas, 3, axis=2)).save(buffer, format="PNG")
    return buffer.getvalue()


def add_asset(root: Path, seed: int) -> str:
    data = textured_bytes(seed)
    sha = hashlib.sha256(data).hexdigest()
    (root / "images").mkdir(parents=True, exist_ok=True)
    (root / "images" / f"{sha}.png").write_bytes(data)
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("INSERT OR REPLACE INTO crawler_assets (sha256, phash, payload) VALUES (?,?,?)",
                    (sha, "00", json.dumps({"path": str(root / "images" / f"{sha}.png")})))
    return sha


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    monkeypatch.setenv("NAIL_MEDIA_EDITING_ENABLED", "1")
    root = tmp_path / "media-library"
    root.mkdir()
    (root / "catalog.sqlite3").parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
    migration.migrate(root / "catalog.sqlite3", root=root, backup_dir=tmp_path / "backups")
    http = TestClient(create_app(root))
    shas = [add_asset(root, seed) for seed in (5, 6, 7)]
    recipe = http.post("/api/editing/recipes", json={"name": "素材列表测试方案", "recipe": RECIPE},
                       headers=ORIGIN).json()
    return {"http": http, "root": root, "shas": shas, "recipe": recipe}


def make_derivative(http, sha: str, key: str) -> str:
    task = http.post("/api/editing/tasks", json={
        "source_shas": [sha], "recipe_id": None, "request_key": key}, headers=ORIGIN)
    return task


def run_one(env, idx: int) -> str:
    http, sha, recipe = env["http"], env["shas"][idx], env["recipe"]
    task = http.post("/api/editing/tasks", json={
        "source_shas": [sha], "recipe_id": recipe["id"], "request_key": f"k-{idx}"},
        headers=ORIGIN).json()
    result = executor.execute_run(env["root"], task["runs"][0])
    assert result["status"] == "SUCCEEDED", result
    return result["derivative_id"]


def review(http, derivative_id: str, decision: str, reason: str | None = None):
    body = {"decision": decision}
    if reason is not None:
        body["reason"] = reason
    response = http.post(f"/api/editing/derivatives/{derivative_id}/review",
                         json=body, headers=ORIGIN)
    assert response.status_code == 200, response.text
    return response.json()


def test_default_list_only_returns_approved_with_metadata(env):
    http = env["http"]
    approved = run_one(env, 0)
    pending = run_one(env, 1)
    rejected = run_one(env, 2)
    review(http, approved, "APPROVED")
    review(http, rejected, "REJECTED", "构图不佳")

    # 默认列表：仅已批准，含结构化字段
    listing = http.get("/api/editing/derivatives").json()
    assert listing["total"] == 1
    assert listing["limit"] == 20 and listing["offset"] == 0
    item = listing["items"][0]
    assert item["id"] == approved
    assert item["review_status"] == "APPROVED"
    assert item["source_sha"] == env["shas"][0]
    assert item["version"] == 1 and item["width"] > 0 and item["height"] > 0
    assert item["recipe_name"] == "素材列表测试方案"
    assert item["reviewed_at"] and item["reviewed_at"].endswith("+00:00")
    assert item["publication_status"] is None
    assert pending not in {row["id"] for row in listing["items"]}
    assert rejected not in {row["id"] for row in listing["items"]}

    # 按审核状态过滤：仍可只读查询待审核/已拒绝
    pending_list = http.get("/api/editing/derivatives", params={"review_status": "PENDING"}).json()
    assert [row["id"] for row in pending_list["items"]] == [pending]
    rejected_list = http.get("/api/editing/derivatives", params={"review_status": "REJECTED"}).json()
    assert [row["id"] for row in rejected_list["items"]] == [rejected]
    assert rejected_list["items"][0]["review_reason"] == "构图不佳"

    # 已批准成品图片仍可正常读取
    image = http.get(f"/api/editing/derivatives/{approved}/image")
    assert image.status_code == 200 and image.content[:4] == b"RIFF"


def test_filters_pagination_and_validation(env):
    http = env["http"]
    first = run_one(env, 0)
    second = run_one(env, 1)
    review(http, first, "APPROVED")
    review(http, second, "APPROVED")

    params = {"review_status": "APPROVED", "limit": 1, "offset": 0}
    page1 = http.get("/api/editing/derivatives", params=params).json()
    page2 = http.get("/api/editing/derivatives", params={**params, "offset": 1}).json()
    assert page1["total"] == 2 and page2["total"] == 2
    ids = {page1["items"][0]["id"], page2["items"][0]["id"]}
    assert ids == {first, second}

    by_source = http.get("/api/editing/derivatives",
                         params={"source_sha": env["shas"][0]}).json()
    assert by_source["total"] == 1 and by_source["items"][0]["id"] == first
    other = http.get("/api/editing/derivatives",
                     params={"source_sha": "c" * 64}).json()
    assert other["total"] == 0 and other["items"] == []

    assert http.get("/api/editing/derivatives", params={"limit": 0}).status_code == 422
    assert http.get("/api/editing/derivatives", params={"limit": 101}).status_code == 422
    assert http.get("/api/editing/derivatives", params={"offset": -1}).status_code == 422
    bad_status = http.get("/api/editing/derivatives", params={"review_status": "ALL"})
    assert bad_status.status_code == 422
    assert bad_status.json()["detail"]["code"] == "INVALID"
    bad_sha = http.get("/api/editing/derivatives", params={"source_sha": "not-a-sha"})
    assert bad_sha.status_code == 422


def test_endpoint_is_read_only_and_feature_gated(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    monkeypatch.setenv("NAIL_MEDIA_EDITING_ENABLED", "0")
    root = tmp_path / "library"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
    migration.migrate(root / "catalog.sqlite3", root=root, backup_dir=tmp_path / "b")
    http = TestClient(create_app(root))
    disabled = http.get("/api/editing/derivatives")
    assert disabled.status_code == 503
    assert disabled.json()["detail"]["code"] == "FEATURE_DISABLED"
    # 只读 GET：不提供写入方法
    assert http.post("/api/editing/derivatives", json={}, headers=ORIGIN).status_code == 405


def test_list_has_no_side_effects_on_source_assets(env):
    http = env["http"]
    approved = run_one(env, 0)
    review(http, approved, "APPROVED")
    before = (env["root"] / "catalog.sqlite3").stat().st_size
    listing = http.get("/api/editing/derivatives").json()
    assert listing["total"] == 1
    assert (env["root"] / "catalog.sqlite3").stat().st_size == before
    with sqlite3.connect(env["root"] / "catalog.sqlite3") as con:
        assert con.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0] == 3
        # 成品仍只在 derivatives/ 内，不复制进 images/
        images = sorted(p.name for p in (env["root"] / "images").glob("*.png"))
        assert len(images) == 3
