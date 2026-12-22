"""Libraries for tests of the two lists, and a way to read them at a glance."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from xml.sax.saxutils import quoteattr

from rekordbox_xml import encode_location
from ui_app import App

MUSIC = Path("/nowhere/music")


def track(number: int, name: str, **attributes: Any) -> str:
    """A TRACK of the collection. Its file is MUSIC/name.flac unless told."""
    path = attributes.pop("path", MUSIC / f"{name}.flac")
    values = {"TrackID": number, "Name": name, "Kind": "FLAC File", "SampleRate": 44100, "Rating": 0}
    if path is not None:
        values["Location"] = encode_location(Path(path))
    values.update(attributes)
    return "<TRACK " + " ".join(f"{k}={quoteattr(str(v))}" for k, v in values.items()) + "/>"


def library_xml(tracks: list[str], tree: list) -> str:
    """*tree* has (name, [track ids]) for playlists and (name + "/", tree) for folders."""

    def nodes(entries: list) -> str:
        out = ""
        for name, inside in entries:
            if name.endswith("/"):
                out += f"<NODE Name={quoteattr(name[:-1])} Type=\"0\">{nodes(inside)}</NODE>"
            else:
                keys = "".join(f'<TRACK Key="{key}"/>' for key in inside)
                out += f'<NODE Name={quoteattr(name)} Type="1" KeyType="0">{keys}</NODE>'
        return out

    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<DJ_PLAYLISTS Version="1.0.0">'
        f"<COLLECTION>{''.join(tracks)}</COLLECTION>"
        f'<PLAYLISTS><NODE Type="0" Name="ROOT">{nodes(tree)}</NODE></PLAYLISTS></DJ_PLAYLISTS>'
    )


# Four tracks and a line whose track is not in the collection.
TRACKS = [
    track(1, "Ember", Artist="Ada", Rating=255),
    track(2, "Drift", Artist="Bo", Rating=102, SampleRate=48000, Kind="AIFF File", path=MUSIC / "b side.aiff"),
    track(3, "Cinder", Artist="Cy", Kind="WAV File", path=MUSIC / "Cinder.wav"),
    track(4, "Amber", Artist="Di", Rating=153),
]
TREE = [
    ("Tour/", [("Warm up", [1, 2, 99]), ("Late/", [("Peak", [3, 4]), ("After", [1, 4])])]),
    ("Radio", [2, 3]),
]
LIBRARY = library_xml(TRACKS, TREE)

MARKS = {"on": "x", "some": "~", None: "."}


class Lists:
    """An App with a library, and its lists as short lines of text.

    Folders end with "/" when open and with "/…" when closed.
    """

    def __init__(self, app: App, path: Path) -> None:
        self.app, self.path = app, path

    def write(self, xml: str) -> None:
        self.path.write_text(xml, encoding="utf-8")

    def load(self, xml: str) -> None:
        self.write(xml)
        self.app.app.library.load(self.path)
        self.app.settle()

    @property
    def state(self) -> dict[str, Any]:
        return self.app.state

    def playlists(self) -> list[str]:
        ticks = self.state["playlistTicks"]
        return [
            "  " * r["depth"] + f"{MARKS[ticks.get(r['id'])]} {r['name']}"
            + ("" if r["kind"] == "playlist" else "/" if r["open"] else "/…")
            for r in self.state["playlists"]["rows"]
        ]

    def tracks(self) -> list[str]:
        lines, rows = [], self.state["trackRows"]
        for key in self.state["tracks"]["order"]:
            group = self.state["groups"][key]
            mark = MARKS[self.state["groupTicks"].get(key)]
            lines.append(f"{mark} {group['name']}, {group['count']}" + ("" if group["open"] else "…"))
            if group["open"]:
                lines += [
                    f"  {MARKS[self.state['trackTicks'].get(id)]} {rows[id]['n']} {rows[id]['title']}"
                    for id in group["rows"]
                ]
        return lines

    def ticked(self) -> dict[str, tuple[str, ...]]:
        """Playlist name -> keys, as Convert gets them; {} when it gets a reason."""
        chosen = self.app.app.library.selection()
        if isinstance(chosen, str):
            return {}
        return {pair[1]: chosen.keys[pair] for pair in chosen.playlists}

    def playlist(self, name: str) -> str:
        return next(r["id"] for r in self.state["playlists"]["rows"] if r["name"] == name)

    def track(self, group: str, title: str) -> str:
        rows = self.state["trackRows"]
        for key in self.state["tracks"]["order"]:
            if self.state["groups"][key]["name"] == group:
                return next(i for i in self.state["groups"][key]["rows"] if rows[i]["title"].endswith(title))
        raise AssertionError(f"{group} is not listed")

    def group(self, name: str) -> str:
        return next(k for k in self.state["tracks"]["order"] if self.state["groups"][k]["name"] == name)

    def tick(self, *names: str, **more: Any) -> None:
        for name in names:
            self.app.do("tickPlaylist", id=self.playlist(name), **more)

    def tick_track(self, group: str, title: str, **more: Any) -> None:
        self.app.do("tickTrack", id=self.track(group, title), **more)

    def tick_group(self, name: str, **more: Any) -> None:
        self.app.do("tickTrack", id=self.group(name), **more)
