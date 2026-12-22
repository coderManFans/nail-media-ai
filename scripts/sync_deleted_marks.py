"""同步云端删除标记到本地权威源（命令行入口）。

背景：美甲师在小程序后台删除作品时，云函数会把删除记录写入云存储
meta/deleted_marks.json。本命令拉取这些标记，从 config/works-source.json
剔除对应作品，防止下次 publish_works 把已删作品复活。

用法：
  # 预览（只读云端标记，不写本地权威源）
  python scripts/sync_deleted_marks.py --dry-run

  # 真实同步（写回权威源并重发 works.json，需显式授权 + 环境变量凭证）
  source ~/.cos_env
  python scripts/sync_deleted_marks.py --confirm-authorized

deleted_marks.json 为公有读，读取走 HTTPS 直链、不需要凭证；写回权威源与重发
works.json 才需要 COS 凭证（只从环境变量读取，不落盘）。
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from nail_media.service.cloud.works_manifest import (  # noqa: E402
    DEFAULT_KEY,
    apply_deleted_marks,
    build_works_payload,
    load_source_works,
    publish_works,
    shas_from_deleted_marks,
)
from nail_media.tool.cloud.cos_uploader import (  # noqa: E402
    load_credentials_from_env,
    make_cos_client,
)

DEFAULT_MARKS_URL = (
    "https://6368-chilly-sloth-d3g866iwx1c812c87-1569944447.cos.ap-shanghai.myqcloud.com/"
    "meta/deleted_marks.json"
)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="同步云端删除标记到本地权威源")
    p.add_argument("--source", default="config/works-source.json", help="权威源清单 JSON 路径")
    p.add_argument("--marks-url", default=DEFAULT_MARKS_URL, help="云端删除标记直链（公有读）")
    p.add_argument("--works-key", default=DEFAULT_KEY, help="云端 works.json 目标 key")
    p.add_argument("--dry-run", action="store_true", help="只统计剔除数，不写权威源、不发云端")
    p.add_argument("--confirm-authorized", action="store_true", help="确认有权写回；真实同步必须显式给出")
    return p


def fetch_marks(url: str) -> list[dict]:
    """从公有读直链拉取删除标记；404/空视为无标记。"""
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        # 文件尚未创建（还没有任何删除）视为空
        return []


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if not args.dry_run and not args.confirm_authorized:
        print("错误：真实同步需显式 --confirm-authorized", file=sys.stderr)
        return 2

    try:
        works = load_source_works(str(ROOT / args.source))
    except (OSError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    marks = fetch_marks(args.marks_url)
    shas = shas_from_deleted_marks(marks)
    kept, removed = apply_deleted_marks(works, shas)

    if args.dry_run:
        print(json.dumps({
            "dry_run": True,
            "marks": len(marks),
            "deleted_shas": len(shas),
            "would_remove_works": removed,
            "remaining_works": len(kept),
            "written": False,
        }, ensure_ascii=False))
        return 0

    # 凭证只用于重发 works.json
    try:
        creds = load_credentials_from_env()
        client = make_cos_client(creds)
    except (ValueError, RuntimeError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    # 写回权威源
    source_path = ROOT / args.source
    source_path.write_text(
        json.dumps(kept, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    # 重发 works.json（与权威源保持一致）
    pub = publish_works(
        client, build_works_payload(kept), args.works_key,
        authorized=args.confirm_authorized, dry_run=False,
    )
    print(json.dumps({
        "dry_run": False,
        "marks": len(marks),
        "deleted_shas": len(shas),
        "removed_works": removed,
        "remaining_works": len(kept),
        "source_written": True,
        **pub,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
