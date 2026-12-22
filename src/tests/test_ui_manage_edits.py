#!/usr/bin/env python3
"""What a change does to each row, compared with what Save then writes."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import random
import unittest
from collections import Counter

import rb_playlist_to_wav  # noqa: F401  (first, because of an import cycle)
from import_edit import collection_track_label, load_import_edit_draft, save_import_edit_draft
from ui.catalog import catalog_of
from ui.edits import TO_TRASH, Edits, applied, files_on_disk, preview
from ui_manage import ManageCase, converted_library, to_trash


class EditsCase(ManageCase):
    def edits(self, **library) -> Edits:
        converted_library(self.library, **library)
        return self.load()

    def load(self) -> Edits:
        self.draft = load_import_edit_draft(self.library)
        self.catalog = catalog_of(self.draft.root)
        self.nodes = {n.name: n for n in self.catalog.playlists.values()}
        return Edits(self.catalog, files_on_disk(self.draft.root))

    def row(self, playlist: str, place: int) -> str:
        return self.nodes[playlist].tracks[place - 1].id

    def said(self, edits: Edits, playlist: str) -> list[str]:
        return [edits.marks.get(t.id, {"text": ""})["text"] for t in self.nodes[playlist].tracks]


class ChangeTests(EditsCase):
    def test_a_row_taken_out_keeps_its_file(self) -> None:
        edits = self.edits()
        edits.remove_lines([self.row("Warm up", 3)])
        self.assertEqual(self.said(edits, "Warm up"), ["", "", "Removed on save"])
        self.assertEqual(self.said(edits, "Peak"), ["", ""])

    def test_a_track_in_the_trash_leaves_every_playlist(self) -> None:
        edits = self.edits()
        edits.trash([self.row("Peak", 1)])
        self.assertEqual(self.said(edits, "Warm up"), [TO_TRASH, "", TO_TRASH])
        self.assertEqual(self.said(edits, "Peak"), [TO_TRASH, ""])
        self.assertEqual(edits.waiting, 1)

    def test_a_removed_playlist_takes_only_its_own_tracks_to_the_trash(self) -> None:
        edits = self.edits()
        edits.remove_playlists([self.nodes["Warm up"]])
        self.assertEqual(
            self.said(edits, "Warm up"),
            ["Removed on save", TO_TRASH, "Removed on save"],
        )
        self.assertEqual(self.said(edits, "Peak"), ["", ""])
        self.assertEqual(
            edits.marks[self.nodes["Warm up"].id]["text"], "Removed on save, 1 file to the Trash"
        )
        self.assertEqual({edits.marks[t.id]["undo"] for t in self.nodes["Warm up"].tracks}, {""})

    def test_the_last_playlist_with_a_track_takes_it_to_the_trash(self) -> None:
        edits = self.edits()
        edits.remove_playlists([self.nodes["Peak"], self.nodes["Radio"]])
        self.assertEqual(self.said(edits, "Peak"), ["Removed on save", TO_TRASH])
        self.assertEqual(self.said(edits, "Radio"), [TO_TRASH, TO_TRASH])
        edits.undo(edits.marks[self.nodes["Peak"].id]["undo"])
        self.assertEqual(self.said(edits, "Peak"), ["", ""])
        self.assertEqual(self.said(edits, "Radio"), ["Removed on save", TO_TRASH])

    def test_a_missing_file_cannot_go_to_the_trash(self) -> None:
        converted_library(self.library)
        (self.library / "WAV" / "Drift.wav").unlink()
        edits = self.load()
        edits.trash([self.row("Warm up", 2)])
        self.assertEqual(self.said(edits, "Warm up")[1], "Removed on save")

    def test_what_cannot_be_removed(self) -> None:
        edits = self.edits(tree=[("Tour/", [("Old", [1, 99])])], names={1: "Ember", 5: "Loose"})
        loose, unknown_track = self.row("Unknown", 1), self.row("Old", 2)
        self.assertEqual(edits.lines([loose, "gone"]), [], "it is in no playlist")
        self.assertEqual(edits.tracks([loose, unknown_track]), ["5"], "99 has no file")
        self.assertEqual(edits.playlists([self.nodes["Unknown"], *self.catalog.folders.values()]), [])
        edits.trash([loose])
        self.assertEqual(self.said(edits, "Unknown"), [TO_TRASH])
        self.assertEqual(edits.tracks([loose]), [], "it goes already")


class UndoTests(EditsCase):
    def test_the_bigger_change_brings_the_smaller_back(self) -> None:
        edits = self.edits()
        first = self.row("Warm up", 1)
        edits.remove_lines([first])
        edits.trash([self.row("Peak", 1)])
        self.assertEqual((edits.waiting, edits.marks[first]["text"]), (1, TO_TRASH))
        edits.undo(edits.marks[first]["undo"])
        self.assertEqual(self.said(edits, "Warm up"), ["Removed on save", "", ""])
        self.assertEqual((edits.waiting, self.said(edits, "Peak")), (1, ["", ""]))
        edits.undo(edits.marks[first]["undo"])
        self.assertEqual((edits.waiting, edits.changes, edits.marks), (0, (), {}))

    def test_a_playlist_brings_back_what_was_changed_in_it_before(self) -> None:
        edits = self.edits()
        edits.trash([self.row("Radio", 2)])
        edits.remove_playlists([self.nodes["Radio"]])
        self.assertEqual(edits.waiting, 1, "Amber is in no other playlist")
        edits.undo(edits.marks[self.nodes["Radio"].id]["undo"])
        self.assertEqual(self.said(edits, "Radio"), ["", TO_TRASH])
        self.assertEqual(edits.waiting, 1)

    def test_a_late_undo_hits_no_other_change(self) -> None:
        edits = self.edits()
        edits.remove_lines([self.row("Radio", 1)])
        old = edits.marks[self.row("Radio", 1)]["undo"]
        edits.undo(old)
        edits.remove_lines([self.row("Radio", 2)])
        edits.undo(old)
        self.assertEqual(self.said(edits, "Radio"), ["", "Removed on save"])


class SameAsSaveTests(EditsCase):
    """Random clicks: the marks must say what import_edit.py does."""

    def test_marks_counts_and_rows_agree_with_the_draft(self) -> None:
        dice = random.Random(7)
        names = {n: f"T{n}" for n in range(1, 13)}
        for _round in range(60):
            tree = [
                (f"P{p}", [dice.choice([*names, 99]) for _ in range(dice.randint(0, 6))])
                for p in range(4)
            ]
            self.library = self.folder / f"library {_round}"
            edits = self.edits(names=names, tree=[("F/", tree[:2]), *tree[2:]])
            for name in dice.sample(sorted(names.values()), 2):
                (self.library / "WAV" / f"{name}.wav").unlink()
            edits = self.load()
            for _click in range(dice.randint(1, 12)):
                self.click(edits, dice)
                self.compare(edits)
            missing = [t.id for n in self.catalog.real_playlists for t in n.tracks if t.key == "99"]
            edits.remove_lines(missing)
            self.assertEqual(edits.lost(), [])
            draft = applied(self.draft, edits.steps())
            left = {
                n.name: [t.key for t in n.tracks if t.id not in edits.marks]
                for n in self.catalog.real_playlists if n.id not in edits.marks
            }
            save_import_edit_draft(draft, move_to_trash=to_trash)
            self.load()
            now = {n.name: [t.key for t in n.tracks] for n in self.catalog.real_playlists}
            self.assertEqual(now, left, "exactly the rows without a mark stay, in order")

    def click(self, edits: Edits, dice: random.Random) -> None:
        rows = [t.id for n in self.nodes.values() for t in n.tracks]
        some = dice.sample(rows, min(len(rows), dice.randint(1, 3)))
        kind = dice.choice(["line", "line", "trash", "playlist", "undo", "undo"])
        if kind == "line":
            edits.remove_lines(some)
        elif kind == "trash":
            edits.trash(some)
        elif kind == "playlist":
            edits.remove_playlists([dice.choice(list(self.nodes.values()))])
        elif edits.changes:
            edits.undo(dice.choice(edits.changes).id)

    def compare(self, edits: Edits) -> None:
        before = self.draft.root, list(self.draft.root.iter())
        steps = edits.steps()
        draft = applied(self.draft, steps)
        self.assertEqual((self.draft.root, list(self.draft.root.iter())), before)
        self.assertEqual(draft.dirty, bool(edits.changes))

        gone = [
            (n, t) for n in self.catalog.playlists.values() for t in n.tracks if t.id in edits.marks
        ]
        self.assertEqual(
            Counter((r.track, r.playlist, r.trash) for r in preview(draft, steps) if r.change != "Remove playlist"),
            Counter(
                (collection_track_label(self.draft.root, t.key), " / ".join(filter(None, n.pair)),
                 edits.marks[t.id]["trash"]) for n, t in gone
            ),
        )
        trashed = {f"WAV/T{t.key}.wav" for _n, t in gone if edits.marks[t.id]["trash"]}
        self.assertEqual(draft.trash_relative_dests, trashed)

        def result(changes) -> tuple:
            other = Edits(self.catalog, edits.on_disk)
            other.changes = tuple(changes)
            made = applied(self.draft, other.steps())
            nodes = [[e.get("Key") for e in n.findall("TRACK")] for n in made.root.iter("NODE")]
            return nodes, sorted(made.trash_relative_dests), made.manifest.tracks

        # Of two changes that include each other neither matters alone; there
        # are none, so leaving out all that do not matter changes nothing.
        now = result(edits.changes)
        needed = [c for c in edits.changes if result(x for x in edits.changes if x is not c) != now]
        self.assertEqual(edits.waiting, len(needed))
        self.assertEqual(result(needed), now)


if __name__ == "__main__":
    unittest.main()
