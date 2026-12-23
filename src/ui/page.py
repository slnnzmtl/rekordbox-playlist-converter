"""Builds the one HTML text that is the whole page.

Everything is inside it, so nothing is loaded from anywhere: no files, no web
server, no network. The policy makes the browser refuse if something tries.
"""

from __future__ import annotations

import secrets
import sys
from pathlib import Path

# In this order: core first, as the others use it.
SCRIPTS = ("core.js", "lists.js", "main.js", "convert.js", "startup.js", "manage.js")
STYLES = ("app.css", "lists.css", "main.css", "convert.css", "startup.css", "manage.css", "older.css")


def web_folder() -> Path:
    bundled = getattr(sys, "_MEIPASS", None)  # inside the packaged app
    return Path(bundled) / "ui" / "web" if bundled else Path(__file__).with_name("web")


def build_page() -> str:
    web = web_folder()
    nonce = secrets.token_urlsafe(16)
    # unsafe-eval: pywebview's bridge builds its functions from text. That text
    # never holds data; ours arrives as JSON.
    policy = (
        "default-src 'none'; img-src data:; style-src 'unsafe-inline'; "
        f"script-src 'nonce-{nonce}' 'unsafe-eval'; "
        "base-uri 'none'; form-action 'none'"
    )
    scripts = "\n".join(
        f'<script nonce="{nonce}">{(web / name).read_text("utf-8")}</script>'
        for name in SCRIPTS
    )
    page = (web / "index.html").read_text("utf-8")
    for mark, text in (
        ("__POLICY__", policy),
        ("__STYLE__", "\n".join((web / name).read_text("utf-8") for name in STYLES)),
        ("__SCRIPTS__", scripts),
    ):
        assert page.count(mark) == 1, mark
        page = page.replace(mark, text)
    return page
