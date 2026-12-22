"""Give the tests their own home folder. Import this before anything else.

Some tests start the real app, which saves its preferences under the home
folder; without this they overwrite the settings of whoever runs them.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from atexit import register
from pathlib import Path

# Playwright keeps its browsers in the real home folder.
_caches = "Library/Caches" if sys.platform == "darwin" else ".cache"
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / _caches / "ms-playwright"))

HOME = Path(tempfile.mkdtemp(prefix="rb-tests-home-")).resolve()
(HOME / "Documents").mkdir()
register(shutil.rmtree, HOME, ignore_errors=True)
for _name in ("HOME", "USERPROFILE"):
    os.environ[_name] = str(HOME)
