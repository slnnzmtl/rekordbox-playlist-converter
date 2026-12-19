#!/usr/bin/env python3
from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import json
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1]
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import converter_manifest as cm


class ManifestValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.wav_dir = Path(self.tmp.name) / "lib"
        self.wav_dir.mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_load_rejects_duplicate_dest_ownership(self) -> None:
        """Given two sources claiming the same dest after collision_key: When
        validate: Then duplicate ownership is rejected."""
        data = {
            "version": 2,
            "layout": "format-flat",
            "tracks": {
                "/a": {"wav": {"dest": "WAV/Same - Intro.wav"}},
                "/b": {"wav": {"dest": "WAV/same - intro.wav"}},
            },
        }
        errors = cm.validate_manifest_data(data, self.wav_dir)
        self.assertTrue(any("duplicate dest ownership" in e for e in errors))

    def test_validate_rejects_bad_version_and_layout(self) -> None:
        """Given wrong version or layout: When validate: Then each is reported."""
        bad_version = {
            "version": 3,
            "layout": "format-flat",
            "tracks": {},
        }
        bad_layout = {
            "version": 2,
            "layout": "nested",
            "tracks": {},
        }
        missing_layout = {
            "version": 2,
            "tracks": {},
        }
        v_errs = cm.validate_manifest_data(bad_version, self.wav_dir)
        self.assertTrue(any("version" in e for e in v_errs))
        l_errs = cm.validate_manifest_data(bad_layout, self.wav_dir)
        self.assertTrue(any("layout" in e for e in l_errs))
        m_errs = cm.validate_manifest_data(missing_layout, self.wav_dir)
        self.assertTrue(any("layout" in e for e in m_errs))

    def test_validate_rejects_non_format_flat_dests(self) -> None:
        """Given dests that are not exactly WAV/<file>.wav or AIFF/<file>.aiff:
        When validate: Then each shape is rejected."""
        cases = [
            ("/abs/WAV/Track.wav", "wav"),
            ("WAV\\Track.wav", "wav"),
            ("./WAV/Track.wav", "wav"),
            ("WAV/../Track.wav", "wav"),
            ("WAV/nested/Track.wav", "wav"),
            ("Other/Track.wav", "wav"),
            ("WAV/Track.aiff", "wav"),
            ("AIFF/Track.wav", "aiff"),
            ("WAV/Track.wav", "aiff"),
            ("AIFF/nested/Track.aiff", "aiff"),
        ]
        for dest, fmt in cases:
            with self.subTest(dest=dest, fmt=fmt):
                data = {
                    "version": 2,
                    "layout": "format-flat",
                    "tracks": {"/src": {fmt: {"dest": dest}}},
                }
                errors = cm.validate_manifest_data(data, self.wav_dir)
                self.assertTrue(errors, f"expected errors for {dest!r}/{fmt}")

    def test_set_dest_keeps_existing_freshness_fields(self) -> None:
        """Given a complete record via put_assignment: When set_dest: Then dest
        updates and state, source, metadata, output, and recipe stay."""
        m = cm.empty_manifest()
        record = {
            "dest": "WAV/Artist - Track.wav",
            "state": "complete",
            "source": {"size": 10, "mtime_ns": 1, "hash": None},
            "metadata": {"signature": "sha256:" + ("ab" * 32)},
            "output": {"size": 20, "mtime_ns": 2, "hash": None},
            "recipe": {
                "format": "wav",
                "bit_depth": 24,
                "sample_rate": 48000,
                "channels": 2,
                "revision": 1,
            },
        }
        m.put_assignment("/music/a.flac", "wav", deepcopy(record))
        m.set_dest("/music/a.flac", "wav", "WAV/Artist - Track.wav")
        kept = m.tracks["/music/a.flac"]["wav"]
        self.assertEqual(kept["dest"], "WAV/Artist - Track.wav")
        self.assertEqual(kept["state"], "complete")
        self.assertEqual(kept["source"], record["source"])
        self.assertEqual(kept["metadata"], record["metadata"])
        self.assertEqual(kept["output"], record["output"])
        self.assertEqual(kept["recipe"], record["recipe"])

    def test_save_manifest_uses_hidden_name(self) -> None:
        """Given a valid assignment: When save: Then hidden MANIFEST_NAME is
        written atomically with layout, version, and dest."""
        m = cm.empty_manifest()
        m.set_dest("/music/a.flac", "wav", "WAV/Artist - Track.wav")
        cm.save_manifest(m, self.wav_dir)
        path = self.wav_dir / cm.MANIFEST_NAME
        self.assertEqual(cm.MANIFEST_NAME, ".rekordbox-converter-manifest.json")
        self.assertTrue(path.is_file())
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["layout"], "format-flat")
        self.assertEqual(data["version"], 2)
        self.assertEqual(
            data["tracks"]["/music/a.flac"]["wav"]["dest"],
            "WAV/Artist - Track.wav",
        )
        self.assertEqual(cm.validate_manifest_data(data, self.wav_dir), [])

    def test_load_preserves_optional_freshness_fields(self) -> None:
        """Given a v2 record with dest plus freshness objects: When load: Then
        state, source, metadata, output, and recipe are kept."""
        record = {
            "dest": "WAV/Artist - Track.wav",
            "state": "complete",
            "source": {"size": 10, "mtime_ns": 1, "hash": None},
            "metadata": {
                "signature": "sha256:" + ("ab" * 32),
            },
            "output": {"size": 20, "mtime_ns": 2, "hash": None},
            "recipe": {
                "format": "wav",
                "bit_depth": 24,
                "sample_rate": 48000,
                "channels": 2,
                "revision": 1,
            },
        }
        payload = {
            "version": 2,
            "layout": "format-flat",
            "tracks": {"/music/a.flac": {"wav": record}},
        }
        (self.wav_dir / cm.MANIFEST_NAME).write_text(
            json.dumps(payload), encoding="utf-8"
        )
        loaded = cm.load_manifest(self.wav_dir)
        self.assertEqual(loaded.tracks["/music/a.flac"]["wav"], record)

    def test_save_round_trip_is_deterministic(self) -> None:
        """Given a complete v2 assignment: When save then load: Then JSON is
        sorted and the record is unchanged."""
        record = {
            "dest": "WAV/Artist - Track.wav",
            "state": "complete",
            "source": {"size": 10, "mtime_ns": 1, "hash": None},
            "metadata": {"signature": "sha256:" + ("ab" * 32)},
            "output": {"size": 20, "mtime_ns": 2, "hash": None},
            "recipe": {
                "format": "wav",
                "bit_depth": 24,
                "sample_rate": 48000,
                "channels": 2,
                "revision": 1,
            },
        }
        m = cm.empty_manifest()
        m.tracks["/music/a.flac"] = {"wav": record}
        cm.save_manifest(m, self.wav_dir)
        path = self.wav_dir / cm.MANIFEST_NAME
        text = path.read_text(encoding="utf-8")
        canonical = (
            json.dumps(m.to_dict(), indent=2, ensure_ascii=False, sort_keys=True)
            + "\n"
        )
        self.assertEqual(text, canonical)
        self.assertEqual(
            cm.load_manifest(self.wav_dir).tracks["/music/a.flac"]["wav"],
            record,
        )

    def test_validate_rejects_unknown_keys(self) -> None:
        """Given extra keys on the record or nested freshness objects: When
        validate: Then unknown fields are reported."""
        base = {
            "dest": "WAV/Artist - Track.wav",
            "state": "complete",
            "source": {"size": 10, "mtime_ns": 1, "hash": None},
            "metadata": {"signature": "sha256:" + ("ab" * 32)},
            "output": {"size": 20, "mtime_ns": 2, "hash": None},
            "recipe": {
                "format": "wav",
                "bit_depth": 24,
                "sample_rate": 48000,
                "channels": 2,
                "revision": 1,
            },
        }
        cases = [
            ({**base, "playlist": "Night"}, "playlist"),
            ({**base, "source": {**base["source"], "path": "/x"}}, "path"),
            ({**base, "recipe": {**base["recipe"], "passthrough": False}}, "passthrough"),
        ]
        for record, needle in cases:
            with self.subTest(needle=needle):
                data = {
                    "version": 2,
                    "layout": "format-flat",
                    "tracks": {"/music/a.flac": {"wav": record}},
                }
                errors = cm.validate_manifest_data(data, self.wav_dir)
                self.assertTrue(
                    any(needle in e for e in errors),
                    f"expected {needle!r} in {errors}",
                )

    def test_validate_rejects_malformed_hashes(self) -> None:
        """Given source or output hash that is not sha256: plus 64 hex: When
        validate: Then the hash is rejected; null and omitted hashes pass."""
        dest = "WAV/Artist - Track.wav"
        ok_none = {
            "dest": dest,
            "source": {"size": 1, "mtime_ns": 1, "hash": None},
        }
        ok_omitted = {
            "dest": dest,
            "source": {"size": 1, "mtime_ns": 1},
        }
        ok_sha = {
            "dest": dest,
            "source": {
                "size": 1,
                "mtime_ns": 1,
                "hash": "sha256:" + ("ab" * 32),
            },
        }
        for record in (ok_none, ok_omitted, ok_sha):
            data = {
                "version": 2,
                "layout": "format-flat",
                "tracks": {"/s": {"wav": record}},
            }
            self.assertEqual(cm.validate_manifest_data(data, self.wav_dir), [])
        bad_hashes = [
            "sha256:abcd",
            "sha256:" + ("zz" * 32),
            "md5:" + ("ab" * 32),
            "ab" * 32,
            12,
        ]
        for bad in bad_hashes:
            with self.subTest(hash=bad):
                record = {
                    "dest": dest,
                    "output": {"size": 1, "mtime_ns": 1, "hash": bad},
                }
                data = {
                    "version": 2,
                    "layout": "format-flat",
                    "tracks": {"/s": {"wav": record}},
                }
                errors = cm.validate_manifest_data(data, self.wav_dir)
                self.assertTrue(any("hash" in e for e in errors), errors)

    def test_validate_rejects_bad_freshness_types(self) -> None:
        """Given malformed state, stats, or recipe values: When validate: Then
        each bad type is reported."""
        dest = "WAV/Artist - Track.wav"
        cases = [
            ({"dest": dest, "state": "done"}, "state"),
            ({"dest": dest, "source": {"size": "10", "mtime_ns": 1}}, "size"),
            ({"dest": dest, "source": {"size": 10, "mtime_ns": 1.5}}, "mtime"),
            (
                {
                    "dest": dest,
                    "recipe": {
                        "format": "mp3",
                        "bit_depth": 24,
                        "sample_rate": 48000,
                        "channels": 2,
                        "revision": 1,
                    },
                },
                "format",
            ),
            (
                {
                    "dest": dest,
                    "recipe": {
                        "format": "wav",
                        "bit_depth": 32,
                        "sample_rate": 48000,
                        "channels": 2,
                        "revision": 1,
                    },
                },
                "bit_depth",
            ),
        ]
        for record, needle in cases:
            with self.subTest(needle=needle):
                data = {
                    "version": 2,
                    "layout": "format-flat",
                    "tracks": {"/s": {"wav": record}},
                }
                errors = cm.validate_manifest_data(data, self.wav_dir)
                self.assertTrue(
                    any(needle in e for e in errors),
                    f"expected {needle!r} in {errors}",
                )

    def test_validate_rejects_recipe_format_mismatching_assignment(self) -> None:
        """Given a wav assignment whose recipe.format is aiff: When validate:
        Then the contradictory recipe is rejected."""
        data = {
            "version": 2,
            "layout": "format-flat",
            "tracks": {
                "/music/a.flac": {
                    "wav": {
                        "dest": "WAV/Artist - Track.wav",
                        "recipe": {"format": "aiff"},
                    }
                }
            },
        }
        errors = cm.validate_manifest_data(data, self.wav_dir)
        self.assertTrue(
            any("recipe format" in e and "wav" in e for e in errors),
            errors,
        )

    def test_validate_rejects_unknown_root_keys(self) -> None:
        """Given extra root fields: When validate: Then unknown root keys are
        rejected."""
        data = {
            "version": 2,
            "layout": "format-flat",
            "tracks": {},
            "extra": True,
        }
        errors = cm.validate_manifest_data(data, self.wav_dir)
        self.assertTrue(any("unknown root" in e for e in errors), errors)

    def test_validate_rejects_malformed_metadata_signature(self) -> None:
        """Given metadata.signature that is not sha256: plus 64 hex: When
        validate: Then the signature is rejected."""
        dest = "WAV/Artist - Track.wav"
        for bad in ("123", "sha256:abcd", "md5:" + ("ab" * 32), 12, None):
            with self.subTest(signature=bad):
                record: dict = {
                    "dest": dest,
                    "metadata": {"signature": bad},
                }
                data = {
                    "version": 2,
                    "layout": "format-flat",
                    "tracks": {"/s": {"wav": record}},
                }
                errors = cm.validate_manifest_data(data, self.wav_dir)
                self.assertTrue(
                    any("signature" in e for e in errors),
                    errors,
                )
        ok = {
            "version": 2,
            "layout": "format-flat",
            "tracks": {
                "/s": {
                    "wav": {
                        "dest": dest,
                        "metadata": {"signature": "sha256:" + ("ab" * 32)},
                    }
                }
            },
        }
        self.assertEqual(cm.validate_manifest_data(ok, self.wav_dir), [])


class ManifestOwnerIndexTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.wav_dir = Path(self.tmp.name) / "lib"
        self.wav_dir.mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_set_dest_indexes_owner_for_dest(self) -> None:
        """Given empty manifest: When set_dest: Then owner_for_dest returns
        (source_key, output_format)."""
        m = cm.empty_manifest()
        m.set_dest("/music/a.flac", "wav", "WAV/Artist - Track.wav")
        self.assertEqual(
            m.owner_for_dest("WAV/Artist - Track.wav"),
            ("/music/a.flac", "wav"),
        )

    def test_put_assignment_indexes_owner_for_dest(self) -> None:
        """Given empty manifest: When put_assignment: Then owner_for_dest
        returns (source_key, output_format)."""
        m = cm.empty_manifest()
        record = {"dest": "WAV/Artist - Track.wav", "state": "complete"}
        m.put_assignment("/music/a.flac", "wav", record)
        self.assertEqual(
            m.owner_for_dest("WAV/Artist - Track.wav"),
            ("/music/a.flac", "wav"),
        )
        self.assertEqual(m.tracks["/music/a.flac"]["wav"], record)

    def test_set_dest_moves_ownership_off_old_collision_key(self) -> None:
        """Given an indexed dest: When set_dest changes dest: Then the old
        collision_key has no owner and the new dest is indexed."""
        m = cm.empty_manifest()
        m.set_dest("/music/a.flac", "wav", "WAV/Artist - Track.wav")
        m.set_dest("/music/a.flac", "wav", "WAV/Artist - Renamed.wav")
        self.assertIsNone(m.owner_for_dest("WAV/Artist - Track.wav"))
        self.assertEqual(
            m.owner_for_dest("WAV/Artist - Renamed.wav"),
            ("/music/a.flac", "wav"),
        )

    def test_put_assignment_refuses_duplicate_dest_without_mutating_owner(
        self,
    ) -> None:
        """Given dest owned by A: When B put_assignment claims the same
        collision_key: Then ManifestError and A's assignment is unchanged."""
        m = cm.empty_manifest()
        owner_record = {"dest": "WAV/Same - Intro.wav", "state": "complete"}
        m.put_assignment("/a", "wav", owner_record)
        before = deepcopy(m.tracks["/a"]["wav"])
        with self.assertRaises(cm.ManifestError):
            m.put_assignment(
                "/b",
                "wav",
                {"dest": "WAV/same - intro.wav", "state": "incomplete"},
            )
        self.assertEqual(m.tracks["/a"]["wav"], before)
        self.assertEqual(m.owner_for_dest("WAV/Same - Intro.wav"), ("/a", "wav"))
        self.assertNotIn("/b", m.tracks)

    def test_remove_assignment_clears_ownership(self) -> None:
        """Given an indexed assignment: When remove_assignment: Then
        owner_for_dest returns None."""
        m = cm.empty_manifest()
        m.put_assignment(
            "/music/a.flac",
            "wav",
            {"dest": "WAV/Artist - Track.wav"},
        )
        m.remove_assignment("/music/a.flac", "wav")
        self.assertIsNone(m.owner_for_dest("WAV/Artist - Track.wav"))
        self.assertNotIn("wav", m.tracks.get("/music/a.flac", {}))

    def test_owner_index_stays_correct_after_replace_and_remove(self) -> None:
        """Given two owners: When one replaces dest then the other is removed:
        Then lookups match the remaining live assignment only."""
        m = cm.empty_manifest()
        m.put_assignment("/a", "wav", {"dest": "WAV/One.wav"})
        m.put_assignment("/b", "aiff", {"dest": "AIFF/Two.aiff"})
        m.set_dest("/a", "wav", "WAV/One-Renamed.wav")
        m.remove_assignment("/b", "aiff")
        self.assertIsNone(m.owner_for_dest("WAV/One.wav"))
        self.assertEqual(m.owner_for_dest("WAV/One-Renamed.wav"), ("/a", "wav"))
        self.assertIsNone(m.owner_for_dest("AIFF/Two.aiff"))

    def test_save_manifest_tracks_writes_same_canonical_json(self) -> None:
        """Given a plain tracks dict: When save_manifest_tracks: Then the
        written JSON matches save_manifest for the same assignments."""
        live = cm.empty_manifest()
        live.put_assignment(
            "/music/a.flac",
            "wav",
            {
                "dest": "WAV/Artist - Track.wav",
                "state": "complete",
                "source": {"size": 10, "mtime_ns": 1, "hash": None},
            },
        )
        via_manifest = self.wav_dir / "via-manifest"
        via_tracks = self.wav_dir / "via-tracks"
        via_manifest.mkdir()
        via_tracks.mkdir()
        cm.save_manifest(live, via_manifest)
        cm.save_manifest_tracks(deepcopy(live.tracks), via_tracks)
        expected = (via_manifest / cm.MANIFEST_NAME).read_text(encoding="utf-8")
        actual = (via_tracks / cm.MANIFEST_NAME).read_text(encoding="utf-8")
        self.assertEqual(actual, expected)
        data = json.loads(actual)
        self.assertEqual(data["version"], 2)
        self.assertEqual(data["layout"], "format-flat")
        self.assertEqual(
            data["tracks"]["/music/a.flac"]["wav"]["dest"],
            "WAV/Artist - Track.wav",
        )

    def test_save_manifest_tracks_works_without_converter_manifest(self) -> None:
        """Given only a deepcopy of tracks: When save_manifest_tracks: Then
        snapshot serialization succeeds without constructing ConverterManifest."""
        tracks = {
            "/music/a.flac": {
                "wav": {"dest": "WAV/Artist - Track.wav", "state": "complete"}
            }
        }
        cm.save_manifest_tracks(deepcopy(tracks), self.wav_dir)
        data = json.loads(
            (self.wav_dir / cm.MANIFEST_NAME).read_text(encoding="utf-8")
        )
        self.assertEqual(data["version"], 2)
        self.assertEqual(data["layout"], "format-flat")
        self.assertEqual(
            data["tracks"]["/music/a.flac"]["wav"]["dest"],
            "WAV/Artist - Track.wav",
        )


