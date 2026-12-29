"""COS-BR-007：按本地内容类型删除云端非美甲成品图片。"""
from __future__ import annotations

import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "delete_non_finished_from_cloud",
        ROOT / "scripts" / "delete_non_finished_from_cloud.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SCRIPT = _load_script()

SHA_FINISHED = "1" * 64
SHA_MANUAL_FINISHED = "2" * 64
SHA_PROCESS = "3" * 64
SHA_PRODUCT = "4" * 64
SHA_UNRELATED = "5" * 64
SHA_UNKNOWN = "6" * 64
SHA_MISSING = "7" * 64
SHA_MANUAL_ONLY = "8" * 64


def _make_db(tmp_path: Path) -> Path:
    db = tmp_path / "catalog.sqlite3"
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE crawler_assets(sha256 TEXT PRIMARY KEY, payload TEXT)")
        con.execute("CREATE TABLE image_tags(image_sha TEXT, model TEXT, version TEXT, status TEXT, payload TEXT)")
        con.execute("CREATE TABLE manual_tags(image_sha TEXT PRIMARY KEY, payload TEXT)")
        records = {
            SHA_FINISHED: "finished",
            SHA_MANUAL_FINISHED: "process",
            SHA_PROCESS: "process",
            SHA_PRODUCT: "product",
            SHA_UNRELATED: "unrelated",
            SHA_UNKNOWN: "unknown",
        }
        for sha, ctype in records.items():
            con.execute("INSERT INTO crawler_assets VALUES (?,?)",
                        (sha, json.dumps({"path": f"{sha}.jpg"})))
            con.execute("INSERT INTO image_tags VALUES (?,?,?,?,?)",
                        (sha, "qwen2.5vl:7b", "v2", "success",
                         json.dumps({"content_type": ctype})))
        # 只有 crawler_assets、没有标签 → 视为 unknown
        con.execute("INSERT INTO crawler_assets VALUES (?,?)",
                    (SHA_MISSING, json.dumps({"path": f"{SHA_MISSING}.jpg"})))
        # 人工标签优先：AI 是 process，人工改为 finished
        con.execute("INSERT INTO manual_tags VALUES (?,?)",
                    (SHA_MANUAL_FINISHED, json.dumps({"content_type": "finished"})))
        # 仅人工标签存在（人工判定为 process）
        con.execute("INSERT INTO manual_tags VALUES (?,?)",
                    (SHA_MANUAL_ONLY, json.dumps({"content_type": "process"})))
    return db


class FakeClient:
    def __init__(self, keys):
        self.keys = list(keys)
        self.deleted = []
        self.fail_key = None

    def list_keys(self, prefix):
        return [k for k in self.keys if k.startswith(prefix)]

    def delete_object(self, key):
        if key == self.fail_key:
            raise RuntimeError("network down")
        self.deleted.append(key)


REMOTE_KEYS = [
    f"nails/{SHA_FINISHED}.jpg",
    f"nails/{SHA_MANUAL_FINISHED}.jpg",
    f"nails/{SHA_PROCESS}.jpg",
    f"nails/{SHA_PRODUCT}.png",
    f"nails/{SHA_UNRELATED}.jpg",
    f"nails/{SHA_UNKNOWN}.webp",
    f"nails/{SHA_MISSING}.jpg",
    f"nails/{SHA_MANUAL_ONLY}.jpg",
    "nails/derivatives/step1-abc.png",
    f"nails/{'9' * 64}.jpg",
    "meta/works.json",
]


def test_load_local_content_types_manual_priority_and_missing(tmp_path):
    db = _make_db(tmp_path)
    local = SCRIPT.load_local_content_types(str(db))
    assert local[SHA_FINISHED] == {"content_type": "finished", "source": "ai"}
    assert local[SHA_MANUAL_FINISHED] == {"content_type": "finished", "source": "manual"}
    assert local[SHA_PROCESS]["content_type"] == "process"
    assert local[SHA_PRODUCT]["content_type"] == "product"
    assert local[SHA_UNRELATED]["content_type"] == "unrelated"
    assert local[SHA_UNKNOWN]["content_type"] == "unknown"
    assert local[SHA_MISSING] == {"content_type": "unknown", "source": "missing"}
    assert local[SHA_MANUAL_ONLY]["content_type"] == "process"


