"""For shots.py: every screen of the app, at the usual size and the smallest.

The imports are inside, as the home folder is made with the first of them.
"""

from __future__ import annotations

import json

SIZES = {"": (1120, 760), "-small": (720, 560)}


def converted_library(folder) -> None:
    """An import file with converted tracks, to manage."""
    import converter_manifest
    from gui_prefs import import_xml_path
    from ui_demo import TRACKS, make_audio
    from ui_lists import library_xml, track

    (folder / "AIFF").mkdir(parents=True)
    tracks, sources = [], {}
    for n, (label, (_ext, bits, _rate, stars)) in enumerate(TRACKS.items(), 1):
        path = folder / "AIFF" / f"{label[:60]}.aiff"
        if bits:
            make_audio(path, 16, 44100)
        artist, title = label.split(" - ", 1)
        tracks.append(track(n, title, Artist=artist, Kind="AIFF File", Rating=stars * 51, path=path))
        sources[f"/m/{n}.flac"] = {"aiff": {"dest": f"AIFF/{path.name}"}}
    tree = [
        ("Summer tour/", [("Early doors [AIFF]", [1, 2, 3]), ("Peak time [AIFF]", [2, 6, 7, 1]),
                          ("Closing with a rather long playlist name [AIFF]", [3, 4])]),
        ("Radio show [AIFF]", [1, 5, 6]), ("Second hour [AIFF]", [5, 4]),
    ]
    xml = library_xml(tracks, tree).replace("<COLLECTION>", '<PRODUCT Name="rekordbox"/><COLLECTION>')
    import_xml_path(folder).write_text(xml, encoding="utf-8")
    converter_manifest.manifest_path(folder).write_text(
        json.dumps({"version": 2, "layout": "format-flat", "tracks": sources})
    )


def run(app, shot, home) -> None:
    import converter_manifest
    from ui_convert import Gate, make_tone, until

    ui, page = app.app, app.page

    def both(name: str) -> None:
        for ending, (width, height) in reversed(SIZES.items()):
            page.set_viewport_size({"width": width, "height": height})
            app.settle()
            shot(name + ending)

    def row(where: str, text: str, **how) -> None:
        page.locator(f"{where} .rows > *", has_text=text).first.click(**how)
        app.settle()

    both("empty")
    for kind in ("welcome", "guide"):
        ui.help.welcome(lambda: None) if kind == "welcome" else ui.help.open_guide()
        app.settle()
        both(kind)
        page.keyboard.press("Escape")
        app.settle()
    out = home / "Documents" / "rekordbox-converter"
    ui.settings.set_output_dir(out)
    ui.library.load(app.demo)
    app.settle()
    app.do("clearPlaylists")
    both("nothing-ticked")
    app.do("tickAllPlaylists")
    both("main")
    app.type("#tracks-search", "lanterns")
    page.wait_for_timeout(300)
    app.settle()
    both("search")
    app.do("searchTracks", query="")
    for name, button in (("menu-library", "#library"), ("menu-folder", "#folder")):
        if page.locator(button).count():
            app.click(button)
            both(name)
            app.press("Escape")

    # Two reasons why Convert is off, and a library that is gone.
    broken = home / "Documents" / "Somewhere else with quite a long name to see what happens"
    broken.mkdir()
    converter_manifest.manifest_path(broken).write_text("{no")
    ui.settings.set_output_dir(broken)
    app.settle()
    both("bad-folder")
    ui.settings.set_output_dir(out)
    app.settle()
    ui.library.loading = True
    ui.touch("app", "library", "convert", "tracks", "playlists")
    app.step()
    both("loading")
    ui.library.loading = False
    ui.library.error = "This file is no Rekordbox XML."
    ui.touch("app", "library", "convert", "tracks", "playlists")
    app.settle()
    both("failed")
    ui.library.error = ""
    ui.touch("app", "library", "convert", "tracks", "playlists")
    app.settle()

    app.do("setBitDepth", value="16")
    app.do("setSampleRate", value="44100")
    app.do("setFormat", value="aiff")
    app.do("startConvert")
    both("preview")
    with Gate(after=3) as gate:
        ui.send("dialogAnswer", {"id": app.dialog["id"], "answer": "convert", "data": {}})
        until(app, lambda: (app.state["run"] or {}).get("title") == "Converting 4 of 6")
        ui.conversion._run.progress.left = "about 6 min left"
        ui.touch("run")
        app.step()
        for ending, (width, height) in reversed(SIZES.items()):
            page.set_viewport_size({"width": width, "height": height})
            page.wait_for_timeout(400)
            shot("converting" + ending)
        gate.open()
        app.settle()
    both("partial")
    app.answer("done")
    for path in sorted((out / "AIFF").glob("*.aiff"))[:2]:
        make_tone(path, freq=880)
    app.do("startConvert")
    both("conflicts")
    app.answer("keep")
    app.answer("cancel")

    library = home / "Documents" / "converted"
    converted_library(library)
    ui.settings.set_output_dir(library)
    app.settle()
    app.do("openManage")
    row("#playlist-list", "Peak time")
    row("#track-list", "Gone Missing")
    app.do("trashTracks")
    row("#track-list", "First Light")
    app.do("removeTracks")
    row("#track-list", "Second Wind")
    both("manage")
    app.do("saveManage")
    both("save")
