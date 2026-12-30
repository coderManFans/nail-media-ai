"""云端对账：全量本地素材 vs 云端原图对象（CLOUDINV-BR-001..004）。

纯函数模块：
- load_local_content_types：旧 CLI 依赖的内容类型读取（人工标签优先）。
- load_local_assets：对账使用的全量本地素材（内容类型、人脸、本地删除标记）。
- build_inventory：对比本地全量素材、云端 nails/ 原图与作品清单/云端删除标记。
- select_cleanup_targets：服务端重新计算清理目标，只允许可清理候选的原图 key。

不读取凭证、不构造客户端、不执行网络/写操作；副作用由路由控制。
"""
from __future__ import annotations

import json
import re
import sqlite3
from typing import Iterable

from nail_media.service.cloud.works_manifest import (
    shas_from_deleted_marks,
    source_shas_of_work,
)

DEFAULT_PREFIX = "nails/"
CONTENT_TYPES = ("finished", "process", "product", "unrelated", "unknown")
KEY_RE = re.compile(r"^([0-9a-f]{64})\.(jpg|jpeg|png|webp)$", re.IGNORECASE)
REASON_LABELS = {
    "non_finished": "非美甲成品",
    "face_detected": "含人脸",
    "local_deleted": "本地已标记删除",
    "cloud_marked_deleted": "云端已标记删除",
    "remote_only": "仅云端存在",
}


def _json_dict(value) -> dict:
    try:
        data = json.loads(value or "{}")
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


def _table_names(con: sqlite3.Connection) -> set[str]:
    return {r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}


def load_local_content_types(db_path: str) -> dict[str, dict]:
    """返回本地每个素材的有效内容类型（manual_tags 优先于 AI 标签）。"""
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        tables = _table_names(con)
        if "crawler_assets" not in tables and "image_tags" not in tables:
            raise ValueError("catalog 缺少 crawler_assets 与 image_tags")
        records: dict[str, dict] = {}

        def ensure(sha: str) -> dict:
            return records.setdefault(
                str(sha).lower(), {"content_type": None, "source": "missing"})

        if "crawler_assets" in tables:
            for (sha,) in con.execute("SELECT sha256 FROM crawler_assets"):
                ensure(sha)
        if "image_tags" in tables:
            columns = {r[1] for r in con.execute("PRAGMA table_info(image_tags)")}
            if {"model", "version"} <= columns:
                rows = con.execute(
                    "SELECT image_sha, payload FROM image_tags "
                    "WHERE model='qwen2.5vl:7b' AND version='v2'")
            else:
                rows = con.execute(
                    "SELECT image_sha, payload FROM image_tags")
            for sha, raw in rows:
                if not sha:
                    continue
                data = _json_dict(raw)
                ctype = data.get("content_type")
                if ctype in CONTENT_TYPES:
                    record = ensure(sha)
                    record["content_type"] = ctype
                    record["source"] = "ai"
        if "manual_tags" in tables:
            for sha, raw in con.execute("SELECT image_sha, payload FROM manual_tags"):
                if not sha:
                    continue
                data = _json_dict(raw)
                ctype = data.get("content_type")
                record = ensure(sha)
                if ctype in CONTENT_TYPES:
                    record["content_type"] = ctype
                    record["source"] = "manual"
                elif record["content_type"] is None:
                    record["source"] = "manual"
    finally:
        con.close()
    for record in records.values():
        if record["content_type"] not in CONTENT_TYPES:
            record["content_type"] = "unknown"
    return records


