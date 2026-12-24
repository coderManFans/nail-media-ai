"""归档前的门槛检查：只有"确认过权利 + 目标仓库/分支/工作区都对"才允许写。

这些检查原先散落在 `archive.py` 与 `sync.py` 里各写一份，两处白名单还略有差别，
而且因为和 `git pull/push` 混在同一个函数里，根本没有办法自动化验证。
抽出来以后：检查是纯读操作，可以拿本地 bare 仓库当 origin 完整测一遍。
"""
from __future__ import annotations

import subprocess
from pathlib import Path

# 只允许把元数据推到这一个私有仓库；任何其它 origin 一律拒绝
ALLOWED_REMOTES = frozenset({
    "https://github.com/coderManFans/nail-media-data.git",
    "https://github.com/coderManFans/nail-media-data",
    "git@github.com:coderManFans/nail-media-data.git",
})
ARCHIVE_BRANCH = "main"


def require_confirmation(confirmed: bool) -> None:
    if not confirmed:
        raise PermissionError("Confirm metadata publication rights and private repository")


def git(root, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def verify_checkout(checkout, *, allowed_remotes=ALLOWED_REMOTES, branch=None,
                    require_clean=False) -> Path:
    """校验归档目录；不满足任一条就抛错，不做"尽力而为"的推送。"""
    root = Path(checkout).resolve()
    try:
        actual = Path(git(root, "rev-parse", "--show-toplevel")).resolve()
    except subprocess.CalledProcessError as exc:
        raise ValueError("Archive checkout is not a git repository") from exc
    if actual != root:
        raise ValueError("Expected a dedicated repository checkout")
    if git(root, "remote", "get-url", "origin") not in allowed_remotes:
        raise ValueError("Unexpected archive repository")
    if branch is not None and git(root, "branch", "--show-current") != branch:
        raise ValueError(f"Archive checkout must be on {branch}")
    if require_clean and git(root, "status", "--porcelain"):
        raise ValueError("Archive checkout must be clean")
    return root