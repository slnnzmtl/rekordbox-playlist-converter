#!/usr/bin/env python3
"""Take screenshots of the app's page on demo data, in dark and in light.

  shots.py OUT_DIR DRIVER.py    runs DRIVER's  run(app, shot, home)  twice

``app`` is a PageApp (src/tests/ui_app.py), started, with the demo library's file
as ``app.demo`` but not opened. ``shot("name")`` saves OUT_DIR/name-dark.png and,
in the second run, name-light.png. Set the size with app.page.set_viewport_size.
RB_BROWSER=webkit draws with the engine that macOS uses.
Home folder and preferences are temporary, and nothing reaches the network.
Use the checkout's .venv/bin/python.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src" / "tests"), str(ROOT / "src")]


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    out, driver = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    spec = importlib.util.spec_from_file_location("driver", driver)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    if pid := os.fork():  # the second look needs a home folder of its own
        failed = os.waitpid(pid, 0)[1] != 0
        return draw(module, out, "light") or int(failed)
    os._exit(draw(module, out, "dark"))


def draw(module, out: Path, scheme: str) -> int:
    from isolated_home import HOME
    from playwright.sync_api import sync_playwright
    from ui_app import BROWSER, PageApp
    from ui_demo import demo_library

    with sync_playwright() as browsers:
        browser = getattr(browsers, BROWSER).launch()
        page = browser.new_page(
            viewport={"width": 1280, "height": 860}, color_scheme=scheme, device_scale_factor=2
        )
        app = PageApp(page)
        app.demo = demo_library(HOME / "Documents" / "rekordbox")
        app.start()

        def shot(name: str) -> None:
            page.screenshot(path=str(out / f"{name}-{scheme}.png"))
            print(out / f"{name}-{scheme}.png")

        module.run(app, shot, HOME)
        if app.errors:
            print("The page logged errors:", *app.errors, sep="\n  ")
        return int(bool(app.errors))


if __name__ == "__main__":
    raise SystemExit(main())
