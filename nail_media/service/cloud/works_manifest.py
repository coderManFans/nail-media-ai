"""云端动态作品清单（works.json）生成与发布（DYN-BR-001..003）。

纯函数与受控发布：不读取凭证、不主动构造客户端，凭证与客户端由调用方注入。
works.json 放独立前缀 meta/，不进 nails/ 孤儿检测，也不被删除白名单误删。
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from typing import Any, Iterable, Protocol


DEFAULT_KEY = "meta/works.json"
_SHA_RE = re.compile(r"/([0-9a-f]{64})\.(?:jpg|jpeg|png|webp)(?:\?|$)", re.I)


class PutClientProtocol(Protocol):
    def put_object(self, key: str, local_path: str, headers: dict) -> dict: ...


def sha_from_image_url(url: str) -> str | None:
    """从 COS 图片 URL 提取 64 位 sha；识别不了返回 None。"""
    match = _SHA_RE.search(url or "")
    return match.group(1).lower() if match else None


def build_works_payload(works: Iterable[dict]) -> str:
    """稳定序列化作品数组：按 id 排序、键有序、紧凑分隔符，保证字节可复现。"""
    ordered = sorted((dict(w) for w in works), key=lambda w: str(w.get("id", "")))
    return json.dumps(ordered, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def remove_works_by_sha(works: Iterable[dict], shas: Iterable[str]) -> tuple[list[dict], int]:
    """按 sha 剔除作品（sha 命中任一 images URL 即剔除）；返回 (保留列表, 剔除数)。"""
    target = {s.lower() for s in shas if s}
    kept: list[dict] = []
    removed = 0
    for w in works:
        item_shas = {
            s for url in (w.get("images") or [])
            if (s := sha_from_image_url(url)) is not None
        }
        if target & item_shas:
            removed += 1
        else:
            kept.append(dict(w))
    return kept, removed


def apply_deleted_marks(works: Iterable[dict], deleted_shas: Iterable[str]) -> tuple[list[dict], int]:
    """DELCLOUD-BR-004: 从权威源剔除云端删除标记中的 sha。

    语义与 remove_works_by_sha 一致，独立命名用于工作台同步删除标记场景，
    便于 SDD 规则与调用方意图对齐。返回 (保留列表, 剔除数)。
    """
    return remove_works_by_sha(works, deleted_shas)


def shas_from_deleted_marks(marks: Iterable[dict]) -> list[str]:
    """从 meta/deleted_marks.json 记录中提取 sha 列表（去重、忽略无效项）。"""
    out: list[str] = []
    seen: set[str] = set()
    for m in marks or []:
        sha = str((m or {}).get("sha", "")).lower()
        if sha and sha not in seen:
            seen.add(sha)
            out.append(sha)
    return out


def append_deleted_marks(marks: Iterable[dict], entries: Iterable[dict]) -> tuple[list[dict], int]:
    """ASSETCLOUD-BR-002：追加云端删除标记（按 sha 去重），返回 (标记列表, 新增条数)。

    工作台删除时写入，供小程序端 refreshWorksFromCloud 按 sha 过滤防复活。
    """
    result = [dict(m or {}) for m in (marks or [])]
    seen = {str((m or {}).get("sha", "")).lower() for m in result}
    added = 0
    for entry in entries or []:
        sha = str((entry or {}).get("sha", "")).lower()
        if not sha or sha in seen:
            continue
        seen.add(sha)
        result.append(dict(entry))
        added += 1
    if len(result) > 2000:
        result = result[-2000:]
    return result, added


def consume_deleted_marks(marks: Iterable[dict], shas: Iterable[str]) -> tuple[list[dict], int]:
    """PERMDEL-BR-002/003：消费（移除）已永久删除的 sha 标记。

    同一 sha 可能有多条来源不同的标记（小程序后台删除 + 工作台删除），全部移除。
    返回 (保留标记列表, 移除条数)。
    """
    target = {str(s).lower() for s in shas if s}
    kept: list[dict] = []
    removed = 0
    for m in marks or []:
        sha = str((m or {}).get("sha", "")).lower()
        if sha in target:
            removed += 1
        else:
            kept.append(dict(m or {}))
    return kept, removed


def works_pending_permanent_delete(works: Iterable[dict], shas: Iterable[str]) -> list[dict]:
    """PERMDEL-BR-002：返回权威源中命中删除标记、尚未永久删除的作品。

    与 remove_works_by_sha 的匹配语义一致（sha 命中任一 images URL 即命中），
    但保留作品完整字段供前端展示。
    """
    target = {str(s).lower() for s in shas if s}
    pending: list[dict] = []
    for w in works or []:
        item_shas = {
            s for url in (w.get("images") or [])
            if (s := sha_from_image_url(url)) is not None
        }
        if target & item_shas:
            pending.append(dict(w))
    return pending


def load_source_works(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, list):
        raise ValueError("works-source.json 必须是作品数组")
    return data


def publish_works(
    client: PutClientProtocol,
    payload: str,
    key: str,
    authorized: bool,
    dry_run: bool,
) -> dict:
    """受控发布 works.json：真实发布需 authorized，dry-run 不写云端。

    返回统计字典；不接收/记录任何凭证字段。
    """
    if not dry_run and not authorized:
        raise PermissionError("真实发布 works.json 需显式授权（authorized=True）")
    if dry_run:
        return {"dry_run": True, "key": key, "bytes": len(payload.encode("utf-8")), "written": False}

    # 通过临时文件传给客户端的 put_object（与上传器接口一致）
    fd, tmp = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        client.put_object(key, tmp, {"Content-Type": "application/json"})
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return {"dry_run": False, "key": key, "bytes": len(payload.encode("utf-8")), "written": True}
