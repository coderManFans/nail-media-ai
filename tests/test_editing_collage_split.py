"""EDIT1-BR-016 拼图切图：自动/手动切分预览、人工核对确认后入库为新素材。

全部使用 tmp_path 临时素材库与合成拼图，不碰生产库、不联网、不写真实云端。
"""
from __future__ import annotations

import hashlib
import io
import json
import sqlite3
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from nail_media.api.application import create_app
from nail_media.common.production_lock import production_lock
from nail_media.repository import editing_migration as migration

ORIGIN = {"Origin": "http://localhost:5173"}
ROOT = Path(__file__).resolve().parents[1]


def made_tile(width: int, height: int, seed: int) -> Image.Image:
    rng = np.random.default_rng(seed)
    gradient = np.linspace(30, 220, width, dtype="float32")[None, :, None]
    noise = rng.normal(0, 22, size=(height, width, 3)).astype("float32")
    canvas = np.clip(gradient + noise + seed * 17, 0, 255).astype("uint8")
    return Image.fromarray(canvas, mode="RGB")


def collage_png(*, rows=2, cols=2, tile=(160, 120), gap=16, border=8,
                file_format="PNG") -> bytes:
    """合成多图拼接素材：白边/间隔 + 每格不同纹理，便于验证自动网格检测。"""
    width = border * 2 + cols * tile[0] + (cols - 1) * gap
    height = border * 2 + rows * tile[1] + (rows - 1) * gap
    canvas = Image.new("RGB", (width, height), (255, 255, 255))
    for row in range(rows):
        for col in range(cols):
            left = border + col * (tile[0] + gap)
            top = border + row * (tile[1] + gap)
            canvas.paste(made_tile(tile[0], tile[1], row * cols + col + 1), (left, top))
    buffer = io.BytesIO()
    canvas.save(buffer, format=file_format)
    return buffer.getvalue()


def add_asset(root: Path, data: bytes, *, ext="png") -> str:
    sha = hashlib.sha256(data).hexdigest()
    images = root / "images"
    images.mkdir(parents=True, exist_ok=True)
    target = images / f"{sha}.{ext}"
    target.write_bytes(data)
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("INSERT INTO crawler_assets (sha256, phash, payload) VALUES (?,?,?)",
                    (sha, "00", json.dumps({
                        "sha256": sha, "width": 1, "height": 1, "path": str(target)})))
    return sha


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    monkeypatch.setenv("NAIL_MEDIA_EDITING_ENABLED", "1")
    root = tmp_path / "media-library"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
    migration.migrate(root / "catalog.sqlite3", root=root, backup_dir=tmp_path / "backups")
    http = TestClient(create_app(root))
    data = collage_png()
    sha = add_asset(root, data)
    return {"root": root, "http": http, "sha": sha, "data": data}


def preview(http, sha, **overrides):
    body = {"source_sha": sha, "mode": "auto", "trim": False, **overrides}
    return http.post("/api/editing/splits/preview", json=body, headers=ORIGIN)


def test_auto_detect_preview_splits_collage_without_touching_source(env):
    http, sha, data = env["http"], env["sha"], env["data"]
    response = preview(http, sha)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert (payload["rows"], payload["cols"], payload["tile_count"]) == (2, 2, 4)
    assert [tile["index"] for tile in payload["tiles"]] == [0, 1, 2, 3]
    assert all(tile["width"] == 160 and tile["height"] == 120 for tile in payload["tiles"])
    plan_id = payload["plan_id"]

    # 预览图可读取且每张都是真实切图（尺寸 160x120，不是整张拼图）
    for tile in payload["tiles"]:
        image = http.get(tile["image_url"])
        assert image.status_code == 200
        assert image.headers["content-type"] == "image/png"
        with Image.open(io.BytesIO(image.content)) as opened:
            assert opened.size == (160, 120)

    # 原图未被修改；images/ 还未新增素材；预览只写在 splits/
    assert (env["root"] / "images" / f"{sha}.png").read_bytes() == data
    assert len(list((env["root"] / "images").glob("*.png"))) == 1
    with sqlite3.connect(env["root"] / "catalog.sqlite3") as con:
        assert con.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0] == 1
    plan = json.loads((env["root"] / "splits" / plan_id / "plan.json").read_text(encoding="utf-8"))
    assert plan["source_sha"] == sha and len(plan["tiles"]) == 4
    assert all(tile["box"][2] == 160 and tile["box"][3] == 120 for tile in plan["tiles"])