class LibraryFolderValidationTests(unittest.TestCase):
    def test_empty_or_missing_dir_is_ok(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            existing = Path(tmp) / "lib"
            existing.mkdir()
            self.assertIsNone(cm.validate_library_folder(existing))
            self.assertIsNone(cm.validate_library_folder(Path(tmp) / "new-lib"))

    def test_unrelated_nested_audio_is_not_legacy_library(self) -> None:
        """Given a Documents-like folder with nested Music audio but no
        converter layout: When validate: Then the folder is usable."""
        with tempfile.TemporaryDirectory() as tmp:
            documents = Path(tmp) / "Documents"
            music = documents / "Music"
            music.mkdir(parents=True)
            (music / "song.wav").write_bytes(b"RIFF")
            self.assertFalse((documents / cm.MANIFEST_NAME).exists())
            self.assertFalse((documents / "rekordbox-import.xml").exists())
            self.assertFalse((documents / "WAV").exists())
            self.assertFalse((documents / "AIFF").exists())
            self.assertIsNone(cm.validate_library_folder(documents))

    def test_legacy_audio_without_manifest_is_refused(self) -> None:
        """Given WAV/AIFF audio and no hidden manifest: When validate: Then
        refuse."""
        with tempfile.TemporaryDirectory() as tmp:
            wav_dir = Path(tmp) / "lib"
            for folder, name in (
                ("WAV", "Artist - One.wav"),
                ("AIFF", "Artist - Two.aiff"),
            ):
                dest = wav_dir / folder
                dest.mkdir(parents=True)
                (dest / name).write_bytes(b"RIFF")
            self.assertFalse((wav_dir / cm.MANIFEST_NAME).exists())
            err = cm.validate_library_folder(wav_dir)
            self.assertIsNotNone(err)
            self.assertIn("new empty output folder", err.lower())

    def test_legacy_import_xml_without_manifest_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wav_dir = Path(tmp) / "lib"
            wav_dir.mkdir()
            (wav_dir / "rekordbox-import.xml").write_text(
                "<DJ_PLAYLISTS/>", encoding="utf-8"
            )
            err = cm.validate_library_folder(wav_dir)
            self.assertIsNotNone(err)
            self.assertIn("new empty output folder", err.lower())

    def test_valid_manifest_allows_existing_audio(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wav_dir = Path(tmp) / "lib"
            dest = wav_dir / "WAV"
            dest.mkdir(parents=True)
            (dest / "Artist - Name.wav").write_bytes(b"RIFF")
            (wav_dir / cm.MANIFEST_NAME).write_text(
                json.dumps(
                    {
                        "version": 2,
                        "layout": "format-flat",
                        "tracks": {
                            "/music/a.flac": {
                                "wav": {"dest": "WAV/Artist - Name.wav"}
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            self.assertIsNone(cm.validate_library_folder(wav_dir))

    def test_invalid_manifest_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wav_dir = Path(tmp) / "lib"
            wav_dir.mkdir()
            (wav_dir / cm.MANIFEST_NAME).write_text("{bad", encoding="utf-8")
            err = cm.validate_library_folder(wav_dir)
            self.assertIsNotNone(err)
            self.assertIn("manifest", err.lower())

    def test_v1_manifest_is_refused_with_delete_or_new_folder(self) -> None:
        """Given an unreleased v1 manifest: When validate: Then refuse with
        instructions to remove or recreate the whole output library, or choose
        a new empty folder — not only delete the JSON."""
        with tempfile.TemporaryDirectory() as tmp:
            wav_dir = Path(tmp) / "lib"
            wav_dir.mkdir()
            (wav_dir / cm.MANIFEST_NAME).write_text(
                json.dumps(
                    {
                        "version": 1,
                        "layout": "format-flat",
                        "tracks": {},
                    }
                ),
                encoding="utf-8",
            )
            err = cm.validate_library_folder(wav_dir)
            self.assertIsNotNone(err)
            assert err is not None
            lowered = err.lower()
            self.assertIn("version 1", lowered)
            self.assertIn("whole", lowered)
            self.assertIn("new empty", lowered)
            self.assertNotIn(f"delete {cm.MANIFEST_NAME.lower()}", lowered)

    def test_unknown_and_future_versions_are_refused(self) -> None:
        """Given version 0 or 3: When validate: Then each is an unsupported
        version error naming the found version."""
        with tempfile.TemporaryDirectory() as tmp:
            wav_dir = Path(tmp) / "lib"
            wav_dir.mkdir()
            for version in (0, 3):
                with self.subTest(version=version):
                    data = {
                        "version": version,
                        "layout": "format-flat",
                        "tracks": {},
                    }
                    errors = cm.validate_manifest_data(data, wav_dir)
                    joined = " ".join(errors)
                    self.assertIn("version", joined)
                    self.assertIn(repr(version), joined)


if __name__ == "__main__":
    unittest.main()
