"""Shared local production lock, optionally inherited from the job launcher."""
import fcntl
import os
from contextlib import contextmanager
from pathlib import Path

@contextmanager
def production_lock(root, inherited_fd=None):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    path = root / "production.lock"
    if inherited_fd is not None:
        with path.open("a") as check:
            if not os.path.samestat(os.fstat(inherited_fd), os.fstat(check.fileno())):
                raise ValueError("Inherited lock does not match production root")
            fcntl.flock(inherited_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    else:
        with path.open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
