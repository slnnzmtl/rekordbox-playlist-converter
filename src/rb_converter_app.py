#!/usr/bin/env python3
"""The app: opens the window of Simple Rekordbox Converter."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from gui_prefs import (
    DOCUMENTS_PROBE_FLAG,
    FIND_REKORDBOX_XML_FLAG,
    run_documents_probe_cli,
    run_find_rekordbox_xml_cli,
)

# The app starts itself again to ask for access to Documents. That child must
# not load the window (slow) or show one.
if DOCUMENTS_PROBE_FLAG in sys.argv:
    raise SystemExit(run_documents_probe_cli(sys.argv[1:]))
if FIND_REKORDBOX_XML_FLAG in sys.argv:
    raise SystemExit(run_find_rekordbox_xml_cli(sys.argv[1:]))

SELF_CHECK_FLAG = "--self-check"


def main() -> int:
    from ui import desktop

    if SELF_CHECK_FLAG in sys.argv:
        from ui.selfcheck import SelfCheck

        report = Path(sys.argv[sys.argv.index(SELF_CHECK_FLAG) + 1])
        desktop.run(SelfCheck(report))
    else:
        desktop.run()
    # The window is gone and nothing is being written: closing waits for that.
    # A normal exit would wait for pywebview's threads too, and the one of the
    # click that closed the window can be waiting for the page forever.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)


if __name__ == "__main__":
    raise SystemExit(main())
