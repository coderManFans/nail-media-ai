"""受控删除云端图片（命令行入口）。

用法：
  # 1) 先看云端对象与孤儿（只读列举，不读删除凭证）
  export COS_SECRET_ID=... COS_SECRET_KEY=... COS_BUCKET=... COS_REGION=...
  python scripts/delete_from_cloud.py --mode orphans --dry-run

  # 2) 删除指定 key（先 dry-run 预览）
  python scripts/delete_from_cloud.py --mode explicit --key nails/xxx.jpg --dry-run
  python scripts/delete_from_cloud.py --mode explicit --key nails/xxx.jpg --confirm-authorized

  # 3) 删除全部孤儿（真实删除，需显式授权）
  python scripts/delete_from_cloud.py --mode orphans --confirm-authorized

凭证只从环境变量读取，不落盘、不进日志。真实删除必须显式 --confirm-authorized。
注意：删除云端对象不可撤销；小程序端为静态清单，删后仍需改清单并重新提审才会下架。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from nail_media.service.cloud.export_manifest import load_manifest_rows  # noqa: E402
from nail_media.service.cloud.works_manifest import (  # noqa: E402
    build_works_payload,
    load_source_works,
    publish_works,
    remove_works_by_sha,
    sha_from_image_url,
)
from nail_media.tool.cloud.cos_uploader import (  # noqa: E402
    DeleteConfig,
    delete_keys,
    diff_orphan_keys,
    load_credentials_from_env,
    make_cos_client,
)

DEFAULT_PREFIX = "nails/"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="受控删除云端 COS 图片")
    p.add_argument("--mode", choices=("explicit", "orphans"), default="explicit",
                   help="explicit=按 --key 删除；orphans=删除云端有而清单无的孤儿")
    p.add_argument("--key", action="append", default=[], help="待删对象 key（可多次，explicit 模式用）")
    p.add_argument("--db", default="runtime/media-library/catalog.sqlite3", help="catalog 数据库路径")
    p.add_argument("--image-dir", default="runtime/media-library/images", help="本地图片目录")
    p.add_argument("--prefix", default=DEFAULT_PREFIX, help="云端前缀/删除白名单")
    p.add_argument("--dry-run", action="store_true", help="只统计不删除，不调用删除接口")
    p.add_argument("--limit", type=int, default=0, help="最多处理 N 个 key（0=全部）")
    p.add_argument("--max-retries", type=int, default=2, help="单对象删除失败重试上限")
    p.add_argument("--sync-manifest", action="store_true",
                   help="删除后从权威源剔除对应作品并重新发布 works.json（免提审下架）")
    p.add_argument("--source", default="config/works-source.json", help="权威源清单路径（--sync-manifest 用）")
    p.add_argument("--manifest-key", default="meta/works.json", help="云端 works.json 目标 key")
    p.add_argument(
        "--confirm-authorized", action="store_true",
        help="确认有权删除这些对象；真实删除必须显式给出",
    )
    return p


def collect_keys(args, client) -> tuple[list[str], int]:
    """返回 (待删 key 列表, 云端对象总数)。"""
    if args.mode == "explicit":
        return list(args.key), 0

    remote = client.list_keys(args.prefix)
    rows = load_manifest_rows(str(ROOT / args.db), str(ROOT / args.image_dir), args.prefix)
    manifest_keys = [r["cloud_key"] for r in rows]
    orphans = diff_orphan_keys(remote, manifest_keys)
    return orphans, len(remote)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    real_delete = not args.dry_run
    if real_delete and not args.confirm_authorized:
        print("错误：真实删除需显式 --confirm-authorized（确认有权删除这些对象）", file=sys.stderr)
        return 2

    try:
        creds = load_credentials_from_env()
        client = make_cos_client(creds)
    except (ValueError, RuntimeError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    try:
        keys, remote_total = collect_keys(args, client)
    except FileNotFoundError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    cfg = DeleteConfig(
        dry_run=args.dry_run,
        authorized=args.confirm_authorized,
        max_retries=args.max_retries,
        retry_interval=0.5,
        prefix_whitelist=args.prefix,
        limit=args.limit,
    )
    result = delete_keys(keys, client, cfg)

    # 删除联动：从权威源剔除已删 sha 并重新发布 works.json（免提审下架）
    sync_info = None
    if args.sync_manifest:
        # 只有白名单内、且实际删除成功（dry-run 时为将删）的 key 才参与剔除。
        # failed 的 key 云端对象仍在，不能从清单剔除；rejected 的 key 本就不在 nails/ 前缀。
        failed_keys = {f["key"] for f in result.failed}
        rejected_keys = {r["key"] for r in result.rejected}
        affected_keys = [
            k for k in keys
            if k not in failed_keys and k not in rejected_keys
        ]
        if args.limit:
            affected_keys = affected_keys[:args.limit]
        shas = [s for k in affected_keys for s in [sha_from_image_url(k)] if s]
        source_path = ROOT / args.source
        try:
            source_works = load_source_works(str(source_path))
        except (OSError, ValueError) as exc:
            print(f"错误：读取源清单失败: {exc}", file=sys.stderr)
            return 2
        kept, removed = remove_works_by_sha(source_works, shas)
        payload_json = build_works_payload(kept)
        if args.dry_run:
            sync_info = {"dry_run": True, "would_remove_works": removed, "remaining_works": len(kept)}
        else:
            # 写回权威源（下次发布以此为基准）
            source_path.write_text(json.dumps(kept, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            pub = publish_works(client, payload_json, args.manifest_key,
                                authorized=args.confirm_authorized, dry_run=False)
            sync_info = {"removed_works": removed, "remaining_works": len(kept), **pub}

    payload = {
        "mode": args.mode,
        "dry_run": args.dry_run,
        "bucket": creds.bucket,
        "remote_total": remote_total,
        "candidate_keys": len(keys),
        "deleted": result.deleted,
        "skipped": result.skipped,
        "would_delete": result.would_delete,
        "rejected": result.rejected,
        "failed": result.failed,
    }
    if sync_info is not None:
        payload["manifest_sync"] = sync_info
    print(json.dumps(payload, ensure_ascii=False))
    if result.failed:
        for f in result.failed[:10]:
            print("  失败:", f["key"], "-", f["error"], file=sys.stderr)
    return 0 if not result.failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
