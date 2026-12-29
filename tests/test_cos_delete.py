"""DEL-BR-002/003 云端删除工具层契约。

- 白名单前缀：越界 key 被拒绝并记录
- 凭证不泄露
- dry-run 不调用删除接口
- 失败有限重试 + 继续其余
- 差集识别孤儿 key
"""
import pytest

from nail_media.tool.cloud.cos_uploader import (
    Credentials,
    DeleteConfig,
    DeleteResult,
    delete_keys,
    diff_orphan_keys,
    map_put_headers,
)


class FakeDeleteClient:
    def __init__(self, fail_keys=()):
        self.fail_keys = set(fail_keys)
        self.delete_calls = []
        self.list_calls = []

    def delete_object(self, key):
        self.delete_calls.append(key)
        if key in self.fail_keys:
            raise RuntimeError("network error")

    def list_keys(self, prefix):
        self.list_calls.append(prefix)
        return ["nails/a.jpg", "nails/b.jpg", "other/c.txt"]


def base_cfg(**kw):
    defaults = dict(
        dry_run=False,
        authorized=True,
        max_retries=2,
        retry_interval=0,
        prefix_whitelist="nails/",
        limit=0,
    )
    defaults.update(kw)
    return DeleteConfig(**defaults)


def test_delete_rejects_keys_outside_whitelist():
    """DEL-BR-002: nails/ 之外的 key 不得删除，合法 key 照常处理。"""
    client = FakeDeleteClient()
    keys = ["nails/ok.jpg", "other/danger.txt", "../escape.jpg"]
    result = delete_keys(keys, client, base_cfg())
    assert client.delete_calls == ["nails/ok.jpg"]
    assert result.deleted == 1
    assert len(result.rejected) == 2
    assert all("nails/" in r["reason"] or "prefix" in r["reason"] for r in result.rejected)


def test_delete_credentials_never_leak():
    """DEL-BR-002: 凭证 repr 不含密钥，DeleteResult 不携带任何凭证字段。"""
    creds = Credentials("TOPSECRET_ID", "TOPSECRET_KEY", "bucket", "ap-shanghai")
    assert "TOPSECRET_ID" not in repr(creds)
    assert "TOPSECRET_KEY" not in repr(creds)
    result = DeleteResult()
    assert "secret" not in str(result.__dict__).lower()


def test_delete_dry_run_makes_no_delete_calls():
    """DEL-BR-003: dry-run 不调用删除接口，只统计 would_delete。"""
    client = FakeDeleteClient()
    keys = ["nails/a.jpg", "nails/b.jpg", "other/x.txt"]
    result = delete_keys(keys, client, base_cfg(dry_run=True))
    assert client.delete_calls == []
    assert result.would_delete == 2
    assert result.deleted == 0


def test_delete_failure_retried_then_recorded_and_continue():
    """DEL-BR-003: 失败按上限重试，超限记 failed 并继续其余。"""
    client = FakeDeleteClient(fail_keys=["nails/bad.jpg"])
    keys = ["nails/bad.jpg", "nails/good.jpg"]
    result = delete_keys(keys, client, base_cfg(max_retries=2))
    assert client.delete_calls.count("nails/bad.jpg") == 3  # 首次 + 2 次重试
    assert client.delete_calls.count("nails/good.jpg") == 1
    assert result.deleted == 1
    assert len(result.failed) == 1
    assert result.failed[0]["key"] == "nails/bad.jpg"


def test_diff_orphan_keys():
    """DEL-BR-003: 云端有而合格清单无的 key 才是孤儿。"""
    remote = ["nails/a.jpg", "nails/b.jpg", "nails/c.jpg"]
    manifest = ["nails/a.jpg", "nails/c.jpg"]
    assert diff_orphan_keys(remote, manifest) == ["nails/b.jpg"]
    assert diff_orphan_keys(remote, remote) == []


def test_map_put_headers_to_sdk_params():
    """COS SDK put_object 不接受 Header 参数：Content-Type→ContentType，meta 保留，未知忽略。"""
    mapped = map_put_headers({
        "Content-Type": "application/json",
        "x-cos-meta-fileid": "encoded",
        "X-Ignored": "x",
    })
    assert mapped == {"ContentType": "application/json", "x-cos-meta-fileid": "encoded"}
    assert "Header" not in mapped
    assert map_put_headers(None) == {}
