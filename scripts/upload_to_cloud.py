"""把合格美甲图导出并批量上传到云存储（命令行入口）。

用法：
  # 1) 先看会传哪些（不联网、不写凭证）
  python scripts/upload_to_cloud.py --dry-run

  # 2) 环境开通后，只传 1 张做真机验证
  export COS_SECRET_ID=... COS_SECRET_KEY=... COS_BUCKET=... COS_REGION=...
  python scripts/upload_to_cloud.py --limit 1 --confirm-authorized

凭证只从环境变量读取，不落盘、不进日志。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from nail_media.service.cloud.export_manifest import (  # noqa: E402
    load_manifest_rows,
    render_manifest_jsonl,
)
from nail_media.tool.cloud.cos_uploader import (  # noqa: E402
    UploaderConfig,
    load_credentials_from_env,
    make_cos_client,
    upload_manifest,
)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="导出合格美甲图并批量上传到 COS")
    p.add_argument("--db", default="runtime/media-library/catalog.sqlite3", help="catalog 数据库路径")
    p.add_argument("--image-dir", default="runtime/media-library/images", help="本地图片目录")
    p.add_argument("--prefix", default="nails/", help="云端目标目录前缀")
    p.add_argument("--manifest-out", default=None, help="可选：把 manifest 写到此文件")
    p.add_argument("--dry-run", action="store_true", help="只统计不上传，不读凭证")
    p.add_argument("--limit", type=int, default=0, help="最多处理 N 张（0=全部），用于先验证 1 张")
    p.add_argument("--skip-existing", action="store_true", default=True, help="跳过云端已存在对象（默认开）")
    p.add_argument("--max-retries", type=int, default=2, help="单文件上传失败重试上限")
    p.add_argument("--fileid-meta", default=None, help="可选：x-cos-meta-fileid 元数据（来自微信接口）")
    p.add_argument(
        "--confirm-authorized",
        action="store_true",
        help="确认仅上传自有/已授权素材；真实上传必须显式给出",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    rows = load_manifest_rows(str(ROOT / args.db), str(ROOT / args.image_dir), args.prefix)
    if args.limit > 0:
        rows = rows[: args.limit]

    if args.manifest_out:
        Path(args.manifest_out).write_text(
            render_manifest_jsonl(rows) + "\n", encoding="utf-8"
        )

    if args.dry_run:
        print(f"[dry-run] 合格图 {len(rows)} 张，目标前缀 {args.prefix}")
        for r in rows[:5]:
            print("  -", r["cloud_key"])
        if len(rows) > 5:
            print(f"  ... 其余 {len(rows) - 5} 张")
        return 0

    if not args.confirm_authorized:
        print("错误：真实上传需显式 --confirm-authorized（确认仅上传自有/已授权素材）", file=sys.stderr)
        return 2

    try:
        creds = load_credentials_from_env()
        client = make_cos_client(creds)
    except (ValueError, RuntimeError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    cfg = UploaderConfig(
        dry_run=False,
        skip_existing=args.skip_existing,
        max_retries=args.max_retries,
        fileid_meta=args.fileid_meta,
    )
    result = upload_manifest(rows, client, cfg)

    print(
        json.dumps(
            {
                "bucket": creds.bucket,
                "region": creds.region,
                "total": len(rows),
                "uploaded": result.uploaded,
                "skipped": result.skipped,
                "failed": len(result.failed),
            },
            ensure_ascii=False,
        )
    )
    if result.failed:
        for f in result.failed[:10]:
            print("  失败:", f["cloud_key"], "-", f["error"], file=sys.stderr)
    return 0 if not result.failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
