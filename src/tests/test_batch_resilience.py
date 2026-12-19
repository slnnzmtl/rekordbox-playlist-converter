#!/usr/bin/env python3
"""One bad track must not stop a batch, and checks must scale with it."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.sax.saxutils import quoteattr

_SRC = Path(__file__).resolve().parents[1]
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import convert.write as convert_write
import converter_manifest
import ffmpeg_tools
import rb_playlist_to_wav as cli
from cli_error import CliError
from convert.models import (
    ConversionPreviewItem,
    conversion_exit_code,
    conversion_report_title,
)
from convert.prepare import prepare_batch
from convert.preview import (
    format_preview_summary,
    preview_block_message,
    preview_write_bytes,
)
from library_lock import (
    LOCK_NAME,
    STALE_AFTER_S,
    library_lock,
    remove_stale_temp_files,
)
from rekordbox_xml import encode_location, load_dj_playlists

_HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


class LibraryCase(unittest.TestCase):
    """Real audio files, a Rekordbox XML and an empty output library."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.library = self.root / "lib"
        self.output = self.library / "rekordbox-import.xml"
        for name in ("one.flac", "two.flac", "lossy.mp3"):
            subprocess.run(
                ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                 "sine=d=0.3:r=44100", "-ac", "2", str(self.root / name)],
                check=True,
            )
        (self.root / "junk.flac").write_bytes(b"not audio" * 50)
        self.locations = {
            "One": encode_location(self.root / "one.flac"),
            "Lossy": encode_location(self.root / "lossy.mp3"),
            "Junk": encode_location(self.root / "junk.flac"),
            "Stream": "http://example.com/a.flac",
            "Two": encode_location(self.root / "two.flac"),
        }

    def _xml(self, playlists: dict[str, list[str]]) -> Path:
        ids = {name: str(i) for i, name in enumerate(self.locations, 1)}
        tracks = "".join(
            f'<TRACK TrackID="{ids[name]}" Name="{name}" Artist="A" '
            f'Kind="FLAC File" Location={quoteattr(url)}/>'
            for name, url in self.locations.items()
        )
        nodes = "".join(
            f'<NODE Name="{title}" Type="1" KeyType="0" Entries="{len(names)}">'
            + "".join(f'<TRACK Key="{ids[n]}"/>' for n in names)
            + "</NODE>"
            for title, names in playlists.items()
        )
        path = self.root / "in.xml"
        path.write_text(
            '<?xml version="1.0" encoding="UTF-8"?><DJ_PLAYLISTS Version="1.0.0">'
            '<PRODUCT Name="rekordbox" Version="6.0.0" Company="P"/>'
            f'<COLLECTION Entries="{len(ids)}">{tracks}</COLLECTION><PLAYLISTS>'
            f'<NODE Type="0" Name="ROOT" Count="{len(playlists)}">{nodes}</NODE>'
            "</PLAYLISTS></DJ_PLAYLISTS>",
            encoding="utf-8",
        )
        return path

    def _prepare(self, playlists: dict[str, list[str]]):
        prepared, errors = prepare_batch(
            self._xml(playlists),
            [(None, name) for name in playlists],
            self.library,
            self.output,
        )
        self.assertEqual(errors, [])
        return prepared

    def _written(self, playlist: str) -> list[str]:
        root = load_dj_playlists(self.output)
        names = {t.get("TrackID"): t for t in root.findall("COLLECTION/TRACK")}
        node = root.find(f".//NODE[@Name='{playlist} [WAV]']")
        return [names[t.get("Key")].get("Name") for t in node.findall("TRACK")]


