"""One queue on which all window logic runs, one piece at a time.

The window toolkit calls Python on a new thread for every click, and workers
finish whenever they like. Both only ever post here, so the state needs no locks.
"""

from __future__ import annotations

import heapq
import itertools
import logging
import threading
import time
from collections.abc import Callable

log = logging.getLogger("rb.ui")
Task = Callable[[], object]


class Timer:
    """A task that waits; cancel() is safe at any moment on the loop."""

    __slots__ = ("cancelled",)

    def __init__(self) -> None:
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True


class Loop:
    """Runs tasks in the order they were posted. *idle* runs when none is due."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        on_error: Callable[[BaseException], None] | None = None,
    ) -> None:
        self.idle: Task = lambda: None
        self._clock = clock
        self._on_error = on_error
        self._ready = threading.Condition()
        self._heap: list[tuple[float, int, Timer, Task]] = []
        self._order = itertools.count()
        self._stopped = False
        self._owner: int | None = None

    def post(self, task: Task) -> None:
        """Run *task* on the loop soon. Callable from any thread."""
        self._add(0.0, task)

    def later(self, seconds: float, task: Task) -> Timer:
        return self._add(self._clock() + seconds, task)

    def _add(self, due: float, task: Task) -> Timer:
        timer = Timer()
        with self._ready:
            heapq.heappush(self._heap, (due, next(self._order), timer, task))
            self._ready.notify()
        return timer

    def on_loop(self) -> bool:
        return self._owner in (None, threading.get_ident())

    def _take(self) -> Task | None:
        with self._ready:
            while self._heap and self._heap[0][0] <= self._clock():
                _due, _n, timer, task = heapq.heappop(self._heap)
                if not timer.cancelled:
                    return task
        return None

    def has_pending(self) -> bool:
        with self._ready:
            now = self._clock()
            return any(due <= now and not t.cancelled for due, _n, t, _task in self._heap)

    def run_pending(self) -> bool:
        """Run everything that is due, then *idle*. False when nothing was."""
        ran = False
        while (task := self._take()) is not None:
            ran = True
            self._guard(task)
        self._guard(self.idle)
        return ran

    def _guard(self, task: Task) -> None:
        try:
            task()
        except Exception as exc:  # one broken action must not end the app
            if self._on_error is None:
                raise
            log.exception("a window action failed")
            self._on_error(exc)

    def run(self) -> None:
        """Run until stop(). Call on the thread that is to own the state."""
        self._owner = threading.get_ident()
        while not self._stopped:
            self.run_pending()
            with self._ready:
                if self._stopped:
                    return
                wait = self._heap[0][0] - self._clock() if self._heap else None
                if wait is None or wait > 0:
                    self._ready.wait(wait)

    def stop(self) -> None:
        with self._ready:
            self._stopped = True
            self._ready.notify()
