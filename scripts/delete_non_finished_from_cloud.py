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
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from nail_media.service.cloud.cloud_inventory import (  # noqa: E402,F401
    CONTENT_TYPES,
    DEFAULT_PREFIX,
    KEY_RE,
    _json_dict,
    _sha_from_key,
    load_local_content_types,
    select_non_finished_keys,
)
from nail_media.tool.cloud.cos_uploader import (  # noqa: E402
    DeleteConfig,
    delete_keys,
    load_credentials_from_env,
    make_cos_client,
)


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
