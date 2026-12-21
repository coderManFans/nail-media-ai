"""发布云端动态作品清单 works.json（命令行入口）。

用法：
  # 1) 预览（不联网、不读凭证）
  python scripts/publish_works.py --dry-run

  # 2) 真实发布（需显式授权 + 环境变量凭证）
  export COS_SECRET_ID=... COS_SECRET_KEY=... COS_BUCKET=... COS_REGION=...
  python scripts/publish_works.py --confirm-authorized

权威源为 config/works-source.json（331 条作品）。发布到 meta/works.json（独立前缀）。
凭证只从环境变量读取，不落盘、不进日志。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from nail_media.service.cloud.works_manifest import (  # noqa: E402
    DEFAULT_KEY,
    build_works_payload,
    load_source_works,
    publish_works,
)
from nail_media.tool.cloud.cos_uploader import (  # noqa: E402
    load_credentials_from_env,
    make_cos_client,
)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="发布云端动态作品清单 works.json")
    p.add_argument("--source", default="config/works-source.json", help="权威源清单 JSON 路径")
    p.add_argument("--key", default=DEFAULT_KEY, help="云端目标 key")
    p.add_argument("--dry-run", action="store_true", help="只统计不上传，不读凭证")
    p.add_argument("--confirm-authorized", action="store_true", help="确认有权发布；真实发布必须显式给出")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if not args.dry_run and not args.confirm_authorized:
        print("错误：真实发布需显式 --confirm-authorized", file=sys.stderr)
        return 2

    try:
        works = load_source_works(str(ROOT / args.source))
    except (OSError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    payload = build_works_payload(works)

    client = None
    if not args.dry_run:
        try:
            creds = load_credentials_from_env()
            client = make_cos_client(creds)
        except (ValueError, RuntimeError) as exc:
            print(f"错误：{exc}", file=sys.stderr)
            return 2

    result = publish_works(
        client,
        payload,
        args.key,
        authorized=args.confirm_authorized,
        dry_run=args.dry_run,
    )
    print(json.dumps({"works": len(works), **result}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
