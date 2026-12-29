"""TASK-BR-007 锁协议：所有写库入口都必须继承/取得生产锁。

这条规则以前没有测试，实际漏掉了 tags/index/review/recommend 四个作业：
它们由后台启动后父进程已释放锁，等于裸写同一个 SQLite。
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from nail_media.common.production_lock import production_lock

WRITE_ENTRYPOINTS = [
    "nail_media.service.tagging.tag_pipeline",
    "nail_media.service.tagging.tag_review",
    "nail_media.service.tagging.ocr_backfill",
    "nail_media.service.search.recommendation",
    "nail_media.service.search.visual_search",
    "nail_media.service.part_review",
    "nail_media.task.postprocess",
    "nail_media.task.collection_admin",
]


def test_inherited_fd_must_belong_to_the_same_root(tmp_path):
    other = tmp_path / "other.lock"
    other.write_text("")
    root = tmp_path / "library"
    with other.open("a") as foreign:
        with pytest.raises(ValueError):
            with production_lock(root, foreign.fileno()):
                pass


def test_correct_inherited_fd_is_accepted(tmp_path):
    root = tmp_path / "library"
    root.mkdir(parents=True)
    with (root / "production.lock").open("a") as mine:
        with production_lock(root, mine.fileno()):
            pass


def test_second_holder_is_blocked(tmp_path):
    root = tmp_path / "library"
    with production_lock(root):
        with pytest.raises(BlockingIOError):
            with production_lock(root):
                pass


@pytest.mark.parametrize("module", WRITE_ENTRYPOINTS)
def test_entrypoint_accepts_lock_fd(module):
    out = subprocess.run([sys.executable, "-m", module, "--help"],
                         capture_output=True, text=True, timeout=120)
    assert "--lock-fd" in (out.stdout + out.stderr), module


def test_entrypoint_rejects_a_foreign_lock(tmp_path):
    """传了别的文件的 fd 必须直接失败，而不是继续裸写。"""
    root = tmp_path / "library"
    (root / "images").mkdir(parents=True)
    (root / "catalog.sqlite3").write_bytes(b"")
    foreign = tmp_path / "foreign.lock"
    foreign.write_text("")
    with foreign.open("a") as handle:
        result = subprocess.run(
            [sys.executable, "-m", "nail_media.service.tagging.ocr_backfill",
             "--root", str(root), "--limit", "1", "--lock-fd", str(handle.fileno())],
            capture_output=True, text=True, timeout=120, pass_fds=(handle.fileno(),))
    assert result.returncode != 0
    assert "Inherited lock does not match production root" in (result.stdout + result.stderr)


def test_local_jobs_passes_the_lock_to_every_kind(tmp_path, monkeypatch):
    """后台作业即使脱离父进程，也要继续持有生产锁。"""
    from nail_media.task import local_jobs
    captured = {}

    class FakePopen:
        def __init__(self, command, **kwargs):
            captured["command"] = command
            captured["pass_fds"] = kwargs.get("pass_fds")
            self.pid = 1234

        def poll(self):
            return None

    monkeypatch.setattr(local_jobs.subprocess, "Popen", FakePopen)
    for kind, extra in (("tags", {}), ("index", {}), ("review", {}), ("recommend", {})):
        jobs = local_jobs.Jobs(tmp_path)
        jobs.start(kind, 5, **extra)
        assert "--lock-fd" in captured["command"], kind
        assert captured["pass_fds"], kind
        jobs.process = None