@unittest.skipUnless(_HAS_FFMPEG, "ffmpeg not available")
class UnreadableTrackTests(LibraryCase):
    def test_batch_converts_the_rest_and_reports_each_bad_track(self) -> None:
        prepared = self._prepare(
            {"P": ["One", "Lossy", "Junk", "Stream", "Two"], "Q": ["Two", "Lossy"]}
        )
        skipped = [i for i in prepared.preview.items if i.action == "unreadable_source"]
        self.assertEqual(
            [i.source_display for i in skipped], ["Stream", "lossy.mp3", "junk.flac"]
        )
        self.assertIn("4 cannot be converted", format_preview_summary(prepared.preview))
        self.assertIsNone(preview_block_message(prepared.preview, self.library))

        stats = convert_write.execute_prepared(prepared)
        failed = {
            r.source.name: r.playlists
            for r in stats.item_results
            if r.outcome == "failed"
        }
        self.assertEqual(
            failed,
            {
                "lossy.mp3": ("P [WAV]", "Q [WAV]"),
                "junk.flac": ("P [WAV]",),
                "Stream": ("P [WAV]",),
            },
        )
        self.assertEqual(stats.converted, 2)
        self.assertEqual(conversion_report_title(stats), "Partial")
        self.assertEqual(conversion_exit_code(stats), 1)
        self.assertEqual(self._written("P"), ["One", "Two"])
        self.assertEqual(self._written("Q"), ["Two"])
        # No leftover name reservation for files that were never written.
        saved = converter_manifest.load_manifest(self.library)
        self.assertEqual(len(saved.tracks), 2)

    def test_source_that_became_unreadable_keeps_its_playlist_entry(self) -> None:
        names = {"P": ["One", "Two"]}
        convert_write.execute_prepared(self._prepare(names))
        before = converter_manifest.load_manifest(self.library).tracks
        (self.root / "one.flac").write_bytes(b"gone bad" * 50)
        convert_write.execute_prepared(self._prepare(names))
        self.assertEqual(self._written("P"), ["One", "Two"])
        after = converter_manifest.load_manifest(self.library).tracks
        self.assertEqual(after.keys(), before.keys())

    def test_nothing_readable_is_blocked_with_reasons(self) -> None:
        xml = self._xml({"P": ["Lossy", "Stream"]})
        err = io.StringIO()
        with contextlib.redirect_stderr(err), patch.object(cli, "report_failure"):
            code = cli.run_convert_batch(
                xml, [(None, "P")], self.library, self.output,
                force=False, dry_run=False,
            )
        self.assertEqual(code, 1)
        self.assertIn("skipping lossy.mp3: unsupported format", err.getvalue())
        self.assertIn("skipping Stream: invalid Rekordbox file URL", err.getvalue())
        self.assertIn("Nothing to convert.", err.getvalue())
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(err):
            code = cli.run_convert_batch(
                xml, [(None, "P")], self.library, self.output,
                force=False, dry_run=True,
            )
        self.assertEqual(code, 1)
        self.assertFalse(self.output.exists())

    def test_source_shared_by_playlists_is_probed_once(self) -> None:
        real = ffmpeg_tools.run_ffprobe
        with patch.object(ffmpeg_tools, "run_ffprobe", side_effect=real) as probe:
            prepared = self._prepare({"P": ["One", "Junk"], "Q": ["One", "Junk"]})
        self.assertEqual(
            sorted(call.args[0].name for call in probe.call_args_list),
            ["junk.flac", "one.flac"],
        )
        self.assertEqual([len(p.tracks) for p in prepared.plans], [1, 1])
        self.assertEqual([len(p.unreadable) for p in prepared.plans], [1, 1])

    def test_track_over_the_4_gb_limit_is_skipped_up_front(self) -> None:
        real = ffmpeg_tools.run_ffprobe

        def probe(path, **kwargs):
            found = real(path, **kwargs)
            if path.name == "one.flac":
                found["streams"][0]["duration"] = str(8 * 3600)
            return found

        with patch.object(ffmpeg_tools, "run_ffprobe", side_effect=probe):
            prepared = self._prepare({"P": ["One", "Two"]})
        (track,) = prepared.plans[0].unreadable
        self.assertRegex(track.reason, r"too long: about 5\.1 GB .* stop at 4 GB")
        self.assertEqual(len(prepared.items), 1)

    def test_second_process_is_refused_until_the_first_ends(self) -> None:
        prepared = self._prepare({"P": ["One"]})
        holder = subprocess.Popen(
            [sys.executable, "-c",
             "import sys, time; sys.path.insert(0, sys.argv[1])\n"
             "from pathlib import Path\nfrom library_lock import library_lock\n"
             "with library_lock(Path(sys.argv[2])):\n"
             "    print('held', flush=True); time.sleep(60)",
             str(_SRC), str(self.library)],
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            self.assertEqual(holder.stdout.readline().strip(), "held")
            with self.assertRaisesRegex(CliError, "Another conversion"):
                convert_write.execute_prepared(prepared)
            self.assertFalse(self.output.exists())
        finally:
            holder.kill()  # a crash must not leave the library locked
            holder.wait()
            holder.stdout.close()
        stats = convert_write.execute_prepared(prepared)
        self.assertEqual(stats.converted, 1)


def _folder_bytes(folder: Path) -> int:
    return sum(p.stat().st_size for p in folder.glob("*")) if folder.is_dir() else 0


@unittest.skipUnless(_HAS_FFMPEG, "ffmpeg not available")
class UnreadableNameTests(LibraryCase):
    def _plan(self):
        self.locations = {k: self.locations[k] for k in ("Junk", "One")}
        xml = self._xml({"P": ["Junk", "One"]})
        text = xml.read_text("utf-8")
        for name in self.locations:
            text = text.replace(f'Name="{name}"', 'Name="Same"')
        xml.write_text(text, encoding="utf-8")
        prepared, errors = prepare_batch(
            xml, [(None, "P")], self.library, self.output, output_format="wav"
        )
        self.assertEqual(errors, [])
        return prepared

    def test_it_does_not_take_the_name_of_a_good_track(self) -> None:
        prepared = self._plan()
        self.assertEqual([i.dest_path.name for i in prepared.items], ["A - Same.wav"])
        self.assertEqual(len(prepared.manifest.tracks), 1)

    def test_the_preview_reason_is_one_line_without_the_path(self) -> None:
        prepared = self._plan()
        (row,) = [
            i for i in prepared.preview.items if i.action == "unreadable_source"
        ]
        self.assertNotIn(str(self.root), row.reason)
        self.assertNotIn("\n", row.reason)
        self.assertGreater(len(row.reason), 10)


class LibraryLockTests(unittest.TestCase):
    def test_a_lock_file_someone_else_owns_still_locks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / LOCK_NAME
            lock.touch()
            lock.chmod(0o444)
            with library_lock(Path(tmp)):
                with self.assertRaisesRegex(CliError, "Another conversion"):
                    with library_lock(Path(tmp)):
                        pass

    @unittest.skipIf(
        sys.platform == "win32" or os.geteuid() == 0, "needs folder permissions"
    )
    def test_a_read_only_output_folder_is_named(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "lib"
            folder.mkdir(mode=0o555)
            with self.assertRaisesRegex(CliError, "cannot write to the output folder"):
                with library_lock(folder):
                    pass


class StaleTempFileTests(unittest.TestCase):
    def test_only_old_files_this_app_named_are_removed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stale = [
                "WAV/.wav-ab12_xyz.tmp.wav",
                "WAV/.wav-ab12_xyz.tmp.wav~",
                "AIFF/.aiff-ab12_xyz.tmp.aiff",
                ".manifest-ab12_xyz.tmp.json",
                ".rb_wav_ab12_xyz.xml",
            ]
            keep = [
                "WAV/Artist - Track.wav",
                "WAV/.wav-mine.tmp.wav",
                "rekordbox-import.xml",
                "import-edit-trash-ab12_xyz/WAV/Only copy.wav",
            ]
            for name in stale + keep:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"x")
            now = (root / keep[0]).stat().st_mtime

            remove_stale_temp_files(root, now=now + 60)
            self.assertTrue(all((root / n).exists() for n in stale))
            remove_stale_temp_files(root, now=now + 2 * STALE_AFTER_S)
            self.assertFalse(any((root / n).exists() for n in stale))
            self.assertTrue(all((root / n).exists() for n in keep))


class DiskEstimateTests(unittest.TestCase):
    def _needed(self, *files: tuple[int, int]) -> int:
        return preview_write_bytes(
            SimpleNamespace(
                items=[
                    ConversionPreviewItem(
                        relative_dest="a", action="transcode", bit_depth=24,
                        sample_rate=48000, write_kind="audio",
                        size_bytes=new, replaces_bytes=old,
                    )
                    for new, old in files
                ]
            )
        )

    def test_replaced_files_only_need_room_while_in_progress(self) -> None:
        self.assertEqual(self._needed((100, 0), (50, 0)), 150)
        # Ten same-size rewrites: room for the four workers, not for all ten.
        self.assertEqual(self._needed(*[(100, 100)] * 10), 400)
        # Growing from 16- to 24-bit needs the difference as well.
        # (six finished, four holding a whole new file beside the old one).
        self.assertEqual(self._needed(*[(150, 100)] * 10), 6 * 50 + 4 * 150)
        self.assertEqual(self._needed((100, 100)), 100)

    @unittest.skipUnless(_HAS_FFMPEG, "ffmpeg not available")
    def test_estimate_covers_the_space_really_used(self) -> None:
        case = LibraryCase()
        case.setUp()
        self.addCleanup(case.doCleanups)
        source = case.root / "deep.flac"
        subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
             "sine=d=1:r=44100", "-ac", "2", "-sample_fmt", "s32", str(source)],
            check=True,
        )
        case.locations["Deep"] = encode_location(source)
        for bits in (24, 16):
            for fmt in ("wav", "aiff"):
                for rerun in (False, True):
                    with self.subTest(bits=bits, fmt=fmt, rerun=rerun):
                        prepared, _errors = prepare_batch(
                            case._xml({"P": ["Deep"]}), [(None, "P")], case.library,
                            case.output, output_format=fmt, max_bit_depth=bits,
                            max_sample_rate=44100, force=True,
                        )
                        media = case.library / fmt.upper()
                        before = _folder_bytes(media)
                        peak = 0

                        def replace_file(src, dst, real=os.replace, folder=media):
                            nonlocal peak
                            peak = max(peak, _folder_bytes(folder))
                            real(src, dst)

                        with patch.object(os, "replace", replace_file):
                            convert_write.execute_prepared(prepared, force=True)
                        # Headers and tags are what the disk check's reserve is for.
                        self.assertLessEqual(
                            peak - before, preview_write_bytes(prepared.preview) + 20000
                        )


