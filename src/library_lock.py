"""One writer per output library, and cleanup of files a crash left behind."""

from __future__ import annotations

import errno
import os
import re
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from cli_error import CliError

LOCK_NAME = ".rekordbox-converter.lock"
BUSY_MESSAGE = (
    "Another conversion or edit is writing to this output folder. "
    "Wait for it to finish, then try again."
)

# Versions before 2.1 take no lock, so leave anything they may still be writing.
STALE_AFTER_S = 3600.0
_RANDOM = r"[a-z0-9_]{8}"  # tempfile's random part
_STALE_IN_ROOT = re.compile(
    rf"\.manifest-{_RANDOM}\.tmp\.json"
    rf"|\.rb_wav_{_RANDOM}\.xml"
    rf"|\.import-edit-restore-{_RANDOM}\.tmp"
    rf"|\.rb-write-probe-{_RANDOM}"
)
_STALE_AUDIO = re.compile(rf"\.(wav|aiff)-{_RANDOM}\.tmp\.(wav|aiff)~?")


def _try_lock(fd: int) -> bool:
    """Take an exclusive lock the OS drops when this process ends."""
    if sys.platform == "win32":
        import msvcrt

        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        # Some network shares have no locks; converting there must still work.
        return exc.errno not in (errno.EWOULDBLOCK, errno.EACCES)
    return True


def _open_lock(path: Path) -> int:
    try:
        return os.open(path, os.O_RDWR | os.O_CREAT, 0o666)
    except PermissionError:
        # In a shared folder the file can belong to someone else. Reading it is
        # enough to lock it.
        return os.open(path, os.O_RDONLY)


@contextmanager
def library_lock(library_dir: Path) -> Iterator[None]:
    """Hold *library_dir* for writing; raise CliError when it is in use.

    The lock file stays: deleting it could let two processes lock two files.
    """
    try:
        library_dir.mkdir(parents=True, exist_ok=True)
        fd = _open_lock(library_dir / LOCK_NAME)
    except OSError as exc:
        raise CliError(
            f"cannot write to the output folder {library_dir}: "
            f"{exc.strerror or exc}"
        ) from exc
    try:
        if not _try_lock(fd):
            raise CliError(BUSY_MESSAGE)
        remove_stale_temp_files(library_dir)
        yield
    finally:
        os.close(fd)


def remove_stale_temp_files(library_dir: Path, *, now: float | None = None) -> None:
    """Delete this app's abandoned temp files; call while holding the lock.

    import-edit-trash-* folders are left alone: they can hold the only copy of
    a user's audio.
    """
    cutoff = (time.time() if now is None else now) - STALE_AFTER_S
    for folder, pattern in (
        (library_dir, _STALE_IN_ROOT),
        (library_dir / "WAV", _STALE_AUDIO),
        (library_dir / "AIFF", _STALE_AUDIO),
    ):
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in entries:
            if pattern.fullmatch(entry.name) is None:
                continue
            try:
                if (
                    entry.is_file(follow_symlinks=False)
                    and entry.stat(follow_symlinks=False).st_mtime < cutoff
                ):
                    os.unlink(entry.path)
            except OSError:
                continue