def test_manual_grid_trims_gutters_and_validates_parameters(env):
    http, sha = env["http"], env["sha"]
    response = preview(http, sha, mode="grid", rows=2, cols=2, trim=True)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["tile_count"] == 4
    # 白边与间隔被裁掉，切图回到每格真实内容尺寸
    assert all(tile["width"] == 160 and tile["height"] == 120 for tile in payload["tiles"])

    # 手动切图必须给行列；1x1 无意义；超上限拒绝
    assert preview(http, sha, mode="grid").status_code == 422
    assert preview(http, sha, mode="grid", rows=1, cols=1).status_code == 422
    assert preview(http, sha, mode="grid", rows=6, cols=6).status_code == 422
    assert preview(http, sha, mode="grid", rows=0, cols=2).status_code == 422
    assert preview(http, sha, mode="weird").status_code == 422
    assert preview(http, sha, extra_field=1).status_code == 422
    assert preview(http, "z" * 64).status_code == 422
    assert preview(http, "a" * 64).status_code == 404
    assert preview(http, sha, mode="auto", trim=True).status_code == 200


def test_auto_detect_reports_no_grid_and_too_small_tiles(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    monkeypatch.setenv("NAIL_MEDIA_EDITING_ENABLED", "1")
    root = tmp_path / "media-library"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
    migration.migrate(root / "catalog.sqlite3", root=root, backup_dir=tmp_path / "backups")
    http = TestClient(create_app(root))
    single = made_tile(320, 240, 9)
    buffer = io.BytesIO()
    single.save(buffer, format="PNG")
    sha = add_asset(root, buffer.getvalue())
    no_grid = preview(http, sha)
    assert no_grid.status_code == 422
    assert no_grid.json()["detail"]["code"] == "INVALID"
    assert "手动指定行列" in no_grid.json()["detail"]["message"]

    # 320x240 切成 5x5 后单张 64x48，小于最小边长 → 拒绝
    small = preview(http, sha, mode="grid", rows=5, cols=5, trim=False)
    assert small.status_code == 422
    assert "过小" in small.json()["detail"]["message"]


def test_auto_detect_does_not_split_single_photo_with_uniform_background_band(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    monkeypatch.setenv("NAIL_MEDIA_EDITING_ENABLED", "1")
    root = tmp_path / "media-library"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
    migration.migrate(root / "catalog.sqlite3", root=root, backup_dir=tmp_path / "backups")
    http = TestClient(create_app(root))
    # 单张照片：中间一条均匀的米色桌面背景带（非白色），不能被自动当成拼图分隔
    image = Image.new("RGB", (400, 300), (160, 140, 120))
    top = made_tile(400, 120, 3)
    bottom = made_tile(400, 160, 4)
    image.paste(top, (0, 0))
    image.paste(bottom, (0, 140))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    sha = add_asset(root, buffer.getvalue())
    response = preview(http, sha)
    assert response.status_code == 422
    assert "手动指定行列" in response.json()["detail"]["message"]


def test_commit_requires_review_confirmation_and_inserts_new_material_assets(env):
    http, sha, data = env["http"], env["sha"], env["data"]
    payload = preview(http, sha).json()
    plan_id = payload["plan_id"]

    # 没勾选“已核对”不能入库
    refused = http.post(f"/api/editing/splits/{plan_id}/commit",
                        json={"source_sha": sha, "tile_indexes": [0, 2], "confirm_reviewed": False},
                        headers=ORIGIN)
    assert refused.status_code == 422 and refused.json()["detail"]["code"] == "INVALID"
    assert http.post(f"/api/editing/splits/{plan_id}/commit",
                     json={"source_sha": sha, "tile_indexes": [], "confirm_reviewed": True},
                     headers=ORIGIN).status_code == 422
    with sqlite3.connect(env["root"] / "catalog.sqlite3") as con:
        assert con.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0] == 1

    committed = http.post(
        f"/api/editing/splits/{plan_id}/commit",
        json={"source_sha": sha, "tile_indexes": [0, 2], "confirm_reviewed": True}, headers=ORIGIN)
    assert committed.status_code == 200, committed.text
    result = committed.json()
    assert result["created_count"] == 2 and result["existing_count"] == 0
    assert [item["tile_index"] for item in result["assets"]] == [0, 2]
    assert all(item["created"] and not item["already_exists"] for item in result["assets"])

    new_shas = [item["image_sha"] for item in result["assets"]]
    assert len(set(new_shas)) == 2 and sha not in new_shas
    with sqlite3.connect(env["root"] / "catalog.sqlite3") as con:
        rows = dict(con.execute("SELECT sha256, payload FROM crawler_assets").fetchall())
    assert set(rows) == {sha, *new_shas}
    for item, expected_index in zip(result["assets"], (0, 2)):
        target = env["root"] / "images" / f"{item['image_sha']}.png"
        assert target.is_file()
        assert hashlib.sha256(target.read_bytes()).hexdigest() == item["image_sha"]
        meta = json.loads(rows[item["image_sha"]])
        assert meta["source"] == "collage_split"
        assert meta["split_source_sha"] == sha
        assert meta["split_plan_id"] == plan_id
        assert meta["split_tile_index"] == expected_index
        assert meta["width"] == 160 and meta["height"] == 120
        assert Path(meta["path"]) == target

    # 新素材出现在素材管理列表，状态为待打标
    listing = http.get("/api/assets").json()
    assert listing["total"] == 3
    assert {row["image_sha"] for row in listing["items"]} == {sha, *new_shas}
    assert len(list((env["root"] / "images").glob("*.png"))) == 3
    # 原图仍保持原始字节不变
    assert (env["root"] / "images" / f"{sha}.png").read_bytes() == data
    # 新素材图片接口可读取
    assert http.get(f"/api/images/{new_shas[0]}").status_code == 200

    # 重复提交同一批切图：幂等复用，不重复入库
    again = http.post(
        f"/api/editing/splits/{plan_id}/commit",
        json={"source_sha": sha, "tile_indexes": [0, 2], "confirm_reviewed": True}, headers=ORIGIN)
    assert again.status_code == 200
    assert again.json()["created_count"] == 0 and again.json()["existing_count"] == 2
    with sqlite3.connect(env["root"] / "catalog.sqlite3") as con:
        assert con.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0] == 3

    # 再次核对后可以补入其余切图
    extra = http.post(
        f"/api/editing/splits/{plan_id}/commit",
        json={"source_sha": sha, "tile_indexes": [1], "confirm_reviewed": True}, headers=ORIGIN)
    assert extra.status_code == 200 and extra.json()["created_count"] == 1


