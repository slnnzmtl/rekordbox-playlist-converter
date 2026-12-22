"""A converted library on disk, and an App that manages it."""

from __future__ import annotations

from ui_app import App  # first: temporary home folder

import functools
import json
import shutil
import tempfile
import threading
import unittest
import unittest.mock
from collections.abc import Callable
from pathlib import Path
from typing import Any

import converter_manifest as cm
import ui.manage
from gui_prefs import default_config_path, import_xml_path
from import_edit import save_import_edit_draft
from library_lock import LOCK_NAME
from rekordbox_xml import iter_playlists, load_dj_playlists
from ui_lists import MARKS, Lists, library_xml, track

NAMES = {1: "Ember", 2: "Drift", 3: "Cinder", 4: "Amber", 5: "Loose"}
# Ember is twice in Warm up and once in Peak. Loose is in no playlist.
TREE = [
    ("Tour/", [("Warm up", [1, 2, 1]), ("Peak", [1, 3])]),
    ("Radio", [3, 4]),
    ("Empty", []),
]


def converted_library(folder: Path, names: dict[int, str] = NAMES, tree: list = TREE) -> Path:
    """The output folder after a conversion: WAV files, import XML, manifest."""
    (folder / "WAV").mkdir(parents=True)
    tracks, sources = [], {}
    for number, name in names.items():
        path = folder / "WAV" / f"{name}.wav"
        path.write_bytes(b"RIFF" + name.encode())
        tracks.append(track(number, name, Artist="Ada", Kind="WAV File", path=path))
        sources[f"/music/{name}.flac"] = {"wav": {"dest": f"WAV/{name}.wav"}}
    xml = library_xml(tracks, tree).replace("<COLLECTION>", '<PRODUCT Name="rekordbox"/><COLLECTION>')
    import_xml_path(folder).write_text(xml, encoding="utf-8")
    cm.manifest_path(folder).write_text(
        json.dumps({"version": 2, "layout": "format-flat", "tracks": sources}), encoding="utf-8"
    )
    return folder


class Disk:
    """What is in the output folder now."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def files(self) -> list[str]:
        return sorted(p.stem for p in (self.folder / "WAV").iterdir())

    def playlists(self) -> dict[str, list[str]]:
        root = load_dj_playlists(import_xml_path(self.folder))
        return {
            name: [entry.get("Key", "") for entry in node.findall("TRACK")]
            for _folder, name, node in iter_playlists(root)
        }

    def owned(self) -> list[str]:
        """Names of the tracks in the manifest."""
        return sorted(Path(source).stem for source in cm.load_manifest(self.folder).tracks)

    def everything(self) -> dict[str, bytes]:
        return {
            str(p.relative_to(self.folder)): p.read_bytes()
            for p in self.folder.rglob("*") if p.is_file() and p.name != LOCK_NAME
        }


class Managed(Lists):
    """The lists as text, with what waits for Save behind a row."""

    def __init__(self, app: App, folder: Path) -> None:
        super().__init__(app, folder / "unused.xml")
        self.disk = Disk(folder)

    @property
    def bar(self) -> dict[str, Any]:
        return self.state["manage"]

    def _said(self, id: str) -> str:
        mark = self.state["marks"].get(id)
        return "" if mark is None else f" [{mark['text']}{'' if mark['undo'] else ', no Undo'}]"

    def playlists(self) -> list[str]:
        rows = zip(super().playlists(), self.state["playlists"]["rows"], strict=True)
        return [text + self._said(row["id"]) for text, row in rows]

    def tracks(self) -> list[str]:
        lines = []
        for key in self.state["tracks"]["order"]:
            lines.append(self.state["groups"][key]["name"] + self._said(key))
            lines += [
                f"  {MARKS[self.state['trackTicks'].get(id)]} "
                f"{self.state['trackRows'][id]['title'].removeprefix('Ada - ')}{self._said(id)}"
                for id in self.state["groups"][key]["rows"]
            ]
        return lines

    def open(self, *names: str) -> None:
        """Show exactly these playlists."""
        self.app.do("tickOnly", id=self.playlist(names[0]))
        for name in names[1:]:
            self.app.do("tickPlaylist", id=self.playlist(name))

    def row(self, group: str, place: int) -> str:
        """Id of a row by its place in the playlist, from 1."""
        return self.state["groups"][self.group(group)]["rows"][place - 1]

    def pick(self, group: str, *places: int) -> None:
        for place in places:
            self.app.do("tickTrack", id=self.row(group, place))

    def undo(self, id: str) -> None:
        self.app.do("undoChange", id=self.state["marks"][id]["undo"])

    def save(self) -> None:
        self.app.do("saveManage")
        self.app.answer("save")


def to_trash(folder: Path) -> None:
    """Moves nothing anywhere: the test's files are simply gone."""
    shutil.rmtree(folder)


class ManageCase(unittest.TestCase):
    def setUp(self) -> None:
        default_config_path().unlink(missing_ok=True)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.library = self.folder / "converted"

    def trash_with(self, move: Callable[[Path], object]) -> None:
        """Let Save use this instead of the Trash of a Mac."""
        patch = unittest.mock.patch.object(
            ui.manage, "save_import_edit_draft",
            functools.partial(save_import_edit_draft, move_to_trash=move),
        )
        patch.start()
        self.addCleanup(patch.stop)

    def hold(self, name: str) -> threading.Event:
        """Let the function of this name in ui.manage wait for the event."""
        go, function = threading.Event(), getattr(ui.manage, name)
        patch = unittest.mock.patch.object(
            ui.manage, name, lambda *args: go.wait(20) and function(*args)
        )
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(go.set)
        return go

    def closed(self, app: App | None = None, **library: Any) -> Managed:
        """The app beside a converted library, not managing it yet."""
        converted_library(self.library, **library)
        self.trash_with(to_trash)
        app = app or App().start()
        app.app.settings.set_output_dir(self.library)
        app.settle()
        return Managed(app, self.library)

    def managed(self, app: App | None = None, **library: Any) -> Managed:
        managed = self.closed(app, **library)
        managed.app.do("openManage")
        return managed
