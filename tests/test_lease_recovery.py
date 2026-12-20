"""TASK-BR-007：租约恢复入口统一——时间不能证明进程退出，只有持锁才能恢复。"""
import ast
import warnings
from pathlib import Path

import pytest

from nail_media.repository.task_store import TaskStore

REPO = Path(__file__).resolve().parents[1]


def test_legacy_recover_never_reclaims_and_warns(tmp_path):
    store = TaskStore(tmp_path / "tasks.sqlite3")
    store.register([{"id": "t1"}])
    assert store.claim("t1")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert store.recover(stale_after=1, now=10 ** 12) == 0
    assert any(issubclass(w.category, DeprecationWarning) for w in caught)
    assert store.rows()[0]["status"] == "running"


def test_only_the_exclusive_entry_recovers_running_work(tmp_path):
    store = TaskStore(tmp_path / "tasks.sqlite3")
    store.register([{"id": "t1"}])
    store.claim("t1")
    assert store.recover_exclusive() == 1
    assert store.rows()[0]["status"] == "blocked"


def test_no_production_module_calls_the_legacy_recover():
    """防止有人又把"超时就恢复"的旧入口接回去。"""
    offenders = []
    for path in (REPO / "nail_media").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "recover"):
                offenders.append(f"{path.relative_to(REPO)}:{node.lineno}")
    assert offenders == []


def test_cli_recover_after_is_marked_deprecated():
    import subprocess
    import sys
    out = subprocess.run([sys.executable, "-m", "nail_media.service.collection.loop", "--help"],
                         capture_output=True, text=True, timeout=120)
    text = out.stdout + out.stderr
    assert "--recover-after" in text and "Deprecated" in text
