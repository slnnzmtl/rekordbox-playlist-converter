"""Where the window opens. Positions count from the top left of the main screen."""

from __future__ import annotations

Frame = tuple[int, int, int, int]  # width, height, x, y; as stored since Tk
Bounds = tuple[int, int, int, int]  # left, top, right, bottom

DEFAULT_SIZE = (1120, 760)
MIN_SIZE = (720, 560)


def centered(width: int, height: int, bounds: Bounds) -> Frame:
    left, top, right, bottom = bounds
    width, height = min(width, right - left), min(height, bottom - top)
    return width, height, left + (right - left - width) // 2, top + (bottom - top - height) // 2


def restored(saved: Frame | None, screens: list[Bounds]) -> Frame:
    """The saved frame made to fit the screen its middle is on.

    Without one, or when that screen is gone: centred on the first screen.
    """
    if saved is None:
        return centered(*DEFAULT_SIZE, screens[0])
    width, height = max(saved[0], MIN_SIZE[0]), max(saved[1], MIN_SIZE[1])
    x, y = saved[2], saved[3]
    for left, top, right, bottom in screens:
        if left <= x + width // 2 < right and top <= y + height // 2 < bottom:
            width, height = min(width, right - left), min(height, bottom - top)
            return (
                width, height,
                max(left, min(x, right - width)), max(top, min(y, bottom - height)),
            )
    return centered(width, height, screens[0])
