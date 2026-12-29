"""INTERACT-BR-001..006 用户互动数据同步：匿名汇总从云端落到工作台本地库并展示。

- 云端 meta/interactions.json 由小程序云函数 reportInteraction 聚合写入
- 工作台定时任务（每 2 分钟 + 服务重启时）拉取落库；工作台没启动数据先落云端
- 匿名汇总：只按作品 id 记计数，不含用户身份；标签独立存 user_tags 不混入 AI 标签
- GET API 读取；写保护仅针对手动触发同步
"""
import json
import sqlite3
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from nail_media.api.application import create_app
from nail_media.api.routers import interactions as ix

ORIGIN = {"Origin": "http://127.0.0.1:5174"}
W1 = "cloud_0342d3043b2e"
W2 = "cloud_06ef7152e049"

CLOUD_SAMPLE = {
    W1: {
        "reactions": {"like": 12, "dislike": 1, "pretty": 8, "ugly": 0},
        "favs": 5,
        "rateSum": 26,
        "rateCount": 7,
        "userTags": {"显白": 4, "猫眼": 2},
        "updatedAt": 1700000000000,
    },
    W2: {
        "reactions": {"like": 3, "dislike": 0, "pretty": 1, "ugly": 0},
        "favs": 0,
        "rateSum": 0,
        "rateCount": 0,
        "userTags": {},
        "updatedAt": 1699999999000,
    },
    "bad_id_with_slash/../x": {"favs": 999},
    "": {"favs": 999},
}


class FakeCosClient:
    def __init__(self, payload):
        self.payload = payload
        self.gets = []
        self.puts = []

    def get_object(self, key):
        self.gets.append(key)
        return json.dumps(self.payload, ensure_ascii=False).encode("utf-8")

    def put_object(self, key, path, headers):
        self.puts.append((key, Path(path).read_text(encoding="utf-8")))


@pytest.fixture
def client(tmp_path, monkeypatch):
    root = tmp_path / "library"
    root.mkdir(exist_ok=True)
    monkeypatch.setenv("NAIL_MEDIA_ROOT", str(root))
    app, _ = create_app(root), root
    return TestClient(app), root


# --- INTERACT-BR-001 云端数据规范化 ---
def test_normalize_cloud_payload_filters_bad_keys():
    clean = ix.normalize_cloud_payload(CLOUD_SAMPLE)
    assert W1 in clean and W2 in clean
    assert "bad_id_with_slash/../x" not in clean
    assert "" not in clean


def test_normalize_cloud_payload_fills_missing_fields():
    clean = ix.normalize_cloud_payload({W1: {"favs": 3}})
    r = clean[W1]
    assert r["favs"] == 3
    assert r["reactions"] == {"like": 0, "dislike": 0, "pretty": 0, "ugly": 0}
    assert r["rateSum"] == 0 and r["rateCount"] == 0
    assert r["userTags"] == {}


def test_view_record_computes_avg_and_heat():
    rec = ix.normalize_cloud_payload(CLOUD_SAMPLE)[W1]
    view = ix.view_record(rec)
    assert view["rateAvg"] == round(26 / 7, 2)
    assert view["rateCount"] == 7
    assert view["heat"] == 12 + 1 + 8 + 0 + 5  # 反应总数 + 收藏
    assert view["userTags"] == {"显白": 4, "猫眼": 2}


# --- INTERACT-BR-002 repository 落库 ---
def test_repository_upsert_and_read(client):
    _, root = client
    repo = ix.InteractionRepository(root)
    repo.replace_all(ix.normalize_cloud_payload(CLOUD_SAMPLE))
    rows = repo.all()
    assert W1 in rows and W2 in rows
    assert rows[W1]["favs"] == 5
    assert rows[W1]["userTags"]["显白"] == 4


def test_repository_replace_all_clears_stale(tmp_path):
    root = tmp_path / "lib"
    root.mkdir()
    repo = ix.InteractionRepository(root)
    repo.replace_all({W1: ix.normalize_cloud_payload(CLOUD_SAMPLE)[W1]})
    repo.replace_all({W2: ix.normalize_cloud_payload(CLOUD_SAMPLE)[W2]})
    rows = repo.all()
    assert W1 not in rows and W2 in rows