def test_commit_rejects_changed_source_and_invalid_plan_requests(env):
    http, sha = env["http"], env["sha"]
    payload = preview(http, sha).json()
    plan_id = payload["plan_id"]

    # plan_id 格式非法 / 不存在
    assert http.post("/api/editing/splits/not-a-plan/commit",
                     json={"source_sha": sha, "tile_indexes": [0], "confirm_reviewed": True},
                     headers=ORIGIN).status_code == 422
    assert http.post("/api/editing/splits/" + "f" * 32 + "/commit",
                     json={"source_sha": sha, "tile_indexes": [0], "confirm_reviewed": True},
                     headers=ORIGIN).status_code == 404
    assert http.get("/api/editing/splits/not-a-plan/tiles/0/image").status_code == 422
    assert http.get(f"/api/editing/splits/{plan_id}/tiles/99/image").status_code == 404
    assert http.post(f"/api/editing/splits/{plan_id}/commit",
                     json={"source_sha": sha, "tile_indexes": [99], "confirm_reviewed": True},
                     headers=ORIGIN).status_code == 422
    assert http.post(f"/api/editing/splits/{plan_id}/commit",
                     json={"source_sha": "b" * 64, "tile_indexes": [0], "confirm_reviewed": True},
                     headers=ORIGIN).status_code == 422

    # 预览后原图文件被改动：拒绝入库，避免切图与来源不一致
    original = env["root"] / "images" / f"{sha}.png"
    original.write_bytes(env["data"] + b"tampered")
    changed = http.post(
        f"/api/editing/splits/{plan_id}/commit",
        json={"source_sha": sha, "tile_indexes": [0], "confirm_reviewed": True}, headers=ORIGIN)
    assert changed.status_code == 409
    assert changed.json()["detail"]["code"] == "CONFLICT"
    with sqlite3.connect(env["root"] / "catalog.sqlite3") as con:
        assert con.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0] == 1


def test_collage_split_requires_writes_origin_and_feature_enabled(env, monkeypatch):
    http, sha = env["http"], env["sha"]
    assert http.post("/api/editing/splits/preview", json={"source_sha": sha}).status_code == 403
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "0")
    assert preview(http, sha).status_code == 403
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    monkeypatch.setenv("NAIL_MEDIA_EDITING_ENABLED", "0")
    disabled = preview(http, sha)
    assert disabled.status_code == 503 and disabled.json()["detail"]["code"] == "FEATURE_DISABLED"
    assert http.get("/api/editing/splits/" + "a" * 32 + "/tiles/0/image").status_code == 503


def test_commit_is_blocked_when_production_lock_is_held(env):
    http, sha = env["http"], env["sha"]
    plan_id = preview(http, sha).json()["plan_id"]
    with production_lock(env["root"]):
        blocked = http.post(
            f"/api/editing/splits/{plan_id}/commit",
            json={"source_sha": sha, "tile_indexes": [0], "confirm_reviewed": True}, headers=ORIGIN)
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "CONFLICT"
    with sqlite3.connect(env["root"] / "catalog.sqlite3") as con:
        assert con.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0] == 1


def test_frontend_collage_split_ui_contract():
    app = (ROOT / "frontend/src/views/Editing.vue").read_text(encoding="utf-8")
    component = (ROOT / "frontend/src/components/editing/CollageSplit.vue").read_text(encoding="utf-8")
    api = (ROOT / "frontend/src/api/editing.ts").read_text(encoding="utf-8")
    assert "CollageSplit" in app and "拼图切图" in app
    assert "预览" in component and "核对" in component
    assert "el-checkbox" in component and "confirmReviewed" in component
    assert "confirm_reviewed" in component and "tile_indexes" in component
    assert "previewCollageSplit" in api and "commitCollageSplit" in api
    assert "/editing/splits/preview" in api
    assert "来自原始 JSON" not in component
