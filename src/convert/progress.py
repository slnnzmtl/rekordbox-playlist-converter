"""Single-line stderr progress bar for convert/preview hosts."""

from __future__ import annotations

import shutil
import sys
import threading
import time
from typing import Callable


class Progress:
    """Single-line stderr bar. Callback always fires; stderr only when enabled."""

    def __init__(
        self,
        total: int,
        enabled: bool,
        on_progress: Callable[[int, int, str, str], None] | None = None,
    ) -> None:
        self.total = max(total, 0)
        self.enabled = enabled
        self.on_progress = on_progress
        self._width = 0
        self._lock = threading.Lock()

    def update(self, current: int, action: str, name: str) -> None:
        with self._lock:
            if self.on_progress is not None:
                self.on_progress(current, self.total, action, name)
            if not self.enabled:
                return
            total = self.total
            frac = 1.0 if total == 0 else min(current / total, 1.0)
            bar_w = 24
            filled = int(bar_w * frac) if total else bar_w
            bar = "#" * filled + "-" * (bar_w - filled)
            denom = total if total else current
            label = f"[{bar}] {current}/{denom}  {action}  {name}"
            cols = shutil.get_terminal_size((80, 24)).columns
            if cols > 8 and len(label) > cols - 1:
                label = label[: cols - 2] + "…"
            pad = max(self._width - len(label), 0)
            sys.stderr.write("\r" + label + (" " * pad))
            sys.stderr.flush()
            self._width = len(label)

    def close(self) -> None:
        with self._lock:
            if not self.enabled:
                return
            sys.stderr.write("\n")
            sys.stderr.flush()
            self.enabled = False


# Shares of the one GUI bar: preparing each playlist, checking the outputs
# (the preview), then writing, which is most of the time.
PREPARE_SHARE = 6.0
PREVIEW_SHARE = 4.0
# Time left is a guess until a few files are done and some time has passed.
TIME_LEFT_MIN_FILES = 3
TIME_LEFT_MIN_SECONDS = 5.0
# Outputs that finish at once because nothing is written for them.
INSTANT_ACTIONS = frozenset({"skip", "conflict"})


def format_time_left(seconds: float) -> str:
    """"about 3 min left", rounded to whole minutes."""
    if seconds < 60:
        return "less than a minute left"
    minutes = max(1, round(seconds / 60))
    if minutes < 60:
        return f"about {minutes} min left"
    hours, minutes = divmod(minutes, 60)
    return f"about {hours} h {minutes} min left" if minutes else f"about {hours} h left"


class ProgressReading:
    """What the bar and the status line show after one update."""

    __slots__ = ("percent", "status")

    def __init__(self, percent: float, status: str) -> None:
        self.percent = percent
        self.status = status


class OverallProgress:
    """One 0–100 figure across a whole GUI conversion that never goes back.

    The prepare pass reports per playlist and the preview and write passes
    each count from zero again; each pass gets a fixed share of the bar.
    """

    def __init__(
        self, playlists: int, *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._playlists = max(playlists, 1)
        self._playlist_index = 0
        self._playlist_name = ""
        self._clock = clock
        self._write_started: float | None = None
        self._files_to_write = 0
        self._files_written = 0
        self.percent = 0.0

    def start_playlist(self, index: int, name: str) -> None:
        self._playlist_index = max(0, min(index, self._playlists - 1))
        self._playlist_name = name

    def start_write(self, files: int) -> None:
        """Writing *files* files starts now; time left is measured from here."""
        self._write_started = self._clock()
        self._files_to_write = files
        self._files_written = 0
        self.percent = max(self.percent, PREPARE_SHARE + PREVIEW_SHARE)

    def update(
        self, action: str, current: int, total: int, name: str
    ) -> ProgressReading:
        fraction = 1.0 if total <= 0 else min(max(current / total, 0.0), 1.0)
        if action == "prepare":
            done = (self._playlist_index + fraction) / self._playlists
            percent = PREPARE_SHARE * done
            label = self._playlist_name
            where = f"Preparing {label}: " if label else "Preparing "
            status = f"{where}{current} of {total} — {name}"
        elif action == "preview":
            percent = PREPARE_SHARE + PREVIEW_SHARE * fraction
            status = f"Checking {current} of {total} — {name}"
        else:
            start = PREPARE_SHARE + PREVIEW_SHARE
            percent = start + (100.0 - start) * fraction
            if action == "import_xml":
                status = "Updating import XML…"
            else:
                status = f"Converting {current} of {total} — {name}"
                if action not in INSTANT_ACTIONS:
                    self._files_written += 1
                left = self._time_left()
                if left is not None:
                    status += f" — {format_time_left(left)}"
        self.percent = max(self.percent, min(percent, 100.0))
        return ProgressReading(self.percent, status)

    def _time_left(self) -> float | None:
        done = self._files_written
        if self._write_started is None or done < TIME_LEFT_MIN_FILES:
            return None
        elapsed = self._clock() - self._write_started
        if elapsed < TIME_LEFT_MIN_SECONDS:
            return None
        return elapsed / done * max(self._files_to_write - done, 0)
