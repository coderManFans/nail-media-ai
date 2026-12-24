"""云端动态作品清单（works.json）生成与发布（DYN-BR-001..003）。

纯函数与受控发布：不读取凭证、不主动构造客户端，凭证与客户端由调用方注入。
works.json 放独立前缀 meta/，不进 nails/ 孤儿检测，也不被删除白名单误删。
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import tempfile
from typing import Any, Iterable, Protocol


DEFAULT_KEY = "meta/works.json"
DERIVATIVE_PREFIX = "nails/derivatives/"
_SHA_RE = re.compile(r"/([0-9a-f]{64})\.(?:jpg|jpeg|png|webp)(?:\?|$)", re.I)
_DERIVATIVE_RE = re.compile(
    r"/nails/derivatives/([0-9a-f]{64})/([0-9a-f]{64})\.(?:jpg|jpeg|png|webp)(?:\?|$)", re.I)
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


class PutClientProtocol(Protocol):
    def put_object(self, key: str, local_path: str, headers: dict) -> dict: ...


def sha_from_image_url(url: str) -> str | None:
    """从 COS 图片 URL 提取 64 位 sha；识别不了返回 None。"""
    match = _SHA_RE.search(url or "")
    return match.group(1).lower() if match else None


def source_sha_from_image_url(url: str) -> str | None:
    """取图片 URL 的**原图身份**：成品 URL 取路径里的 source_sha，普通 URL 取文件名 sha。"""
    match = _DERIVATIVE_RE.search(url or "")
    if match:
        return match.group(1).lower()
    return sha_from_image_url(url)


def source_shas_of_work(work: dict) -> set[str]:
    """作品的原图身份集合：imageSources 优先，旧作品从 URL 提取（含成品 URL 的源段）。"""
    sources = work.get("imageSources")
    shas: set[str] = set()
    if isinstance(sources, list):
        for item in sources:
            sha = str((item or {}).get("sourceSha", "")).lower()
            if _HEX64.match(sha):
                shas.add(sha)
    if not isinstance(sources, list) or len(sources) != len(work.get("images") or []):
        for url in work.get("images") or []:
            sha = source_sha_from_image_url(url)
            if sha:
                shas.add(sha)
    return shas


def derivative_keys_of_works(works: Iterable[dict]) -> set[str]:
    """作品当前引用的成品对象 key（nails/derivatives/...），用于删除/孤儿保护。"""
    keys: set[str] = set()
    for work in works or []:
        for url in work.get("images") or []:
            marker = url.find("/" + DERIVATIVE_PREFIX)
            if marker < 0:
                continue
            key = url[marker + 1:].split("?")[0]
            if key.startswith(DERIVATIVE_PREFIX):
                keys.add(key)
    return keys


def apply_image_source(work: dict, slot: int, *, source_sha: str, derivative_id: str,
                       output_sha: str, new_url: str) -> dict:
    """返回替换了第 slot 张图片及其 imageSources 条目的新作品（不改原对象）。

    旧作品没有 imageSources 时按旧 URL 补齐同序数组；sourceSha 必须与该位置一致，
    绝不用成品 output_sha 当作品身份。
    """
    images = list(work.get("images") or [])
    if not 0 <= slot < len(images):
        raise ValueError("slot 超出作品图片范围")
    existing = work.get("imageSources")
    entries: list[dict] = []
    for index, url in enumerate(images):
        current = existing[index] if isinstance(existing, list) and index < len(existing) else None
        if isinstance(current, dict) and current.get("sourceSha"):
            entries.append(dict(current))
            continue
        entries.append({
            "sourceSha": source_sha_from_image_url(url) or "",
            "derivativeId": None,
            "outputSha": sha_from_image_url(url) or "",
        })
    if entries[slot]["sourceSha"] and entries[slot]["sourceSha"] != source_sha:
        raise ValueError("slot 的原图身份与待发布成品不一致")
    entries[slot] = {"sourceSha": source_sha, "derivativeId": derivative_id,
                     "outputSha": output_sha}
    images[slot] = new_url
    updated = dict(work)
    updated["images"] = images
    updated["imageSources"] = entries
    return updated


def validate_works(works: Iterable[dict]) -> list[str]:
    """校验作品清单的图片身份字段；返回问题列表（空 = 通过）。"""
    problems: list[str] = []
    for work in works or []:
        work_id = str((work or {}).get("id", ""))
        images = (work or {}).get("images") or []
        sources = (work or {}).get("imageSources")
        if sources is None:
            for index, url in enumerate(images):
                if DERIVATIVE_PREFIX in (url or ""):
                    problems.append(
                        f"{work_id}: images[{index}] 是成品 URL 但缺少 imageSources，"
                        "禁止按成品 SHA 认作品")
            continue
        if not isinstance(sources, list) or len(sources) != len(images):
            problems.append(f"{work_id}: imageSources 必须与 images 等长同序")
            continue
        for index, (url, item) in enumerate(zip(images, sources)):
            if not isinstance(item, dict):
                problems.append(f"{work_id}: imageSources[{index}] 必须是对象")
                continue
            source_sha = str(item.get("sourceSha", "")).lower()
            output_sha = str(item.get("outputSha", "")).lower()
            if not _HEX64.match(source_sha):
                problems.append(f"{work_id}: imageSources[{index}].sourceSha 非 64 位 hex")
            if output_sha and not _HEX64.match(output_sha):
                problems.append(f"{work_id}: imageSources[{index}].outputSha 非 64 位 hex")
            url_source = source_sha_from_image_url(url)
            if url_source and url_source != source_sha:
                problems.append(
                    f"{work_id}: imageSources[{index}].sourceSha 与 URL 原图身份不一致")
            if DERIVATIVE_PREFIX in (url or "") and not item.get("derivativeId"):
                problems.append(f"{work_id}: imageSources[{index}] 缺少 derivativeId")
    return problems


def load_finished_shas(db_path: str) -> set[str]:
    """读取素材库中内容类型为 finished 的原图 sha 集合（人工标签优先）。

    小程序可见性白名单：只有 finished 美甲成品允许出现在云端作品清单；
    历史 payload 缺失 content_type 的素材视为不合格，不会被发布。
    """
    records: dict[str, dict] = {}
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        tables = {row[0] for row in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if "image_tags" in tables:
            for sha, payload in con.execute(
                    "SELECT image_sha, payload FROM image_tags "
                    "WHERE model='qwen2.5vl:7b' AND version='v2' AND status='success'"):
                try:
                    data = json.loads(payload or "{}")
                except (ValueError, TypeError):
                    continue
                records[str(sha).lower()] = {
                    "content_type": data.get("content_type"),
                    "has_face": bool(data.get("has_face", False)),
                }
        if "manual_tags" in tables:
            for sha, payload in con.execute("SELECT image_sha, payload FROM manual_tags"):
                sha = str(sha).lower()
                try:
                    data = json.loads(payload or "{}")
                except (ValueError, TypeError):
                    continue
                if not isinstance(data, dict):
                    continue
                record = records.setdefault(sha, {"content_type": None, "has_face": False})
                if data.get("content_type") in (
                        "finished", "process", "product", "unrelated", "unknown"):
                    record["content_type"] = data["content_type"]
                if isinstance(data.get("has_face"), bool):
                    record["has_face"] = data["has_face"]
    finally:
        con.close()
    return {sha for sha, record in records.items()
            if record["content_type"] == "finished" and not record["has_face"]}


def filter_finished_works(works: Iterable[dict],
                          finished_shas: set[str]) -> tuple[list[dict], int]:
    """只保留所有原图身份都在 finished 集合中的作品，返回 (保留列表, 剔除数)。"""
    kept: list[dict] = []
    excluded = 0
    allowed = {str(s).lower() for s in finished_shas}
    for work in works or []:
        shas = source_shas_of_work(work)
        if shas and shas <= allowed:
            kept.append(dict(work))
        else:
            excluded += 1
    return kept, excluded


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
        item_shas = source_shas_of_work(w)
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
        item_shas = source_shas_of_work(w)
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