def load_local_assets(db_path: str) -> dict[str, dict]:
    """全量本地素材：在有效内容类型基础上补充人脸与本地删除标记。

    manual_tags 的 has_face 覆盖 AI 标签；缺失时视为未检测到人脸。
    本地删除标记来自 asset_deletion_marks（表不存在时为空）。
    """
    records = load_local_content_types(db_path)
    has_face: dict[str, bool] = {}
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        tables = _table_names(con)
        if "image_tags" in tables:
            columns = {r[1] for r in con.execute("PRAGMA table_info(image_tags)")}
            if {"model", "version"} <= columns:
                rows = con.execute(
                    "SELECT image_sha, payload FROM image_tags "
                    "WHERE model='qwen2.5vl:7b' AND version='v2'")
            else:
                rows = con.execute(
                    "SELECT image_sha, payload FROM image_tags")
            for sha, raw in rows:
                if not sha:
                    continue
                data = _json_dict(raw)
                if isinstance(data.get("has_face"), bool):
                    has_face[str(sha).lower()] = data["has_face"]
        if "manual_tags" in tables:
            for sha, raw in con.execute("SELECT image_sha, payload FROM manual_tags"):
                if not sha:
                    continue
                data = _json_dict(raw)
                if isinstance(data.get("has_face"), bool):
                    has_face[str(sha).lower()] = data["has_face"]
        deleted: set[str] = set()
        if "asset_deletion_marks" in tables:
            deleted = {str(r[0]).lower() for r in con.execute(
                "SELECT sha256 FROM asset_deletion_marks")}
    finally:
        con.close()

    out: dict[str, dict] = {}
    for sha, record in records.items():
        out[sha] = {
            "content_type": record["content_type"],
            "content_type_source": record["source"],
            "has_face": bool(has_face.get(sha, False)),
            "local_deleted": sha in deleted,
        }
    return out


def _sha_from_key(key: str, prefix: str) -> str | None:
    prefix = prefix if prefix.endswith("/") or not prefix else prefix + "/"
    if not key.startswith(prefix):
        return None
    rest = key[len(prefix):]
    if "/" in rest:  # 跳过 derivatives 等嵌套前缀
        return None
    match = KEY_RE.fullmatch(rest)
    return match.group(1).lower() if match else None


def select_non_finished_keys(
    remote_keys: list[str],
    local_content_types: dict[str, dict],
    prefix: str = DEFAULT_PREFIX,
) -> dict:
    """把云端原图 key 按本地内容类型分类，返回待删 key 与统计。"""
    prefix = prefix if prefix.endswith("/") or not prefix else prefix + "/"
    candidates: list[str] = []
    breakdown: dict[str, int] = {}
    skipped_finished = 0
    remote_unknown = 0
    ignored = 0
    for key in remote_keys:
        sha = _sha_from_key(key, prefix)
        if sha is None:
            ignored += 1
            continue
        record = local_content_types.get(sha)
        if record is None:
            remote_unknown += 1
            continue
        ctype = record["content_type"]
        if ctype == "finished":
            skipped_finished += 1
            continue
        if key not in candidates:
            candidates.append(key)
            breakdown[ctype] = breakdown.get(ctype, 0) + 1
    return {
        "candidate_keys": candidates,
        "skipped_finished": skipped_finished,
        "remote_unknown": remote_unknown,
        "ignored_keys": ignored,
        "breakdown": breakdown,
    }


def _unique_sorted(values: Iterable[str]) -> list[str]:
    return sorted({value for value in values if value})


