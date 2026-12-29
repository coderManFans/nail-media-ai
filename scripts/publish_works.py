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

from nail_media.common.production_lock import production_lock  # noqa: E402
from nail_media.service.cloud.works_manifest import (  # noqa: E402
    DEFAULT_KEY,
    build_works_payload,
    filter_finished_works,
    load_finished_shas,
    load_source_works,
    publish_works,
    validate_works,
)
from nail_media.tool.cloud.cos_uploader import (  # noqa: E402
    load_credentials_from_env,
    make_cos_client,
)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="发布云端动态作品清单 works.json")
    p.add_argument("--source", default="config/works-source.json", help="权威源清单 JSON 路径")
    p.add_argument("--key", default=DEFAULT_KEY, help="云端目标 key")
    p.add_argument("--db", default="runtime/media-library/catalog.sqlite3",
                   help="素材库数据库路径（按内容类型 finished 过滤）")
    p.add_argument("--dry-run", action="store_true", help="只统计不上传，不读凭证")
    p.add_argument("--confirm-authorized", action="store_true", help="确认有权发布；真实发布必须显式给出")
    return p


def run_locked_publish(payload: str, key: str, *, authorized: bool, dry_run: bool,
                       root: Path) -> dict:
    """所有既有 publish 脚本统一走生产锁 + 清单文件锁（EDIT1-BR-007）。"""
    import fcntl

    # 与加工发布服务共用同一把生产锁与清单锁（同一个素材库根目录）
    lock_dir = root / "runtime" / "media-library"
    lock_dir.mkdir(parents=True, exist_ok=True)
    client = None
    if not dry_run:
        try:
            creds = load_credentials_from_env()
            client = make_cos_client(creds)
        except (ValueError, RuntimeError) as exc:
            print(f"错误：{exc}", file=sys.stderr)
            raise SystemExit(2)
    with production_lock(lock_dir):
        with (lock_dir / "works-manifest.lock").open("a") as fh:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print("错误：清单发布锁被占用", file=sys.stderr)
                raise SystemExit(2)
            try:
                return publish_works(client, payload, key, authorized=authorized, dry_run=dry_run)
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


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

    problems = validate_works(works)
    if problems:
        print("错误：作品清单校验失败：" + "；".join(problems[:5]), file=sys.stderr)
        return 2

    # COS-BR-005：小程序云端作品清单只发布内容类型为 finished 的美甲成品
    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    try:
        finished_shas = load_finished_shas(str(db_path))
    except Exception as exc:
        print(f"错误：读取素材标签失败：{exc}", file=sys.stderr)
        return 2
    published, excluded = filter_finished_works(works, finished_shas)
    payload = build_works_payload(published)

    result = run_locked_publish(
        payload,
        args.key,
        authorized=args.confirm_authorized,
        dry_run=args.dry_run,
        root=ROOT,
    )
    print(json.dumps({"works": len(published), "excluded_not_finished": excluded,
                      **result}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
