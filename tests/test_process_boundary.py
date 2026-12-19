"""Real offline process boundary; no network or model dependencies."""
import subprocess
import sys
import pytest
from nail_media.common.production_lock import production_lock

def test_inherited_lock_survives_parent_close(tmp_path):
    import fcntl
    child_code = """
import sys
from nail_media.common.production_lock import production_lock
with production_lock(sys.argv[1], int(sys.argv[2])):
    print('ready', flush=True)
    sys.stdin.readline()
"""
    with (tmp_path / "production.lock").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        child = subprocess.Popen(
            [sys.executable, "-c", child_code, str(tmp_path), str(guard.fileno())],
            pass_fds=(guard.fileno(),), stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, text=True,
        )
    try:
        import select
        assert select.select([child.stdout], [], [], 10)[0]
        assert child.stdout.readline().strip() == "ready"
        with pytest.raises(BlockingIOError):
            with production_lock(tmp_path):
                pass
        child.terminate()
        child.wait(timeout=10)
        with production_lock(tmp_path):
            pass
    finally:
        if child.poll() is None:
            child.kill()
        child.communicate(timeout=10)
