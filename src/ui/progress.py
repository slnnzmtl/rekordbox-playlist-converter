"""The bar under the lists: how far a conversion is, and how long it still takes."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Sequence

from convert.progress import (
    PREPARE_SHARE,
    PREVIEW_SHARE,
    TIME_LEFT_MIN_FILES,
    TIME_LEFT_MIN_SECONDS,
    format_time_left,
)
from ui.loop import Loop

WRITE_START = PREPARE_SHARE + PREVIEW_SHARE
WRITE_END = 98.0  # the rest is the import file
# Opening and closing a file costs about as much as converting this many bytes.
FILE_COST = 2_000_000
# How far one more finished file moves the time left.
SMOOTHING = 0.25


class TimeLeft:
    """Guesses the time left from the bytes written so far.

    Every file nudges the guess, and the words change only when the guess has
    clearly moved, so that they do not flicker between two minutes.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._started = self._last = clock()
        self._files = 0
        self._seconds: float | None = None
        self._shown: float | None = None  # what the words stand for

    def finished(self, share: float) -> None:
        """One more file is written; *share* (0-1) of the work is done now."""
        self._files += 1
        now = self._clock()
        elapsed = now - self._started
        if (
            self._files < TIME_LEFT_MIN_FILES
            or elapsed < TIME_LEFT_MIN_SECONDS
            or share <= 0
        ):
            return
        guess = elapsed / share * (1 - share)
        if self._seconds is not None:
            expected = max(self._seconds - (now - self._last), 0.0)
            guess = expected + SMOOTHING * (guess - expected)
        self._seconds, self._last = guess, now
        if (
            self._shown is None
            or abs(guess - self._shown) > 45
            or (guess < 60) != (self._shown < 60)
        ):
            self._shown = guess

    @property
    def text(self) -> str:
        return "" if self._shown is None else format_time_left(self._shown)


class Progress:
    """What the bar says. It never goes back; every method runs on the loop."""

    def __init__(self, playlists: int, clock: Callable[[], float] = time.monotonic) -> None:
        self._playlists = max(playlists, 1)
        self._playlist = 0
        self._clock = clock
        self._names: Sequence[str] = ()
        self._costs: Sequence[float] = ()
        self._running: list[int] = []
        self._to_write = self._written = 0
        self._cost_total = self._cost_done = 0.0
        self._time = TimeLeft(clock)
        self.percent = 0.0
        self.title = "Preparing…"
        self.detail = ""
        self.left = ""

    def _reach(self, percent: float) -> None:
        self.percent = max(self.percent, min(percent, 100.0))

    def start_playlist(self, name: str, index: int, total: int) -> None:
        self._playlist = index
        self.title = f"Preparing “{name}”" + (f" ({index + 1} of {total})" if total > 1 else "")
        self.detail = ""

    def prepared(self, current: int, total: int, name: str) -> None:
        share = current / total if total else 1.0
        self._reach(PREPARE_SHARE * (self._playlist + share) / self._playlists)
        self.detail = name

    def checked(self, current: int, total: int, name: str) -> None:
        self._reach(PREPARE_SHARE + PREVIEW_SHARE * (current / total if total else 1.0))
        self.title = "Checking what is converted already"
        self.detail = name

    def wait_for_answer(self) -> None:
        self._reach(WRITE_START)
        self.title, self.detail = "Ready to convert", ""

    def start_writing(self, names: Sequence[str], sizes: Sequence[int | None]) -> None:
        """*names* and *sizes* of all tracks; a size of None: nothing to write."""
        self._names = names
        self._costs = [0.0 if size is None else float(size + FILE_COST) for size in sizes]
        self._to_write = sum(1 for cost in self._costs if cost)
        self._cost_total = sum(self._costs)
        self._time = TimeLeft(self._clock)
        self._reach(WRITE_START)
        self._tell()

    def _tell(self) -> None:
        if total := self._to_write:
            self.title = f"Converting {min(self._written + 1, total):,} of {total:,}"
        else:
            self.title = "Checking the converted files"
        if self._running:
            self.detail = self._names[self._running[-1]]

    def started(self, index: int) -> bool:
        """False when there is nothing to write for this track."""
        if not self._costs[index]:
            return False
        self._running.append(index)
        self._tell()
        return True

    def finished(self, index: int, *, counts: bool = True) -> None:
        """Not *counts*: it was cancelled, so nothing got done."""
        cost = self._costs[index]
        if index in self._running:
            self._running.remove(index)
        if not cost or not counts:
            return
        self._written += 1
        self._cost_done += cost
        share = min(self._cost_done / self._cost_total, 1.0)
        self._reach(WRITE_START + (WRITE_END - WRITE_START) * share)
        self._time.finished(share)
        self.left = self._time.text
        self._tell()

    def write_import_file(self) -> None:
        self._reach(WRITE_END)
        self.title, self.detail, self.left = "Updating the import file…", "", ""


class Feed:
    """Carries news from worker threads to the loop, at most ten times a second."""

    EVERY_S = 0.1

    def __init__(self, loop: Loop, told: Callable[[], object]) -> None:
        self._loop = loop
        self._told = told  # after each bundle
        self._lock = threading.Lock()
        self._news: list[Callable[[], object]] = []
        self._waiting = False  # a delivery is on its way

    def put(self, news: Callable[[], object]) -> None:
        """Run *news* on the loop soon. Callable from any thread."""
        with self._lock:
            self._news.append(news)
            if self._waiting:
                return
            self._waiting = True
        self._loop.post(self._deliver)

    def drain(self) -> None:
        """Run what has arrived, now. On the loop."""
        with self._lock:
            news, self._news = self._news, []
        for item in news:
            item()
        if news:
            self._told()

    def _deliver(self) -> None:
        self.drain()
        self._loop.later(self.EVERY_S, self._next)

    def _next(self) -> None:
        with self._lock:
            if not self._news:
                self._waiting = False
                return
        self._deliver()
