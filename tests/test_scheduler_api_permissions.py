"""TASK-BR-005 API 层：调度启停必须过写入与来源校验。"""
import json

import pytest
from fastapi.testclient import TestClient

from nail_media.api.application import create_app
from nail_media.task import collection_admin

ORIGIN = {"Origin": "http://localhost:5173"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    config = tmp_path / "collection.json"
    config.write_text(json.dumps({"root": str(tmp_path / "library"),
                                  "tasks": [{"id": "t1", "name": "美甲", "platform": "baidu",
                                             "keyword": "美甲", "limit": 5, "interval_hours": 24,
                                             "enabled": True, "scheduled": True}]}), encoding="utf-8")
    (tmp_path / "library").mkdir()
    monkeypatch.setattr(collection_admin, "CONFIG", config)
    monkeypatch.setenv("NAIL_MEDIA_ROOT", str(tmp_path / "library"))
    return TestClient(create_app())


def test_start_requires_write_permission(client, monkeypatch):
    monkeypatch.delenv("NAIL_MEDIA_ENABLE_WRITES", raising=False)
    assert client.post("/api/collection/scheduler/start", headers=ORIGIN).status_code == 403


def test_start_requires_trusted_origin(client, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    assert client.post("/api/collection/scheduler/start",
                       headers={"Origin": "http://evil.test"}).status_code == 403


def test_status_is_read_only_even_without_writes(client, monkeypatch):
    monkeypatch.delenv("NAIL_MEDIA_ENABLE_WRITES", raising=False)
    assert client.get("/api/collection/scheduler").status_code == 200
