"""从 catalog 筛出合格美甲图，生成待上传 manifest。

规则见 sdd/changes/active/CHG-20261221-001-cos-upload。
只做本地读取与结构化，不访问网络、不写任何凭证。
"""

from __future__ import annotations

import json
import os
import sqlite3
from typing import Any, Iterable


ACCEPTED_QUALITY = {"high", "medium"}

# 本地图片扩展名候选：优先 .jpg（兼容既有 cloud_key 与已上传对象），
# 找不到时依次探测其余格式（部分采集素材为 .webp/.png）。
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")


def resolve_local_image(image_dir: str, sha: str) -> str:
    """返回该 sha 实际存在的本地图片路径；都不存在时回退到 .jpg 路径。"""
    for ext in IMAGE_EXTENSIONS:
        candidate = os.path.join(image_dir, f"{sha}{ext}")
        if os.path.exists(candidate):
            return candidate
    return os.path.join(image_dir, f"{sha}.jpg")


def _as_dict(value: Any) -> dict:
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, (str, bytes)):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except (ValueError, TypeError):
            return {}
    return {}


def qualify_image(status: str, payload: Any) -> bool:
    """status=success、美甲成品、质量达标才合格。

    COS-BR-005：只有 content_type=finished 的美甲成品允许上传云端并在小程序可见；
    process/product/unrelated/unknown 以及缺失 content_type 的历史标签一律排除。
    """
    p = _as_dict(payload)
    return (
        status == "success"
        and p.get("is_nail_art") is True
        and p.get("image_quality") in ACCEPTED_QUALITY
        and p.get("content_type") == "finished"
        and not p.get("has_face")
    )


def _tags_from_payload(payload: dict) -> list[str]:
    tags: list[str] = []
    for key in ("colors", "styles", "decorations", "finish", "seasons"):
        val = payload.get(key)
        if isinstance(val, list):
            tags.extend(str(v) for v in val if v)
    return tags


def build_manifest_rows(
    tags: Iterable[dict],
    assets: Iterable[dict],
    image_dir: str,
    prefix: str,
) -> list[dict]:
    """把打标行与资产行合并成 manifest 行。

    tags: 含 image_sha/status/payload 的字典序列
    assets: 含 sha256/payload(source_platform/source_url) 的字典序列
    """
    asset_map: dict[str, dict] = {}
    for a in assets:
        sha = a.get("sha256")
        if sha:
            asset_map[sha] = _as_dict(a.get("payload"))

    rows: list[dict] = []
    for t in tags:
        sha = t.get("image_sha")
        if not sha or not qualify_image(t.get("status"), t.get("payload")):
            continue
        p = _as_dict(t.get("payload"))
        src = asset_map.get(sha, {})
        local_path = resolve_local_image(image_dir, sha)
        ext = os.path.splitext(local_path)[1] or ".jpg"
        base = prefix.rstrip("/") if prefix else ""
        cloud_key = f"{base}/{sha}{ext}" if base else f"{sha}{ext}"
        rows.append(
            {
                "sha256": sha,
                "local_path": local_path,
                "cloud_key": cloud_key,
                "tags": _tags_from_payload(p),
                "description": p.get("description"),
                "source": {
                    "platform": src.get("source_platform") or src.get("platform"),
                    "url": src.get("source_url") or None,
                },
            }
        )
    return rows


def render_manifest_jsonl(rows: Iterable[dict]) -> str:
    return "\n".join(json.dumps(r, ensure_ascii=False) for r in rows)


def load_manifest_rows(
    db_path: str,
    image_dir: str,
    prefix: str = "nails/",
) -> list[dict]:
    """从 catalog.sqlite3 读取三表并生成 manifest 行。

    image_tags(打标) + crawler_assets(路径) + media(来源)，按 sha256 关联。
    """
    if not os.path.exists(db_path):
        raise FileNotFoundError(f"catalog 数据库不存在: {db_path}")

    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        tables = {r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        columns = {r[1] for r in con.execute("PRAGMA table_info(image_tags)")}
        if "image_tags" not in tables:
            raw_tags = []          # 尚未打标的新库：合格清单为空，不当作错误
        elif {"model", "version"} <= columns:
            raw_tags = [dict(r) for r in con.execute(
                "SELECT image_sha, status, payload FROM image_tags "
                "WHERE model='qwen2.5vl:7b' AND version='v2'")]
        else:
            raw_tags = [dict(r) for r in con.execute(
                "SELECT image_sha, status, payload FROM image_tags")]
        manual = {}
        if "manual_tags" in tables:
            for image_sha, payload in con.execute(
                    "SELECT image_sha, payload FROM manual_tags"):
                manual[image_sha] = payload
        deleted = set()
        if "asset_deletion_marks" in tables:
            deleted = {r[0] for r in con.execute(
                "SELECT sha256 FROM asset_deletion_marks")}
        tags = []
        seen = set()
        for row in raw_tags:
            sha = row.get("image_sha")
            seen.add(sha)
            if sha in deleted:
                continue
            ai = _as_dict(row.get("payload"))
            if sha in manual:
                ai.update(_as_dict(manual[sha]))
                row = {**row, "status": "success", "payload": json.dumps(ai, ensure_ascii=False)}
            tags.append(row)
        for sha, payload in manual.items():
            if sha not in seen and sha not in deleted:
                tags.append({"image_sha": sha, "status": "success", "payload": payload})
        crawler = [dict(r) for r in con.execute(
            "SELECT sha256, payload FROM crawler_assets"
        )] if "crawler_assets" in tables else []
        media = [dict(r) for r in con.execute(
            "SELECT payload FROM media"
        )] if "media" in tables else []
    finally:
        con.close()

    # media 的 payload 带 id(=sha256)、platform、source_url，合并进 asset payload
    source_by_sha: dict[str, dict] = {}
    for m in media:
        p = _as_dict(m.get("payload"))
        sha = p.get("id")
        if sha:
            source_by_sha[sha] = {
                "source_platform": p.get("platform"),
                "source_url": p.get("source_url"),
            }

    assets: list[dict] = []
    for c in crawler:
        sha = c.get("sha256")
        p = _as_dict(c.get("payload"))
        p.update(source_by_sha.get(sha, {}))
        assets.append({"sha256": sha, "payload": json.dumps(p, ensure_ascii=False)})

    return build_manifest_rows(tags, assets, image_dir=image_dir, prefix=prefix)
