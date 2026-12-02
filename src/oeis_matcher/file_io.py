"""Staging and locking for local artifact publication."""

import os
import tempfile
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def staged_path(dest: Path):
    fd, name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".tmp", dir=dest.parent)
    os.close(fd)
    temporary = Path(name)
    try:
        yield temporary
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def publication_lock(dest: Path):
    from fcntl import LOCK_EX, flock

    # Never unlink the lock: concurrent callers may already have it open.
    with dest.with_name(f".{dest.name}.lock").open("a") as lock:
        flock(lock, LOCK_EX)
        yield
