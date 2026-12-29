"""ARCHIVE-BR-002：确认权利 + 仓库/分支/干净度校验，任一条不满足就拒绝。

用本地 bare 仓库当 origin（file 路径进白名单注入），全程离线，
既验证拒绝路径，也跑通一次真实的 stage→commit→push。
"""
import json
import sqlite3
import subprocess

import pytest

from nail_media.repository.catalog import Catalog
from nail_media.service.archive import archive, sync as sync_module
from nail_media.service.archive.guard import require_confirmation, verify_checkout


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


@pytest.fixture
def library(tmp_path):
    """一个干净的分支 main 的归档 checkout，origin 是本地 bare 仓库。"""
    bare = tmp_path / "archive.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(bare)], check=True,
                   capture_output=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "init", "-b", "main", str(seed)], check=True, capture_output=True)
    git(seed, "config", "user.email", "t@example.invalid")
    git(seed, "config", "user.name", "t")
    (seed / "catalog").mkdir()
    (seed / "catalog" / "media.jsonl").write_text("", encoding="utf-8")
    git(seed, "add", "-A")
    git(seed, "commit", "-m", "seed")
    git(seed, "remote", "add", "origin", str(bare))
    git(seed, "push", "origin", "HEAD:main")
    clone = tmp_path / "checkout"
    subprocess.run(["git", "clone", str(bare), str(clone)], check=True, capture_output=True)
    git(clone, "config", "user.email", "t@example.invalid")
    git(clone, "config", "user.name", "t")
    db = tmp_path / "catalog.sqlite3"
    Catalog(db).export(tmp_path / "empty.jsonl")
    return {"root": clone, "bare": bare, "db": db,
            "allowed": frozenset({str(bare)})}


def test_clean_checkout_on_main_passes(library):
    root = verify_checkout(library["root"], allowed_remotes=library["allowed"],
                           branch="main", require_clean=True)
    assert root == library["root"].resolve()


def test_other_repository_is_refused(library):
    with pytest.raises(ValueError, match="Unexpected archive repository"):
        verify_checkout(library["root"], allowed_remotes=frozenset({"https://example.com/x.git"}))


def test_wrong_branch_is_refused(library):
    git(library["root"], "checkout", "-b", "dev")
    with pytest.raises(ValueError, match="must be on main"):
        verify_checkout(library["root"], allowed_remotes=library["allowed"], branch="main")


def test_dirty_worktree_is_refused(library):
    (library["root"] / "catalog" / "media.jsonl").write_text('{"id":"x"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="must be clean"):
        verify_checkout(library["root"], allowed_remotes=library["allowed"],
                        branch="main", require_clean=True)


def test_nested_checkout_is_refused(library):
    nested = library["root"] / "catalog"
    with pytest.raises(ValueError, match="dedicated repository checkout"):
        verify_checkout(nested, allowed_remotes=library["allowed"])


def test_missing_confirmation_stops_before_any_git_write(library):
    head = git(library["root"], "rev-parse", "HEAD")
    with pytest.raises(PermissionError):
        sync_module.sync(library["db"], library["root"], confirmed=False)
    assert git(library["root"], "rev-parse", "HEAD") == head
    assert (library["root"] / "catalog" / "media.jsonl").read_text() == ""


def test_sync_publishes_only_metadata_and_is_idempotent(library):
    count = sync_module.sync(library["db"], library["root"], confirmed=True,
                            allowed_remotes=library["allowed"])
    assert count == 0                                    # 空库导出 0 条记录
    head = git(library["root"], "rev-parse", "HEAD")
    assert git(library["root"], "status", "--porcelain") == ""   # 没有遗留改动
    # 第二次同步：没有新内容就不产生新提交
    sync_module.sync(library["db"], library["root"], confirmed=True,
                     allowed_remotes=library["allowed"])
    assert git(library["root"], "rev-parse", "HEAD") == head


def test_confirmation_helper_is_explicit():
    with pytest.raises(PermissionError):
        require_confirmation(False)
    assert require_confirmation(True) is None


def test_stage_refuses_a_foreign_remote(library):
    with pytest.raises(ValueError, match="Unexpected archive repository"):
        archive.stage_catalog(library["db"], library["root"],
                              allowed_remotes=frozenset({"https://example.com/x.git"}))