class InventoryCheckTests(unittest.TestCase):
    def _prepared(self, library: Path, dest: Path):
        return SimpleNamespace(
            reservation=converter_manifest.ReservationContext.scanned(library),
            items=[SimpleNamespace(dest_path=dest)],
        )

    def test_own_files_are_recognised_without_listing_the_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "WAV" / "a.wav"
            dest.parent.mkdir()
            dest.write_bytes(b"x")
            with patch.object(convert_write, "same_file") as slow:
                found = convert_write._inventory_conflict_for_prepared(
                    self._prepared(Path(tmp), dest)
                )
            self.assertIsNone(found)
            slow.assert_not_called()

    def test_same_name_in_the_other_folder_is_still_a_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for folder in ("WAV", "AIFF"):
                (Path(tmp) / folder).mkdir()
            (Path(tmp) / "AIFF" / "a.wav").write_bytes(b"x")
            dest = Path(tmp) / "WAV" / "a.wav"
            found = convert_write._inventory_conflict_for_prepared(
                self._prepared(Path(tmp), dest)
            )
            self.assertEqual(found, dest)


class ManifestSnapshotTests(unittest.TestCase):
    def test_snapshots_are_copied_under_the_stats_lock(self) -> None:
        lock = threading.Lock()
        held: list[bool] = []

        def overlay(_manifest, _pending):
            held.append(lock.locked())
            return {}

        plan = SimpleNamespace(manifest=object())
        persister = SimpleNamespace(
            request_periodic_if_due=lambda _s: held.append(not lock.locked()),
            save_urgent=lambda _s: held.append(not lock.locked()),
        )
        checkpoint = convert_write.ManifestCheckpoint(plan, set(), persister=persister)
        ctx = SimpleNamespace(
            plan=plan,
            stats_lock=lock,
            stats=SimpleNamespace(conflicts=[]),
            checkpoint=checkpoint,
        )
        item = SimpleNamespace(
            dest_name="a.wav", source_path=Path("/a"), output_format="wav"
        )
        with patch.object(convert_write, "_overlay_tracks", overlay):
            convert_write._maybe_schedule_periodic(ctx, set())
            convert_write._urgent_persist_after_conflict(
                ctx, item, outcome_bucket="conflicts"
            )
        self.assertEqual(held, [True] * 4)


if __name__ == "__main__":
    unittest.main()
