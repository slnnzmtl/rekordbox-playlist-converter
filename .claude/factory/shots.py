#!/usr/bin/env python3
"""Run the real window on demo data and take screenshots of it.

  shots.py OUT_DIR              the window after loading, and with a playlist selected
  shots.py OUT_DIR DRIVER.py    then DRIVER's  run(app, shot, pump)  for anything else

``app`` is the live ConverterApp, ``shot("name")`` saves OUT_DIR/name.png, and
``pump(seconds)`` keeps the window working meanwhile. The demo library has two
readable tracks and one missing one. Home folder, preferences and output are
temporary, analytics is off, and there is no network.
Use the checkout's .venv/bin/python. On a Mac the terminal needs the Screen
Recording permission.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent)]
from check import ROOT, display

XML = """<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS Version="1.0.0">
  <PRODUCT Name="rekordbox" Version="6.8.5" Company="AlphaTheta"/>
  <COLLECTION Entries="3">
    <TRACK TrackID="1" Name="First Light" Artist="Demo" Location="file://localhost{home}/one.flac"
           Kind="FLAC File" SampleRate="44100" TotalTime="2" Rating="255"/>
    <TRACK TrackID="2" Name="Second Wind" Artist="Demo" Location="file://localhost{home}/two.flac"
           Kind="FLAC File" SampleRate="96000" TotalTime="2" Rating="102"/>
    <TRACK TrackID="3" Name="Gone Missing" Artist="Demo" Location="file://localhost{home}/gone.flac"
           Kind="FLAC File" SampleRate="44100" TotalTime="2" Rating="0"/>
  </COLLECTION>
  <PLAYLISTS><NODE Type="0" Name="ROOT" Count="2">
    <NODE Name="Warm up" Type="1" KeyType="0" Entries="3">
      <TRACK Key="1"/><TRACK Key="2"/><TRACK Key="3"/></NODE>
    <NODE Name="Clubs" Type="0" Count="1">
      <NODE Name="Late set" Type="1" KeyType="0" Entries="1"><TRACK Key="2"/></NODE></NODE>
  </NODE></PLAYLISTS>
</DJ_PLAYLISTS>
"""


def drive(out: Path, driver: str | None) -> None:
    """Runs in a process whose HOME is the demo home."""
    sys.path[:0] = [str(ROOT / "src")]
    home = Path.home()
    for name, rate in (("one", 44100), ("two", 96000)):
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=duration=2:sample_rate={rate}",
             "-ac", "2", str(home / f"{name}.flac")],
            check=True,
        )
    xml = home / "Documents" / "rekordbox.xml"
    xml.parent.mkdir()
    xml.write_text(XML.format(home=home), encoding="utf-8")
    from gui_prefs import default_config_path

    prefs = default_config_path()
    prefs.parent.mkdir(parents=True)
    prefs.write_text(json.dumps({"version": 1, "analytics": "off", "source_xml": str(xml)}))

    import tkinter as tk

    from rb_converter_gui import ConverterApp

    root = tk.Tk()
    root.report_callback_exception = lambda *exc: errors.append(exc[1])
    errors: list[BaseException] = []
    app = ConverterApp(root)

    def pump(seconds: float = 0.5) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            root.update()
            time.sleep(0.01)

    def shot(name: str) -> None:
        pump(0.6)
        path = out / f"{name}.png"
        if sys.platform == "darwin":
            x, y, w, h = root.winfo_rootx(), root.winfo_rooty(), root.winfo_width(), root.winfo_height()
            cmd = ["screencapture", "-x", "-R", f"{x},{y - 28},{w},{h + 28}", str(path)]
        else:
            cmd = ["import", "-window", "root", str(path)]
        subprocess.run(cmd, check=True)
        print(path)

    end = time.monotonic() + 15
    while not app._playlist_entries and time.monotonic() < end:
        pump(0.1)
    if not app._playlist_entries:
        raise SystemExit("the demo XML did not load")
    shot("1-loaded")
    app._select_all_playlists()
    pump(1)
    shot("2-selected")
    if driver:
        spec = importlib.util.spec_from_file_location("driver", driver)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.run(app, shot, pump)
    root.destroy()
    if errors:
        raise SystemExit(f"the app raised while running: {errors!r}")


def main() -> int:
    if sys.argv[1:2] == ["--drive"]:
        drive(Path(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else None)
        return 0
    if len(sys.argv) not in (2, 3) or sys.argv[1].startswith("-"):
        print(__doc__)
        return 2
    out = Path(sys.argv[1]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    extra = [str(Path(p).resolve()) for p in sys.argv[2:]]
    with display() as env, tempfile.TemporaryDirectory(prefix="rb-shots-") as home:
        dead = "http://127.0.0.1:9"
        env = {**env, "HOME": str(Path(home).resolve()), "https_proxy": dead, "http_proxy": dead,
               "HTTPS_PROXY": dead, "HTTP_PROXY": dead}
        return subprocess.run(
            [sys.executable, os.path.abspath(__file__), "--drive", str(out), *extra], env=env, timeout=180
        ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
