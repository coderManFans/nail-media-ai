"""DYN-BR-001..003 云端动态作品清单工具层契约。

- 稳定生成、字段保留、条数一致
- 发布授权闸门 + dry-run 不写
- 按 sha 剔除（sha 从图片 URL 解析）
"""
import json

import pytest

from nail_media.service.cloud.works_manifest import (
    build_works_payload,
    publish_works,
    remove_works_by_sha,
    sha_from_image_url,
)

BUCKET_HOST = "6368-chilly-sloth.cos.ap-shanghai.myqcloud.com"


def work(sha, title=None):
    return {
        "id": "cloud_" + sha[:12],
        "title": title or ("作品-" + sha[:6]),
        "category": "日常通勤",
        "desc": "描述",
        "tags": ["显白"],
        "images": [f"https://{BUCKET_HOST}/nails/{sha}.jpg"],
        "videos": [],
        "seed": True,
        "source": {"platform": None, "url": None},
    }


class FakePutClient:
    def __init__(self):
        self.put_calls = []

    def put_object(self, key, local_path, headers):
        self.put_calls.append((key, local_path, headers))
        return {"etag": "x"}


def test_build_works_payload_preserves_fields_and_count():
    """DYN-BR-001: 条数与字段保留，images/source 不丢失。"""
    works = [work("a" * 64), work("b" * 64)]
    payload = build_works_payload(works)
    data = json.loads(payload)
    assert len(data) == 2
    assert data[0]["id"] == "cloud_" + "a" * 12
    assert data[0]["images"] == [f"https://{BUCKET_HOST}/nails/" + "a" * 64 + ".jpg"]
    assert "source" in data[0]


def test_build_works_payload_is_deterministic():
    """DYN-BR-001: 稳定序列化——同输入字节一致，输入顺序不同也字节一致（按 id 排序）。"""
    works = [work("b" * 64), work("a" * 64)]
    assert build_works_payload(works) == build_works_payload(works[:])
    assert build_works_payload(works) == build_works_payload(list(reversed(works)))


def test_publish_requires_authorization():
    """DYN-BR-002: 真实发布必须显式授权。"""
    client = FakePutClient()
    with pytest.raises(PermissionError):
        publish_works(client, "[]", "meta/works.json", authorized=False, dry_run=False)
    assert client.put_calls == []


def test_publish_dry_run_makes_no_write():
    """DYN-BR-002: dry-run 不调用上传接口。"""
    client = FakePutClient()
    publish_works(client, "[]", "meta/works.json", authorized=False, dry_run=True)
    assert client.put_calls == []


def test_remove_works_by_sha():
    """DYN-BR-003: 按 sha 剔除作品，其余不受影响，不残留。"""
    sha_a, sha_b = "a" * 64, "b" * 64
    works = [work(sha_a), work(sha_b)]
    kept, removed = remove_works_by_sha(works, [sha_a])
    assert removed == 1
    assert len(kept) == 1
    assert kept[0]["id"] == "cloud_" + sha_b[:12]
    assert sha_a not in build_works_payload(kept)


def test_sha_extracted_from_image_url():
    """DYN-BR-003: 从 COS 图片 URL 正确解析 sha（兼容 .jpg/.png/.webp）。"""
    sha = "c" * 64
    for ext in ("jpg", "png", "webp", "jpeg"):
        url = f"https://{BUCKET_HOST}/nails/{sha}.{ext}"
        assert sha_from_image_url(url) == sha
    assert sha_from_image_url("https://x/y/not-a-sha.jpg") is None