def build_inventory(
    local_assets: dict[str, dict],
    remote_keys: Iterable[str],
    works: Iterable[dict] | None = None,
    deleted_marks: Iterable[dict] | None = None,
    prefix: str = DEFAULT_PREFIX,
) -> dict:
    """对比全量本地素材、云端原图、作品清单与云端删除标记。"""
    prefix = prefix if prefix.endswith("/") or not prefix else prefix + "/"
    remote_originals: dict[str, list[str]] = {}
    ignored_keys = 0
    for key in remote_keys or []:
        sha = _sha_from_key(str(key), prefix)
        if sha is None:
            ignored_keys += 1
            continue
        remote_originals.setdefault(sha, []).append(str(key))
    for sha in remote_originals:
        remote_originals[sha] = _unique_sorted(remote_originals[sha])

    works_shas: set[str] = set()
    for work in works or []:
        if isinstance(work, dict):
            works_shas |= source_shas_of_work(work)
    cloud_mark_shas = set(shas_from_deleted_marks(list(deleted_marks or [])))

    local_counts: dict[str, int] = {}
    items: list[dict] = []
    for sha in sorted(local_assets):
        record = local_assets[sha]
        content_type = record.get("content_type") or "unknown"
        if content_type not in CONTENT_TYPES:
            content_type = "unknown"
        has_face = bool(record.get("has_face"))
        local_deleted = bool(record.get("local_deleted"))
        cloud_marked_deleted = sha in cloud_mark_shas
        keys = list(remote_originals.get(sha, []))
        cloud_present = bool(keys)
        in_works = sha in works_shas
        reasons: list[str] = []
        if content_type != "finished":
            reasons.append("non_finished")
        if has_face:
            reasons.append("face_detected")
        if local_deleted:
            reasons.append("local_deleted")
        if cloud_marked_deleted:
            reasons.append("cloud_marked_deleted")
        cleanup_candidate = bool(cloud_present and reasons)
        if cloud_present:
            status = "both_and_in_works" if in_works else "both_not_in_works"
        else:
            status = "local_only"
        items.append({
            "sha": sha,
            "local_exists": True,
            "content_type": content_type,
            "content_type_source": record.get("content_type_source", "missing"),
            "has_face": has_face,
            "local_deleted": local_deleted,
            "cloud_present": cloud_present,
            "cloud_keys": keys,
            "cloud_key": keys[0] if keys else None,
            "in_works": in_works,
            "cloud_marked_deleted": cloud_marked_deleted,
            "cleanup_reasons": reasons,
            "cleanup_candidate": cleanup_candidate,
            "status": status,
            "remote_only": False,
        })
        local_counts[content_type] = local_counts.get(content_type, 0) + 1

    for sha in sorted(set(remote_originals) - set(local_assets)):
        keys = list(remote_originals[sha])
        in_works = sha in works_shas
        cloud_marked_deleted = sha in cloud_mark_shas
        items.append({
            "sha": sha,
            "local_exists": False,
            "content_type": None,
            "content_type_source": "missing",
            "has_face": False,
            "local_deleted": False,
            "cloud_present": True,
            "cloud_keys": keys,
            "cloud_key": keys[0],
            "in_works": in_works,
            "cloud_marked_deleted": cloud_marked_deleted,
            "cleanup_reasons": ["remote_only"] + (
                ["cloud_marked_deleted"] if cloud_marked_deleted else []),
            "cleanup_candidate": False,
            "status": "cloud_only",
            "remote_only": True,
        })

    items.sort(key=lambda item: (
        0 if item["cleanup_candidate"] else 1,
        0 if item["local_exists"] else 1,
        item["sha"],
    ))
    summary = {
        "local_total": len(local_assets),
        "local_counts": {key: local_counts[key] for key in sorted(local_counts)},
        "cloud_original_count": sum(len(keys) for keys in remote_originals.values()),
        "cloud_ignored_keys": ignored_keys,
        "both_present": sum(1 for item in items if item["local_exists"] and item["cloud_present"]),
        "local_only": sum(1 for item in items if item["local_exists"] and not item["cloud_present"]),
        "cloud_only": sum(1 for item in items if not item["local_exists"] and item["cloud_present"]),
        "cleanup_candidates": sum(1 for item in items if item["cleanup_candidate"]),
        "in_works": sum(1 for item in items if item["in_works"]),
        "cloud_marked_deleted": len(cloud_mark_shas),
    }
    return {"items": items, "summary": summary}


def select_cleanup_targets(
    items: Iterable[dict],
    requested_shas: Iterable[str] | None = None,
) -> tuple[list[dict], list[dict]]:
    """从服务端重算的 inventory 中筛选可清理目标。

    - 仅 local_exists 且 cloud_present 且 cleanup_candidate 的条目允许清理；
    - 每个条目只使用其 cloud_keys（原图 key，已排除 derivatives/meta/非法 key）；
    - 请求中任何非候选 sha（包括成品、仅云端、衍生图 key）进入 rejected。
    """
    candidates: dict[str, dict] = {}
    ordered_shas: list[str] = []
    for item in items:
        sha = str(item.get("sha", "")).lower()
        if not sha or sha in candidates:
            continue
        keys = _unique_sorted(
            str(key) for key in (item.get("cloud_keys") or []) if key)
        if item.get("local_exists") and item.get("cloud_present") and \
                item.get("cleanup_candidate") and keys:
            candidates[sha] = {
                "sha": sha,
                "keys": keys,
                "content_type": item.get("content_type"),
                "cleanup_reasons": list(item.get("cleanup_reasons") or []),
            }
            ordered_shas.append(sha)

    requested = [str(sha).strip().lower() for sha in (requested_shas or [])]
    if not requested:
        return [candidates[sha] for sha in ordered_shas], []
    selected: list[dict] = []
    rejected: list[dict] = []
    seen: set[str] = set()
    for sha in requested:
        if not sha or sha in seen:
            continue
        seen.add(sha)
        entry = candidates.get(sha)
        if entry is None:
            rejected.append({"sha": sha, "reason": "不是可清理的云端不合格图片"})
        else:
            selected.append(entry)
    return selected, rejected
