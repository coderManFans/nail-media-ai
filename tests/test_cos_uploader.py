import os

import pytest

from nail_media.tool.cloud.cos_uploader import (
    Credentials,
    UploadResult,
    UploaderConfig,
    load_credentials_from_env,
    upload_manifest,
)


class FakeClient:
    def __init__(self, existing=(), fail_keys=()):
        self.existing = set(existing)
        self.fail_keys = set(fail_keys)
        self.put_calls = []
        self.head_calls = []

    def object_exists(self, key):
        self.head_calls.append(key)
        return key in self.existing

    def put_object(self, key, local_path, headers):
        self.put_calls.append((key, local_path, headers))
        if key in self.fail_keys:
            raise RuntimeError("network error")
        return {"fileID": "cloud://" + key, "url": "https://cdn/" + key}


def env_creds(monkeypatch):
    monkeypatch.setenv("COS_SECRET_ID", "id")
    monkeypatch.setenv("COS_SECRET_KEY", "key")
    monkeypatch.setenv("COS_BUCKET", "bucket-1234")
    monkeypatch.setenv("COS_REGION", "ap-shanghai")


def test_load_credentials_from_env(monkeypatch):
    env_creds(monkeypatch)
    creds = load_credentials_from_env()
    assert creds.bucket == "bucket-1234"
    assert creds.region == "ap-shanghai"


def test_load_credentials_requires_all_fields(monkeypatch):
    for k in ("COS_SECRET_ID", "COS_SECRET_KEY", "COS_BUCKET", "COS_REGION"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(ValueError) as e:
        load_credentials_from_env()
    msg = str(e.value)
    assert "COS_SECRET_ID" in msg
    assert "COS_REGION" in msg


def test_credentials_repr_hides_secrets():
    creds = Credentials("topsecret", "topkey", "b", "r")
    assert "topsecret" not in repr(creds)
    assert "topkey" not in repr(creds)


def test_dry_run_makes_no_upload_calls():
    client = FakeClient()
    rows = [{"sha256": "a", "cloud_key": "nails/a.jpg", "local_path": "img/a.jpg"}]
    result = upload_manifest(rows, client, UploaderConfig(dry_run=True))
    assert client.put_calls == []
    assert client.head_calls == []
    assert result.would_upload == 1


def test_skip_existing_objects():
    client = FakeClient(existing=["nails/a.jpg"])
    rows = [
        {"sha256": "a", "cloud_key": "nails/a.jpg", "local_path": "img/a.jpg"},
        {"sha256": "b", "cloud_key": "nails/b.jpg", "local_path": "img/b.jpg"},
    ]
    result = upload_manifest(rows, client, UploaderConfig(skip_existing=True))
    assert [c[0] for c in client.put_calls] == ["nails/b.jpg"]
    assert result.skipped == 1
    assert result.uploaded == 1


def test_upload_writes_fileid_metadata_header():
    client = FakeClient()
    rows = [{"sha256": "a", "cloud_key": "nails/a.jpg", "local_path": "img/a.jpg"}]
    cfg = UploaderConfig(fileid_meta="encoded-meta")
    result = upload_manifest(rows, client, cfg)
    assert client.put_calls[0][2]["x-cos-meta-fileid"] == "encoded-meta"
    assert result.uploaded == 1
    assert result.rows[0]["uploaded"]["fileID"] == "cloud://nails/a.jpg"


def test_retry_then_failure_recorded_and_continue():
    client = FakeClient(fail_keys=["nails/a.jpg"])
    rows = [
        {"sha256": "a", "cloud_key": "nails/a.jpg", "local_path": "img/a.jpg"},
        {"sha256": "b", "cloud_key": "nails/b.jpg", "local_path": "img/b.jpg"},
    ]
    result = upload_manifest(rows, client, UploaderConfig(max_retries=2, retry_interval=0))
    # max_retries=2 表示首次 + 2 次重试 = 最多 3 次尝试
    assert sum(1 for c in client.put_calls if c[0] == "nails/a.jpg") == 3
    assert [c[0] for c in client.put_calls].count("nails/b.jpg") == 1
    assert result.uploaded == 1
    assert len(result.failed) == 1
    assert result.failed[0]["cloud_key"] == "nails/a.jpg"
