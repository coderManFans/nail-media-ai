import json

from nail_media.service.cloud.export_manifest import (
    build_manifest_rows,
    qualify_image,
    render_manifest_jsonl,
)


def tag(status, payload, sha="sha1"):
    return {
        "image_sha": sha,
        "status": status,
        "payload": json.dumps(payload, ensure_ascii=False),
    }


def asset(sha, payload):
    return {"sha256": sha, "payload": json.dumps(payload, ensure_ascii=False)}


def good_payload(**overrides):
    base = {
        "is_nail_art": True,
        "image_quality": "high",
        "content_type": "finished",
        "colors": ["粉色"],
        "styles": ["猫眼"],
        "description": "粉色猫眼美甲",
    }
    base.update(overrides)
    return base


def test_qualify_image_accepts_only_success_nail_high_or_medium():
    assert qualify_image("success", good_payload())
    assert qualify_image("success", good_payload(image_quality="medium"))
    assert not qualify_image("review", good_payload())
    assert not qualify_image("failed", good_payload())
    assert not qualify_image("success", good_payload(is_nail_art=False))
    assert not qualify_image("success", good_payload(image_quality="low"))


def test_build_manifest_rows_filters_and_maps_fields():
    tags = [
        tag("success", good_payload(), sha="a"),
        tag("review", good_payload(), sha="b"),
        tag("success", good_payload(), sha="c"),
    ]
    assets = [
        asset("a", {"source_platform": "xiaohongshu", "source_url": "https://x/1"}),
        asset("c", {"source_platform": "baidu", "source_url": ""}),
    ]
    rows = build_manifest_rows(tags, assets, image_dir="runtime/media-library/images", prefix="nails/")

    assert [r["sha256"] for r in rows] == ["a", "c"]
    first = rows[0]
    assert first["local_path"] == "runtime/media-library/images/a.jpg"
    assert first["cloud_key"] == "nails/a.jpg"
    assert first["tags"] == ["粉色", "猫眼"]
    assert first["source"]["platform"] == "xiaohongshu"
    assert first["source"]["url"] == "https://x/1"
    assert "uploaded" not in first


def test_build_manifest_rows_skips_missing_asset_payload():
    tags = [tag("success", good_payload(), sha="a")]
    rows = build_manifest_rows(tags, [asset("a", None)], image_dir="img", prefix="nails/")
    assert len(rows) == 1
    assert rows[0]["source"] == {"platform": None, "url": None}


def test_render_manifest_jsonl_is_one_json_per_line():
    rows = [{"sha256": "a", "cloud_key": "nails/a.jpg"}, {"sha256": "b", "cloud_key": "nails/b.jpg"}]
    text = render_manifest_jsonl(rows)
    lines = text.strip().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["sha256"] == "a"