def test_select_non_finished_keys_skips_finished_derivatives_and_remote_only(tmp_path):
    db = _make_db(tmp_path)
    local = SCRIPT.load_local_content_types(str(db))
    selected = SCRIPT.select_non_finished_keys(REMOTE_KEYS, local)
    assert set(selected["candidate_keys"]) == {
        f"nails/{SHA_PROCESS}.jpg",
        f"nails/{SHA_PRODUCT}.png",
        f"nails/{SHA_UNRELATED}.jpg",
        f"nails/{SHA_UNKNOWN}.webp",
        f"nails/{SHA_MISSING}.jpg",
        f"nails/{SHA_MANUAL_ONLY}.jpg",
    }
    assert selected["skipped_finished"] == 2
    assert selected["remote_unknown"] == 1
    assert selected["ignored_keys"] == 2  # derivative + meta/
    assert selected["breakdown"] == {
        "process": 2, "product": 1, "unrelated": 1, "unknown": 2}


def test_main_dry_run_lists_and_never_deletes(tmp_path, monkeypatch, capsys):
    db = _make_db(tmp_path)
    client = FakeClient(REMOTE_KEYS)
    monkeypatch.setattr(SCRIPT, "load_credentials_from_env",
                        lambda: type("C", (), {"bucket": "test-bucket"})())
    monkeypatch.setattr(SCRIPT, "make_cos_client", lambda creds: client)
    code = SCRIPT.main(["--db", str(db), "--dry-run"])
    assert code == 0
    assert client.deleted == []
    body = json.loads(capsys.readouterr().out)
    assert body["dry_run"] is True
    assert body["local_total"] == 8
    assert body["local_counts"]["finished"] == 2
    assert body["candidate_keys"] == 6
    assert body["would_delete"] == 6
    assert body["deleted"] == 0


def test_main_real_delete_requires_authorization_and_deletes_only_candidates(tmp_path, monkeypatch, capsys):
    db = _make_db(tmp_path)
    client = FakeClient(REMOTE_KEYS)
    monkeypatch.setattr(SCRIPT, "load_credentials_from_env",
                        lambda: type("C", (), {"bucket": "test-bucket"})())
    monkeypatch.setattr(SCRIPT, "make_cos_client", lambda creds: client)

    assert SCRIPT.main(["--db", str(db)]) == 2
    assert client.deleted == []

    code = SCRIPT.main(["--db", str(db), "--confirm-authorized"])
    assert code == 0
    assert set(client.deleted) == {
        f"nails/{SHA_PROCESS}.jpg",
        f"nails/{SHA_PRODUCT}.png",
        f"nails/{SHA_UNRELATED}.jpg",
        f"nails/{SHA_UNKNOWN}.webp",
        f"nails/{SHA_MISSING}.jpg",
        f"nails/{SHA_MANUAL_ONLY}.jpg",
    }
    body = json.loads(capsys.readouterr().out)
    assert body["deleted"] == 6 and body["failed"] == []


def test_main_limit_and_failure_reporting(tmp_path, monkeypatch, capsys):
    db = _make_db(tmp_path)
    client = FakeClient(REMOTE_KEYS)
    client.fail_key = f"nails/{SHA_PROCESS}.jpg"
    monkeypatch.setattr(SCRIPT, "load_credentials_from_env",
                        lambda: type("C", (), {"bucket": "test-bucket"})())
    monkeypatch.setattr(SCRIPT, "make_cos_client", lambda creds: client)
    code = SCRIPT.main(["--db", str(db), "--confirm-authorized", "--limit", "1"])
    assert code == 1
    assert len(client.deleted) == 0
    body = json.loads(capsys.readouterr().out)
    assert body["failed"] and body["failed"][0]["key"] == f"nails/{SHA_PROCESS}.jpg"
    assert body["skipped"] == 5