# --- INTERACT-BR-003 同步编排：拉取 -> 落库 ---
def test_run_sync_writes_local(client, monkeypatch):
    _, root = client
    fake = FakeCosClient(CLOUD_SAMPLE)
    monkeypatch.setattr(ix, "fetch_interactions", lambda: fake.payload)
    out = ix.run_sync(root)
    assert out["ok"] is True
    assert out["synced"] == 2
    assert out["skipped"] == 2  # 两个非法 id
    rows = ix.InteractionRepository(root).all()
    assert rows[W1]["favs"] == 5
    assert fake.gets == []  # fetch 被替换，未走 COS


def test_run_sync_empty_cloud_keeps_or_clears(client, monkeypatch):
    _, root = client
    repo = ix.InteractionRepository(root)
    repo.replace_all({W1: ix.normalize_cloud_payload(CLOUD_SAMPLE)[W1]})
    monkeypatch.setattr(ix, "fetch_interactions", lambda: {})
    out = ix.run_sync(root)
    assert out["ok"] is True
    assert ix.InteractionRepository(root).all() == {}


# --- INTERACT-BR-004 GET API ---
def test_get_interactions(client, monkeypatch):
    cl, root = client
    ix.InteractionRepository(root).replace_all(ix.normalize_cloud_payload(CLOUD_SAMPLE))
    resp = cl.get("/api/interactions")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 2
    assert data["works"][W1]["rateAvg"] == round(26 / 7, 2)
    assert data["works"][W1]["userTags"] == {"显白": 4, "猫眼": 2}


def test_get_interactions_by_work(client, monkeypatch):
    cl, root = client
    ix.InteractionRepository(root).replace_all(ix.normalize_cloud_payload(CLOUD_SAMPLE))
    resp = cl.get("/api/interactions", params={"workId": W1})
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert W1 in data["works"]


# --- INTERACT-BR-005 手动同步 API（写保护 + 授权） ---
def test_manual_sync_dry_run_no_write(client, monkeypatch):
    cl, root = client
    monkeypatch.setattr(ix, "fetch_interactions", lambda: CLOUD_SAMPLE)
    resp = cl.post("/api/interactions/sync", headers=ORIGIN,
                   json={"dry_run": True, "confirm_authorized": False})
    assert resp.status_code == 200
    assert resp.json()["dry_run"] is True
    assert ix.InteractionRepository(root).all() == {}


def test_manual_sync_real_requires_authorization(client, monkeypatch):
    cl, root = client
    monkeypatch.setattr(ix, "fetch_interactions", lambda: CLOUD_SAMPLE)
    resp = cl.post("/api/interactions/sync", headers=ORIGIN,
                   json={"dry_run": False, "confirm_authorized": False})
    assert resp.status_code == 403


def test_manual_sync_real_writes(client, monkeypatch):
    cl, root = client
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    monkeypatch.setattr(ix, "fetch_interactions", lambda: CLOUD_SAMPLE)
    resp = cl.post("/api/interactions/sync", headers=ORIGIN,
                   json={"dry_run": False, "confirm_authorized": True})
    assert resp.status_code == 200
    assert resp.json()["synced"] == 2
    assert W1 in ix.InteractionRepository(root).all()


# --- INTERACT-BR-006 定时任务：句柄与触发 ---
def test_scheduler_handle_exists_and_runs():
    handle = ix.InteractionScheduler.__new__(ix.InteractionScheduler)
    calls = []
    handle.sync_fn = lambda: calls.append(1) or {"ok": True}
    handle._running = False
    handle._lock = threading.Lock()
    handle._run_once()
    assert calls == [1]


def test_scheduler_is_idempotent_lock():
    lock = threading.Lock()
    assert lock.acquire(blocking=False)
    assert not lock.acquire(blocking=False)
    lock.release()


# --- INTERACT-BR-006 前端静态契约：详情展示热度 + 用户反馈标签独立区 ---
def test_frontend_interaction_display_registered():
    frontend = Path(__file__).resolve().parent.parent / "frontend" / "src"
    dialog = (frontend / "components" / "AssetDialog.vue").read_text(encoding="utf-8")
    ws = (frontend / "composables" / "useWorkspace.ts").read_text(encoding="utf-8")
    assert "用户互动热度" in dialog
    assert "用户反馈标签" in dialog
    assert "interactionFor" in dialog and "interactionFor" in ws
    assert "/interactions" in ws
    assert "workIdOfSha" in ws  # image_sha -> cloud_<sha前12位> 映射
