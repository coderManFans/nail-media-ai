import fcntl
import subprocess
import sys
import pytest
from nail_media.common.production_lock import production_lock
from nail_media.task import collection_admin

def test_direct_collection_cannot_enter_busy_root(tmp_path):
    with production_lock(tmp_path):
        with pytest.raises(BlockingIOError):
            collection_admin.run("test", tmp_path)

def test_inherited_lock_stays_held(tmp_path):
    with (tmp_path/"production.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with production_lock(tmp_path, lock.fileno()):
            with pytest.raises(BlockingIOError):
                with production_lock(tmp_path):
                    pass

def test_wrong_inherited_file_rejected(tmp_path):
    with (tmp_path/"other").open("a") as lock:
        with pytest.raises(ValueError):
            with production_lock(tmp_path, lock.fileno()):
                pass

def test_other_process_cannot_acquire(tmp_path):
    code = "from nail_media.common.production_lock import production_lock; import sys;\ntry:\n with production_lock(sys.argv[1]): pass\nexcept BlockingIOError: sys.exit(7)"
    with production_lock(tmp_path):
        assert subprocess.run([sys.executable,"-c",code,str(tmp_path)],timeout=10).returncode == 7
    assert subprocess.run([sys.executable,"-c",code,str(tmp_path)],timeout=10).returncode == 0
