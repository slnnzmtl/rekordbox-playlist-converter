"""Helpers for the tests of Convert: a library that is open and ticked."""

from __future__ import annotations

from ui_app import SETTLE_S, App, FakeHost  # first: temporary home folder

import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from collections.abc import Callable, Mapping
from pathlib import Path
from unittest.mock import patch

import convert.write
from convert.models import ItemResult
from gui_prefs import default_config_path
from rekordbox_xml import load_dj_playlists
from ui.library import Pair, Selection
from ui_demo import demo_library

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
NOTHING_TICKED = "Tick at least one playlist."


def demo_selection(xml: Path) -> dict[Pair, tuple[str, ...]]:
    """Every playlist of the demo library with all its tracks."""
    found: dict[Pair, tuple[str, ...]] = {}

    def walk(node, folder: str) -> None:
        for child in node.findall("NODE"):
            name = child.get("Name", "")
            if child.get("Type") == "0":
                walk(child, f"{folder} / {name}" if folder else name)
            else:
                found[(folder, name)] = tuple(t.get("Key", "") for t in child.findall("TRACK"))

    walk(load_dj_playlists(xml).find("PLAYLISTS/NODE"), "")
    return found


def open_library(app: App, xml: Path, ticked: Mapping[Pair, tuple[str, ...]] | str) -> None:
    """Show *xml* with these tracks ticked, or with this reason why none is."""
    library = app.app.library
    library.load(xml)
    app.settle()
    if library.root is None:  # library.py cannot load yet
        library.path, library.root = xml, load_dj_playlists(xml)
    tick(app, ticked)


def tick(app: App, ticked: Mapping[Pair, tuple[str, ...]] | str) -> None:
    chosen = ticked if isinstance(ticked, str) else Selection(tuple(ticked), dict(ticked))
    app.app.library.selection = lambda: chosen  # type: ignore[method-assign]
    app.app.touch("app", "library", "convert")
    app.settle()


def until(app: App, met: Callable[[], bool]) -> None:
    """Let the app go on, slow jobs included, until *met*."""
    end = time.monotonic() + SETTLE_S
    while not met():
        assert time.monotonic() < end, "it never happened"
        app.now += 0.1
        app.step()
        time.sleep(0.002)


class Gate:
    """Stops the conversion before the file number *after* (from 0).

    ``errors`` makes files fail: source file name -> message.
    """

    def __init__(self, after: int = 0, errors: Mapping[str, str] | None = None) -> None:
        self._after = after
        self._errors = errors or {}
        self._lock = threading.Lock()
        self._seen = 0
        self._open = threading.Event()

    def open(self) -> None:
        self._open.set()

    def __enter__(self) -> Gate:
        really = convert.write.execute_item

        def execute_item(item, decision, ctx):
            with self._lock:
                number, self._seen = self._seen, self._seen + 1
            if number >= self._after:
                assert self._open.wait(SETTLE_S), "nobody opened the gate"
            if message := self._errors.get(item.source_path.name):
                return ItemResult(item.source_path, item.dest_path, "transcode", "failed", error=message)
            return really(item, decision, ctx)

        self._patch = patch.object(convert.write, "execute_item", execute_item)
        self._patch.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.open()
        self._patch.stop()


def make_tone(path: Path, *, codec: str = "", rate: int = 44100, freq: int = 440) -> None:
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
         f"sine=f={freq}:d=0.3:r={rate}", "-ac", "2",
         *(["-c:a", codec] if codec else []), str(path)],
        check=True,
    )


class ConvertCase(unittest.TestCase):
    """A fresh folder and preferences for each test; ``self.app`` is not started."""

    def setUp(self) -> None:
        config = default_config_path()
        config.unlink(missing_ok=True)
        self.addCleanup(config.unlink, missing_ok=True)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.output = self.folder / "converted"
        self.app = self.new_app()

    def new_app(self) -> App:
        return App()

    @property
    def host(self) -> FakeHost:
        return self.app.host


@unittest.skipUnless(HAS_FFMPEG, "needs ffmpeg")
class DemoCase(ConvertCase):
    """The demo library is open, everything is ticked, the output folder is new."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls._demo = Path(folder.name).resolve() / "music"
        demo_library(cls._demo)

    def setUp(self) -> None:
        super().setUp()
        self.music = self.folder / "music"
        shutil.copytree(self._demo, self.music)
        self.xml = self.music / "rekordbox.xml"
        text = self.xml.read_text(encoding="utf-8")
        self.xml.write_text(
            text.replace(str(self._demo), str(self.music)), encoding="utf-8"
        )
        self.app.start()
        self.app.app.settings.set_output_dir(self.output)
        self.everything = demo_selection(self.xml)
        open_library(self.app, self.xml, self.everything)

    def convert(self) -> None:
        """Click Convert, agree to the preview, wait for the report."""
        self.app.do("startConvert")
        self.app.answer("convert")

    def source(self, number: int) -> Path:
        """The file of the demo track with this TrackID."""
        (path,) = self.music.glob(f"track {number}.*")
        return path

    def results(self, format: str = "WAV") -> list[Path]:
        """The converted files."""
        return sorted(p for p in (self.output / format).glob("*") if not p.name.startswith("."))

    def statuses(self, pair: Pair) -> list[str | None]:
        """Of the tracks of a playlist, in order."""
        library, shown = self.app.app.library, self.app.state["statuses"]
        return [shown.get(library.row_id(pair, key)) for key in self.everything[pair]]
