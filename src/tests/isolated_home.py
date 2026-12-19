"""Give the tests their own home folder. Import this before anything else.

Some tests start the real app, which saves its preferences under the home
folder; without this they overwrite the settings of whoever runs them.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from atexit import register
from pathlib import Path

HOME = Path(tempfile.mkdtemp(prefix="rb-tests-home-")).resolve()
(HOME / "Documents").mkdir()
register(shutil.rmtree, HOME, ignore_errors=True)
for _name in ("HOME", "USERPROFILE"):
    os.environ[_name] = str(HOME)
