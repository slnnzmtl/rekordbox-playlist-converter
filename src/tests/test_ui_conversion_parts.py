#!/usr/bin/env python3
"""The words and numbers of a conversion: bar, preview rows, report."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import rb_playlist_to_wav  # noqa: F401  (first, because of an import cycle)
from convert.models import (
    ConversionPreview,
    ConversionPreviewItem,
    ConvertStats,
    ItemResult,
    PlannedTrack,
    PreparedConversion,
)
from convert.preview import format_preview_plain_summary, format_size_short
from convert.progress import format_time_left
from ui.loop import Loop
from ui.preview import Tracks, preview_props
from ui.progress import Feed, Progress, TimeLeft
from ui.report import broken_report, finish_report

NO_TRACKS = Tracks({}, (), (), ())


class ProgressTests(unittest.TestCase):
    def setUp(self) -> None:
        self.now = 0.0

    def progress(self, playlists: int = 1) -> Progress:
        return Progress(playlists, clock=lambda: self.now)

    def test_preparing_moves_a_little_over_all_playlists(self) -> None:
        bar = self.progress(2)
        bar.start_playlist("Peak time", 0, 2)
        self.assertEqual(bar.title, "Preparing “Peak time” (1 of 2)")
        seen = []
        for current in (1, 2):
            bar.prepared(current, 2, "a.wav")
            seen.append(bar.percent)
        bar.start_playlist("Closing", 1, 2)
        bar.prepared(2, 2, "b.wav")
        seen.append(bar.percent)
        bar.checked(1, 2, "a.wav")
        seen.append(bar.percent)
        bar.checked(2, 2, "b.wav")
        seen.append(bar.percent)
        self.assertEqual(seen, sorted(set(seen)))
        self.assertEqual(seen[-1], 10)
        self.assertEqual(bar.left, "")

    def test_never_goes_back(self) -> None:
        bar = self.progress(2)
        bar.start_playlist("b", 1, 2)
        bar.prepared(2, 2, "x")
        reached = bar.percent
        bar.start_playlist("a", 0, 2)
        bar.prepared(1, 2, "x")
        self.assertEqual(bar.percent, reached)

    def test_an_empty_playlist_does_not_divide_by_zero(self) -> None:
        bar = self.progress(0)
        bar.prepared(0, 0, "")
        bar.checked(0, 0, "")
        bar.start_writing([], [])
        self.assertEqual(bar.title, "Checking the converted files")

    def test_big_files_move_it_further_and_files_to_skip_do_not(self) -> None:
        bar = self.progress()
        bar.start_writing(["small", "big", "skipped"], [1_000_000, 100_000_000, None])
        self.assertEqual(bar.title, "Converting 1 of 2")
        self.assertFalse(bar.started(2))
        bar.finished(2)
        self.assertEqual((bar.title, bar.percent), ("Converting 1 of 2", 10))
        self.assertTrue(bar.started(0))
        bar.finished(0)
        small = bar.percent - 10
        self.assertEqual(bar.title, "Converting 2 of 2")
        bar.started(1)
        self.assertEqual(bar.detail, "big")
        bar.finished(1)
        self.assertGreater(bar.percent - 10 - small, 10 * small)
        self.assertEqual(bar.title, "Converting 2 of 2")
        self.assertLess(bar.percent, 100, "the import file is still to come")

    def test_a_cancelled_file_is_no_progress(self) -> None:
        bar = self.progress()
        bar.start_writing(["a", "b"], [1, 1])
        bar.started(0)
        bar.finished(0, counts=False)
        self.assertEqual((bar.title, bar.percent), ("Converting 1 of 2", 10))


class TimeLeftTests(unittest.TestCase):
    def setUp(self) -> None:
        self.now = 0.0
        self.time = TimeLeft(lambda: self.now)

    def finish(self, files: int, seconds_each: float, total: int, start: int = 0) -> list[str]:
        shown = []
        for number in range(start + 1, start + files + 1):
            self.now += seconds_each
            self.time.finished(number / total)
            shown.append(self.time.text)
        return shown

    def test_says_nothing_until_it_can_judge(self) -> None:
        self.assertEqual(self.finish(4, 1, 100), [""] * 4)
        self.assertNotEqual(self.finish(1, 1, 100, start=4), [""])

    def test_steady_work_counts_down(self) -> None:
        shown = [text for text in self.finish(160, 3, 160) if text]
        distinct = list(dict.fromkeys(shown))
        changes = sum(1 for a, b in zip(shown, shown[1:]) if a != b)
        self.assertEqual(changes, len(distinct) - 1, "never goes back to an earlier time")
        self.assertLess(len(distinct), 14)

    def test_waiting_in_the_preview_does_not_count(self) -> None:
        bar = Progress(1, lambda: self.now)
        bar.wait_for_answer()
        self.now += 3600
        bar.start_writing([str(n) for n in range(100)], [1000] * 100)
        for number in range(50):
            self.now += 6
            bar.started(number)
            bar.finished(number)
        self.assertRegex(bar.left, "^about [56] min left$")

    def test_the_words(self) -> None:
        for seconds, words in (
            (20, "less than a minute left"), (89, "about 1 min left"), (190, "about 3 min left"),
            (3600, "about 1 h left"), (3900, "about 1 h 5 min left"),
        ):
            self.assertEqual(format_time_left(seconds), words)

    def test_one_slow_file_does_not_make_it_jump(self) -> None:
        self.finish(40, 3, 160)
        before = self.time._shown
        self.finish(1, 60, 160, start=40)
        after = self.time._shown
        assert before is not None and after is not None
        self.assertLess(abs(after - before), 120)


class FeedTests(unittest.TestCase):
    def test_bundles_what_comes_in_quick_succession(self) -> None:
        now = [0.0]
        loop = Loop(clock=lambda: now[0])
        seen, told = [], []
        feed = Feed(loop, lambda: told.append(len(seen)))
        for number in range(5):
            feed.put(lambda number=number: seen.append(number))
        loop.run_pending()
        for number in range(5, 9):
            feed.put(lambda number=number: seen.append(number))
            loop.run_pending()
        self.assertEqual(told, [5])
        now[0] += 0.1
        loop.run_pending()
        self.assertEqual((seen, told), (list(range(9)), [5, 9]))
        now[0] += 0.1
        loop.run_pending()
        feed.put(lambda: seen.append(9))
        loop.run_pending()
        self.assertEqual(told, [5, 9, 10], "at once after a pause")

    def test_the_rest_can_be_had_at_once(self) -> None:
        loop = Loop(clock=lambda: 0.0)
        seen: list[int] = []
        feed = Feed(loop, lambda: None)
        feed.put(lambda: seen.append(1))
        feed.drain()
        self.assertEqual(seen, [1])
        loop.run_pending()
        self.assertEqual(seen, [1])


def planned(name: str, **details) -> PlannedTrack:
    return PlannedTrack(
        source_el=ET.Element("TRACK"), source_path=Path(f"/music/{name}.flac"),
        dest_path=Path(f"/out/WAV/{name}.wav"), dest_location="", dest_name=f"{name}.wav",
        codec=None, passthrough=False, noop=False, **details,
    )


def prepared(actions: list[tuple[str, str]], *, playlists: list[str] | None = None,
             warnings: list[str] | None = None) -> PreparedConversion:
    """Preview items as (action, reason code) for tracks "0", "1", …"""
    items = [planned(str(i), bit_depth=24, sample_rate=48000) for i in range(len(actions))]
    preview = ConversionPreview(
        len(items), len(items), len(items), 0, len(warnings or []),
        [
            ConversionPreviewItem(
                f"WAV/{i}.wav", action, 24, 48000, size_bytes=5_000_000,
                write_kind={"transcode": "audio", "recreate_missing": "audio",
                            "overwrite_modified": "audio", "update_metadata": "metadata"}.get(action, "none"),
                reason_code=reason, reason=reason,
            )
            for i, (action, reason) in enumerate(actions)
        ],
    )
    plans = [
        SimpleNamespace(
            wav_playlist_name=name, warnings=(warnings or []) if i == 0 else [], unreadable=[],
            output_format="wav",
        )
        for i, name in enumerate(playlists or ["Peak time [WAV]"])
    ]
    return PreparedConversion(
        plans=plans, items=items, manifest=None, preview=preview,  # type: ignore[arg-type]
        library_dir=Path("/out"), output=Path("/out/rekordbox-import.xml"), skipped=[],
    )


class PreviewWordsTests(unittest.TestCase):
    def rows(self, *actions: tuple[str, str]) -> list[dict]:
        props = preview_props(prepared(list(actions)), NO_TRACKS)
        return sorted(props["rows"], key=lambda row: row["id"])

    def test_every_action_has_plain_words(self) -> None:
        rows = self.rows(
            ("recreate_missing", "not_converted"), ("transcode", "source_changed"),
            ("rewrite_container", "revision_changed"), ("update_metadata", "metadata_changed"),
            ("reuse", "unchanged"), ("in_place_noop", "in_place"), ("refresh_xml", "metadata_changed"),
            ("external_modification_conflict", "external_modification"),
        )
        self.assertEqual(
            [(row["action"], row["reason"]) for row in rows],
            [
                ("Convert", "Not converted yet"),
                ("Convert again", "The source file changed"),
                ("Convert again", "This version of the app writes files differently"),
                ("Update tags", "Details changed in Rekordbox"),
                ("Skip", "Already converted"),
                ("Skip", "The source is the converted file"),
                ("Skip", "Already converted, only its details changed in Rekordbox"),
                ("Choose", "Changed outside this app"),
            ],
        )

    def test_filters_count_and_skipped_rows_have_no_result(self) -> None:
        props = preview_props(
            prepared([("reuse", "unchanged"), ("transcode", "source_changed"),
                      ("keep_modified", "external_modification")]),
            NO_TRACKS,
        )
        self.assertEqual(
            {f["id"]: f["count"] for f in props["filters"]},
            {"all": 3, "write": 1, "same": 1, "attention": 1},
        )
        rows = {row["id"]: row for row in props["rows"]}
        self.assertEqual((rows[0]["result"], rows[0]["size"]), ("", ""))
        self.assertEqual(rows[1]["result"], "WAV · 24-bit · 48 kHz")
        self.assertTrue(rows[1]["size"])
        self.assertEqual(props["rows"][0]["id"], 2, "what needs a look comes first")

    def test_a_rate_alone_can_be_reduced(self) -> None:
        batch = prepared([("transcode", "not_converted")])
        batch.items[0].source_rate, batch.items[0].source_bits = 96000, 24
        self.assertEqual(
            preview_props(batch, NO_TRACKS)["rows"][0]["note"], "Reduced from 24-bit · 96 kHz"
        )


class SummaryTests(unittest.TestCase):
    MB = 1024 * 1024

    def _item(self, action: str, kind: str = "none", size: int | None = None):
        return ConversionPreviewItem(
            relative_dest="x.wav",
            action=action,
            bit_depth=16,
            sample_rate=44100,
            size_bytes=size,
            write_kind=kind,
        )

    def _summary(self, items, free: int = 192 * 1024 * MB) -> str:
        preview = ConversionPreview(
            selected=len(items), resolved=len(items), unique_outputs=len(items),
            duplicates=0, missing=0, items=items,
        )
        return format_preview_plain_summary(
            preview, Path("/"), disk_usage=lambda _p: SimpleNamespace(free=free)
        )

    def test_plain_summary(self) -> None:
        items = [
            self._item("transcode", "audio", 100 * self.MB),
            self._item("transcode", "audio", 44 * self.MB),
            self._item("reuse"),
            self._item("missing_source"),
        ]
        text = self._summary(items)
        self.assertTrue(
            text.startswith("2 files to convert, 1 already converted, 1 missing; "),
            text,
        )
        self.assertTrue(text.endswith("needed, 192 GB free"), text)

    def test_nothing_to_write_has_no_space_part(self) -> None:
        items = [self._item("reuse"), self._item("unreadable_source")]
        self.assertEqual(
            self._summary(items),
            "Nothing to convert, 1 already converted, 1 can’t be read",
        )

    def test_one_file_and_conflicts(self) -> None:
        items = [
            self._item("transcode", "audio", self.MB),
            self._item("external_modification_conflict"),
            self._item("update_metadata", "metadata"),
        ]
        text = self._summary(items)
        self.assertTrue(
            text.startswith(
                "1 file to convert, 1 tag update, 1 changed outside this app; "
            ),
            text,
        )

    def test_only_the_xml_entry_changes_counts_as_converted(self) -> None:
        self.assertEqual(
            self._summary([self._item("refresh_xml", "metadata")]),
            "Nothing to convert, 1 already converted",
        )

    def test_a_kept_file_is_named_as_kept(self) -> None:
        self.assertEqual(
            self._summary([self._item("reuse"), self._item("keep_modified")]),
            "Nothing to convert, 1 already converted, 1 kept as you changed it",
        )

    def test_short_sizes(self) -> None:
        self.assertEqual(format_size_short(1000), "1 MB")
        self.assertEqual(format_size_short(144 * self.MB), "144 MB")
        self.assertEqual(format_size_short(1434 * self.MB), "1.4 GB")
        self.assertEqual(format_size_short(192 * 1024 * self.MB), "192 GB")


class ReportWordsTests(unittest.TestCase):
    def report(self, *results: tuple[str, str, str, str], cancelled=False, synced=(True,), **options):
        """Results as (outcome, action, write, error)."""
        batch = prepared([("transcode", "")] * len(results), **options)
        stats = ConvertStats(
            item_results=[
                ItemResult(Path(f"/music/{i}.flac"), Path(f"/out/{i}.wav"), action, outcome,
                           error=error or None, write=write, playlists=("Peak time [WAV]",))
                for i, (outcome, action, write, error) in enumerate(results)
            ],
            playlist_results=[SimpleNamespace(fully_synced=ok) for ok in synced],
        )
        return finish_report(batch, stats, NO_TRACKS, cancelled=cancelled)

    OK = ("succeeded", "transcode", "transcode", "")
    SAME = ("succeeded", "reuse", "", "")

    def test_all_good(self) -> None:
        report = self.report(self.OK, self.OK, self.SAME)
        self.assertEqual(report.title, "2 tracks converted")
        self.assertEqual(report.props["sub"], "1 already converted. Saved to /out")
        self.assertTrue(report.props["good"])
        self.assertEqual(
            report.props["importStep"],
            "Drag the [WAV] playlist from the rekordbox xml pane into Playlists. "
            "Do not use File → Import.",
        )

    def test_only_tags(self) -> None:
        report = self.report(("succeeded", "update_metadata", "", ""), self.SAME)
        self.assertEqual(report.title, "1 track updated")

    def test_every_kind_of_trouble_has_a_row(self) -> None:
        report = self.report(
            self.OK,
            ("conflict", "transcode", "", ""),
            ("state_changed", "transcode", "", ""),
            ("failed", "transcode", "", "/music/3.flac: ffmpeg exploded"),
            warnings=["missing source file: /music/gone.flac"],
        )
        self.assertEqual(report.title, "1 of 5 tracks converted")
        self.assertEqual(report.props["sub"], "4 tracks need attention")
        rows = report.props["problems"]
        self.assertEqual([r["problem"] for r in rows], ["Missing", "Failed", "Changed", "Changed"])
        self.assertTrue(all(r["what"] for r in rows))
        self.assertIn("ffmpeg exploded", rows[1]["detail"])
        self.assertIn("in Peak time [WAV]", rows[1]["path"])
        self.assertIn("only the tracks that are not done yet", report.props["note"])

    def test_known_errors_get_advice(self) -> None:
        for error, advice in (
            ("[Errno 28] No space left on device", "Free up space"),
            ("too long: about 5.0 GB at 24-bit", "lower quality"),
            ("unsupported format: /music/0.ogg", "cannot be converted"),
            ("invalid Rekordbox file URL: (empty)", "no usable path"),
            ("[Errno 13] Permission denied: '/out'", "permissions"),
            ("not a readable audio file: /music/0.flac", "damaged"),
            ("something else", "convert again"),
        ):
            with self.subTest(error):
                (row,) = [
                    r for r in self.report(("failed", "transcode", "", error)).props["problems"]
                    if r["problem"] == "Failed"
                ]
                self.assertIn(advice, row["what"])

    def test_a_playlist_that_was_not_written_must_not_be_imported(self) -> None:
        report = self.report(
            self.OK, ("failed", "transcode", "", "no"),
            playlists=["Peak time [WAV]", "Closing [WAV]"], synced=(True, False),
        )
        self.assertEqual(report.props["problems"][-1]["problem"], "Not updated")
        self.assertEqual(report.props["problems"][-1]["track"], "Closing [WAV]")
        self.assertTrue(report.props["importStep"].startswith("Drag only “Peak time [WAV]” from"))
        self.assertEqual(report.props["sub"], "1 track needs attention")

    def test_nothing_worked(self) -> None:
        report = self.report(("failed", "transcode", "", "no"), synced=(False,))
        self.assertEqual((report.verdict, report.title), ("Failed", "No tracks were converted"))
        self.assertFalse(report.props["steps"])
        self.assertTrue(report.props["noSteps"])
        self.assertFalse(report.props["good"])

    def test_cancelled(self) -> None:
        report = self.report(
            self.OK, ("cancelled", "cancelled", "", ""), cancelled=True, synced=(False,)
        )
        self.assertEqual((report.verdict, report.trouble), ("Cancelled", False))
        self.assertEqual((report.done, report.total), (1, 2))
        self.assertEqual(report.props["problems"], [])

    def test_cancelled_with_a_failure(self) -> None:
        report = self.report(
            self.OK, ("failed", "transcode", "", "no"), ("cancelled", "cancelled", "", ""),
            cancelled=True,
        )
        self.assertTrue(report.trouble)
        self.assertEqual(report.title, "Cancelled")
        self.assertEqual(
            report.props["sub"], "1 of 3 tracks converted. 1 track needs attention"
        )

    def test_a_run_that_broke_off(self) -> None:
        title, props = broken_report(["no disk"], written=0)
        self.assertEqual((title, props["lines"]), ("Nothing was converted", ["No disk"]))
        self.assertFalse(props["canReveal"])
        title, props = broken_report(["no disk"], written=3)
        self.assertEqual(title, "The conversion stopped")
        self.assertIn("kept", props["note"])
        self.assertTrue(props["canReveal"])


if __name__ == "__main__":
    unittest.main()
