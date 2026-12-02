"""Operating-system file locks: one for the life of the runner (single instance per terminal) and a short one around a critical section.
POSIX uses ``fcntl.flock``; Windows uses ``msvcrt.locking``. A lock dies with its process, so a crash never leaves the runner locked out (the pid written
into the file is only a hint for the human and the lock NEVER depends on it).

Copied from agent_explore/deploy/explore_vm/locks.py (its own copy by design, 03 section 4). Windows detail kept from that package's
revision 11: the lock byte is at a fixed offset far beyond any data (``LOCK_OFFSET``), so the lock and the pid note never overlap and
the note's truncate and write never touch a locked byte range; the note is best-effort."""
from __future__ import annotations

import os
import time
from pathlib import Path

try:
    import fcntl
except ImportError:                                    # Windows
    fcntl = None
try:
    import msvcrt
except ImportError:                                    # POSIX
    msvcrt = None


class LockBusy(RuntimeError):
    pass


_open = open                                           # the one name tests replace to make ``open`` fail; production never does
RETRY_ERRNO = (13, 16)                                 # EACCES, EBUSY
RETRY_WINERROR = (32, 33)                              # ERROR_SHARING_VIOLATION, ERROR_LOCK_VIOLATION
RETRY_DELAYS = (0.05, 0.1, 0.2, 0.4, 0.8)              # bounded: about 1.5 s in all, then the error is raised
LOCK_OFFSET = 1 << 30                                  # the byte that is locked on Windows: 1 GiB in, far beyond the few bytes of pid note (fcntl.flock has no offset)


def transient(exc: OSError) -> bool:
    """A failure to OPEN that a moment may cure on Windows (an anti-virus or indexer holding a freshly written file, another process mid-open)."""
    return getattr(exc, "errno", None) in RETRY_ERRNO or getattr(exc, "winerror", None) in RETRY_WINERROR


def open_retry(path, mode: str, sleep=time.sleep):
    """``open(path, mode)`` with a bounded retry of the ``open`` call ONLY, and only for a transient error (``transient``). A write, a flush or an fsync is never retried
    here (a retried write could duplicate or tear a line); every other error, and the last transient one, is raised at once."""
    for delay in RETRY_DELAYS:
        try:
            return _open(path, mode)
        except OSError as exc:
            if not transient(exc):
                raise
            sleep(delay)
    return _open(path, mode)


def _try_lock(fh) -> None:
    if fcntl is not None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    else:
        fh.seek(LOCK_OFFSET)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)


def _unlock(fh) -> None:
    try:
        if fcntl is not None:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        else:
            fh.seek(LOCK_OFFSET)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass


class FileLock:
    """Exclusive lock on ``path``. ``acquire(timeout)`` raises ``LockBusy`` if it cannot be taken in time. Usable as a context manager."""

    def __init__(self, path: str | Path, timeout: float = 10.0):
        self.path, self.timeout, self._fh = Path(path), timeout, None
        self.note_error: str | None = None             # why the pid note could not be written, if it could not (informational)

    def acquire(self, timeout: float | None = None) -> "FileLock":
        if self._fh is not None:
            return self
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fh = open_retry(self.path, "a+")
        except OSError as exc:                         # a lock file that cannot be opened is a lock that cannot be taken: the caller's clean 'busy' path, never a raw OSError
            raise LockBusy(f"{self.path.name} could not be opened ({exc.__class__.__name__}: {exc.errno})") from exc
        end = time.monotonic() + (self.timeout if timeout is None else timeout)
        while True:
            try:
                _try_lock(fh)
                break
            except OSError:
                if time.monotonic() >= end:
                    fh.close()
                    raise LockBusy(f"{self.path.name} is held by another process")
                time.sleep(0.05)
        self._fh = fh                                  # the lock is held: from here on the handle is OURS to release, whatever happens to the note below
        self.note_error = None
        try:
            fh.seek(0)
            fh.truncate()
            fh.write(f"pid {os.getpid()}\n")
            fh.flush()
        except OSError as exc:                         # the pid note is a courtesy to a human: its failure must never cost the lock
            self.note_error = f"{exc.__class__.__name__}: errno {getattr(exc, 'errno', None)}, winerror {getattr(exc, 'winerror', None)}"
        except BaseException:                          # anything stranger: do not leave the lock held by a caller that never got the object back
            self.release()
            raise
        return self

    def release(self) -> None:
        if self._fh is not None:
            _unlock(self._fh)
            self._fh.close()
            self._fh = None

    @property
    def held(self) -> bool:
        return self._fh is not None

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *a):
        self.release()


class InstanceLock(FileLock):
    """Single instance: acquiring does not wait."""

    def acquire(self, timeout: float | None = None) -> "InstanceLock":
        return super().acquire(0.0)
