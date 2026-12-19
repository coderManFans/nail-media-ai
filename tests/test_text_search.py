"""图片文字检索：子串匹配、多关键词 AND、与标签条件叠加、API 参数。"""
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from nail_media.api.application import create_app
from nail_media.service.search.visual_search import search, text_matches


def tags(**over):
    base = {"confidence": 0.9, "recommendation_eligible": True, "colors": ["粉色"],
            "styles": ["法式"], "nail_shape": "短圆甲", "text": "", "text_source": "vision"}
    return {**base, **over}


def test_text_filter_matches_case_and_spacing_insensitively():
    assert text_matches(tags(text="Merry Xmas 圣诞快乐"), ["xmas"])
    assert text_matches(tags(text="圣诞 快乐"), ["圣诞快乐"])      # 空白不影响
    assert text_matches(tags(text="【圣诞】美甲"), ["圣诞"])         # 标点不影响


def test_all_keywords_must_match():
    value = tags(text="圣诞 姜饼人 教程")
    assert text_matches(value, ["圣诞", "姜饼人"])
    assert not text_matches(value, ["圣诞", "法式"])


def test_unavailable_text_is_not_searchable():
    """没做过文字识别 ≠ 图里没有字：不能把它当成"匹配不到"的证据。"""
    assert not text_matches(tags(text="", text_source="unavailable"), ["圣诞"])
    assert not text_matches(tags(text="圣诞", text_source=None), ["圣诞"])


def test_missing_text_field_is_safe():
    assert not text_matches({"confidence": 0.9}, ["圣诞"])
    assert text_matches({"confidence": 0.9}, [])


def seed(root, rows):
    (root / "images").mkdir(exist_ok=True)
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
        db.execute("CREATE TABLE image_clusters (cluster_id TEXT, representative_sha TEXT)")
        db.execute("CREATE TABLE image_tags (image_sha TEXT, model TEXT, version TEXT, status TEXT, payload TEXT)")
        db.execute("CREATE TABLE image_vectors (image_sha TEXT, encoder TEXT, dimension INTEGER, vector BLOB)")
        for sha, payload in rows:
            db.execute("INSERT INTO crawler_assets VALUES (?,?,?)", (sha, "0", json.dumps({"path": "x.jpg"})))
            db.execute("INSERT INTO image_clusters VALUES (?,?)", ("c" + sha[:3], sha))
            db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?)",
                       (sha, "qwen2.5vl:7b", "v2", "success", json.dumps(payload, ensure_ascii=False)))


def test_text_only_keeps_confidence_order(tmp_path):
    seed(tmp_path, [
        ("a" * 64, tags(text="圣诞姜饼人", confidence=0.9)),
        ("b" * 64, tags(text="圣诞树", confidence=0.6)),
        ("c" * 64, tags(text="没有关键词")),
    ])
    result = search(tmp_path, "encoder", None, image_text="圣诞")
    assert [r["image_sha"][0] for r in result] == ["a", "b"]


def test_text_combines_with_color_and_style(tmp_path):
    seed(tmp_path, [
        ("a" * 64, tags(text="圣诞教程", colors=["粉色"], styles=["法式"])),
        ("b" * 64, tags(text="圣诞教程", colors=["黑色"], styles=["法式"])),
        ("c" * 64, tags(text="别的", colors=["粉色"], styles=["法式"])),
    ])
    only_text = {r["image_sha"][0] for r in search(tmp_path, "encoder", None, image_text="圣诞")}
    assert only_text == {"a", "b"}
    both = search(tmp_path, "encoder", None, image_text="圣诞", color="粉色")
    assert [r["image_sha"][0] for r in both] == ["a"]
    with_style = search(tmp_path, "encoder", None, image_text="教程", style="法式", shape="短圆甲")
    assert {r["image_sha"][0] for r in with_style} == {"a", "b"}


def test_unavailable_assets_never_match_text(tmp_path):
    seed(tmp_path, [("a" * 64, tags(text="", text_source="unavailable"))])
    assert search(tmp_path, "encoder", None, image_text="圣诞") == []


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ROOT", str(tmp_path))
    return TestClient(create_app())


def test_api_accepts_text_filter(client, tmp_path):
    seed(tmp_path, [("a" * 64, tags(text="圣诞姜饼人"))])
    response = client.get("/api/search", params={"text": "姜饼"})
    assert response.status_code == 200
    assert [item["image_sha"] for item in response.json()] == ["a" * 64]


def test_api_rejects_overlong_text(client):
    assert client.get("/api/search", params={"text": "字" * 61}).status_code == 422


def test_api_without_text_is_unchanged(client, tmp_path):
    seed(tmp_path, [("a" * 64, tags(text="圣诞姜饼人"))])
    assert client.get("/api/search").status_code == 200
    assert client.get("/api/search", params={"text": ""}).status_code == 200
