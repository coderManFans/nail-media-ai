"""按本地素材内容类型清理云端非美甲成品图片（命令行入口）。

规则（COS-BR-007）：
- 读取本地 catalog.sqlite3，人工标签优先于 AI 标签；
- 只有内容类型为 finished 的素材保留云端对象；process / product / unrelated / unknown
  以及缺失标签的本地素材视为非成品；
- 只匹配云端 nails/ 下形如 <sha>.<ext> 的原图对象，跳过 nails/derivatives/ 成品与其它前缀；
- 云端存在但本地找不到对应素材的对象不删除，只统计为 remote_unknown；
- dry-run 不调用删除接口；真实删除必须显式 --confirm-authorized，凭证只从环境变量读取。

用法：
  export COS_SECRET_ID=... COS_SECRET_KEY=... COS_BUCKET=... COS_REGION=...
  python scripts/delete_non_finished_from_cloud.py --dry-run
  python scripts/delete_non_finished_from_cloud.py --confirm-authorized
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from nail_media.tool.cloud.cos_uploader import (  # noqa: E402
    DeleteConfig,
    delete_keys,
    load_credentials_from_env,
    make_cos_client,
)

DEFAULT_PREFIX = "nails/"
CONTENT_TYPES = ("finished", "process", "product", "unrelated", "unknown")
KEY_RE = re.compile(r"^([0-9a-f]{64})\.(jpg|jpeg|png|webp)$", re.IGNORECASE)


def _json_dict(value) -> dict:
    try:
        data = json.loads(value or "{}")
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


def load_local_content_types(db_path: str) -> dict[str, dict]:
    """返回本地每个素材的有效内容类型（manual_tags 优先于 AI 标签）。"""
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        tables = {r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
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


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="按本地内容类型清理云端非美甲成品图片")
    p.add_argument("--db", default="runtime/media-library/catalog.sqlite3",
                   help="catalog 数据库路径")
    p.add_argument("--prefix", default=DEFAULT_PREFIX,
                   help="云端原图目录前缀（同时作为删除白名单）")
    p.add_argument("--dry-run", action="store_true",
                   help="只统计/对比，不调用删除接口")
    p.add_argument("--limit", type=int, default=0,
                   help="最多删除 N 个对象（0=全部）")
    p.add_argument("--max-retries", type=int, default=2,
                   help="单对象删除失败重试上限")
    p.add_argument("--confirm-authorized", action="store_true",
                   help="确认有权删除这些非美甲成品对象；真实删除必须显式给出")
    return p


def run_cleanup(args, client) -> tuple[int, dict]:
    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    try:
        local = load_local_content_types(str(db_path))
    except (OSError, ValueError, sqlite3.Error) as exc:
        return 2, {"error": f"读取本地素材标签失败: {exc}"}

    prefix = args.prefix if args.prefix.endswith("/") or not args.prefix else args.prefix + "/"
    remote = client.list_keys(prefix)
    selected = select_non_finished_keys(remote, local, prefix)
    cfg = DeleteConfig(
        dry_run=args.dry_run,
        authorized=args.confirm_authorized,
        max_retries=args.max_retries,
        retry_interval=0.0,
        prefix_whitelist=prefix,
        limit=args.limit,
    )
    result = delete_keys(selected["candidate_keys"], client, cfg)
    local_counts: dict[str, int] = {}
    for record in local.values():
        local_counts[record["content_type"]] = local_counts.get(
            record["content_type"], 0) + 1
    payload = {
        "dry_run": args.dry_run,
        "prefix": prefix,
        "local_total": len(local),
        "local_counts": local_counts,
        "local_non_finished": sum(
            count for ctype, count in local_counts.items() if ctype != "finished"),
        "remote_total": len(remote),
        "candidate_keys": len(selected["candidate_keys"]),
        "candidate_breakdown": selected["breakdown"],
        "skipped_finished": selected["skipped_finished"],
        "remote_unknown": selected["remote_unknown"],
        "ignored_keys": selected["ignored_keys"],
        "sample_keys": selected["candidate_keys"][:10],
        "deleted": result.deleted,
        "would_delete": result.would_delete,
        "skipped": result.skipped,
        "rejected": result.rejected,
        "failed": result.failed,
    }
    return (1 if result.failed else 0), payload


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.dry_run and not args.confirm_authorized:
        print("错误：真实删除需显式 --confirm-authorized", file=sys.stderr)
        return 2
    try:
        creds = load_credentials_from_env()
        client = make_cos_client(creds)
    except (ValueError, RuntimeError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    code, payload = run_cleanup(args, client)
    payload = {"bucket": creds.bucket, **payload}
    print(json.dumps(payload, ensure_ascii=False))
    for item in payload.get("failed", [])[:10]:
        print("  失败:", item.get("key"), "-", item.get("error"), file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
