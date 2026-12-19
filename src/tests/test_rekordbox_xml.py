#!/usr/bin/env python3
from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

_SRC = Path(__file__).resolve().parents[1]
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import rekordbox_xml as rx
from cli_error import CliError
from convert.format_policy import SUPPORTED_LOSSLESS_EXT


class LoadDjPlaylistsTests(unittest.TestCase):
    def test_permission_error_becomes_cli_error(self) -> None:
        path = Path("/tmp/unreadable.xml")
        with patch(
            "rekordbox_xml.ET.parse",
            side_effect=PermissionError("denied"),
        ):
            with self.assertRaises(CliError) as ctx:
                rx.load_dj_playlists(path)
        self.assertIn(str(path), str(ctx.exception))

    def test_file_not_found_becomes_cli_error(self) -> None:
        path = Path("/tmp/missing-collection.xml")
        with patch(
            "rekordbox_xml.ET.parse",
            side_effect=FileNotFoundError("no such file"),
        ):
            with self.assertRaises(CliError) as ctx:
                rx.load_dj_playlists(path)
        self.assertIn(str(path), str(ctx.exception))


class LocationTests(unittest.TestCase):
    def test_roundtrip_percent_encoding(self) -> None:
        path = Path("/Users/me/It's just a bad dream/07 - Bestial.flac")
        url = rx.encode_location(path)
        self.assertTrue(url.startswith("file://localhost/"))
        self.assertIn("It%27s", url)
        self.assertIn("%20", url)
        self.assertEqual(rx.decode_location(url), path)

    def test_decode_file_triple_slash(self) -> None:
        self.assertEqual(
            rx.decode_location("file:///Users/me/track.flac"),
            Path("/Users/me/track.flac"),
        )

    def test_invalid_url(self) -> None:
        self.assertIsNone(rx.decode_location("http://example.com/a.flac"))
        self.assertIsNone(rx.decode_location(""))
        self.assertIsNone(rx.decode_location("C:/not/a/url.flac"))


class PlaylistXmlHelperTests(unittest.TestCase):
    def test_discover_xml_candidates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            hit = cwd / "rekordbox.xml"
            hit.write_text("<DJ_PLAYLISTS/>", encoding="utf-8")
            (cwd / "other.txt").write_text("x", encoding="utf-8")
            found = rx.discover_xml_candidates(
                cwd,
                candidates=(Path("rekordbox.xml"), Path("missing.xml")),
            )
            self.assertEqual(found, [hit.resolve()])

    def test_discover_xml_candidates_skips_documents_when_not_accessible(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            documents = home / "Documents" / "rekordbox"
            documents.mkdir(parents=True)
            docs_xml = documents / "rekordbox.xml"
            docs_xml.write_text("<DJ_PLAYLISTS/>", encoding="utf-8")
            cwd = home / "cwd"
            cwd.mkdir()
            local = cwd / "rekordbox.xml"
            local.write_text("<DJ_PLAYLISTS/>", encoding="utf-8")
            found = rx.discover_xml_candidates(
                cwd,
                candidates=(
                    Path("rekordbox.xml"),
                    home / "Documents" / "rekordbox" / "rekordbox.xml",
                ),
                documents_accessible=False,
                home=home,
            )
            self.assertEqual(found, [local.resolve()])

    def test_discover_xml_candidates_includes_documents_when_accessible(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            documents = home / "Documents" / "rekordbox"
            documents.mkdir(parents=True)
            docs_xml = documents / "rekordbox.xml"
            docs_xml.write_text("<DJ_PLAYLISTS/>", encoding="utf-8")
            found = rx.discover_xml_candidates(
                home,
                candidates=(home / "Documents" / "rekordbox" / "rekordbox.xml",),
                documents_accessible=True,
                home=home,
            )
            self.assertEqual(found, [docs_xml.resolve()])

    def test_iter_playlists_nested_folders(self) -> None:
        xml = """\
<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS Version="1.0.0">
  <PRODUCT Name="rekordbox" Version="6.8.5" Company="AlphaTheta"/>
  <COLLECTION Entries="0"/>
  <PLAYLISTS>
    <NODE Type="0" Name="ROOT" Count="2">
      <NODE Name="Top" Type="1" KeyType="0" Entries="1">
        <TRACK Key="1"/>
      </NODE>
      <NODE Name="Intelligent playlists" Type="0" Count="1">
        <NODE Name="Nested" Type="1" KeyType="0" Entries="2">
          <TRACK Key="1"/><TRACK Key="2"/>
        </NODE>
      </NODE>
    </NODE>
  </PLAYLISTS>
</DJ_PLAYLISTS>
"""
        root = ET.fromstring(xml)
        entries = rx.iter_playlists(root)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0][0], "")
        self.assertEqual(entries[0][1], "Top")
        self.assertEqual(entries[1][0], "Intelligent playlists")
        self.assertEqual(entries[1][1], "Nested")
        self.assertEqual(rx.playlist_track_count(entries[1][2]), 2)

        nodes = rx.iter_playlist_nodes(root)
        self.assertEqual(
            [(kind, folder, name) for kind, folder, name, _node in nodes],
            [
                ("playlist", "", "Top"),
                ("folder", "", "Intelligent playlists"),
                ("playlist", "Intelligent playlists", "Nested"),
            ],
        )
        self.assertNotIn("ROOT", [name for _k, _f, name, _n in nodes])

    def test_playlist_preview_track_count_supported_and_missing_only(self) -> None:
        """Given FLAC, MP3, AAC, and a missing key: When preview-counting:
        Then only supported lossless + missing are counted."""
        xml = """\
<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS Version="1.0.0">
  <PRODUCT Name="rekordbox" Version="6.8.5" Company="AlphaTheta"/>
  <COLLECTION Entries="3">
    <TRACK TrackID="1" Name="Ok" Artist="A"
           Location="file://localhost/Users/me/music/Ok.flac" Kind="FLAC File"/>
    <TRACK TrackID="2" Name="Lossy" Artist="B"
           Location="file://localhost/Users/me/music/Lossy.mp3" Kind="MP3 File"/>
    <TRACK TrackID="3" Name="Aac" Artist="C"
           Location="file://localhost/Users/me/music/Aac.aac" Kind="AAC File"/>
  </COLLECTION>
  <PLAYLISTS>
    <NODE Type="0" Name="ROOT" Count="1">
      <NODE Name="Mixed" Type="1" KeyType="0" Entries="4">
        <TRACK Key="1"/><TRACK Key="2"/><TRACK Key="3"/><TRACK Key="999"/>
      </NODE>
    </NODE>
  </PLAYLISTS>
</DJ_PLAYLISTS>
"""
        root = ET.fromstring(xml)
        node = rx.iter_playlists(root)[0][2]
        by_id, by_location = rx.collection_indexes(root)
        self.assertEqual(
            rx.playlist_preview_track_count(
                node,
                by_id,
                by_location,
                supported_ext=SUPPORTED_LOSSLESS_EXT,
            ),
            2,
        )

    def test_iter_playlist_nodes_includes_empty_folders(self) -> None:
        xml = """\
<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS Version="1.0.0">
  <PRODUCT Name="rekordbox" Version="6.8.5" Company="AlphaTheta"/>
  <COLLECTION Entries="0"/>
  <PLAYLISTS>
    <NODE Type="0" Name="ROOT" Count="2">
      <NODE Name="Empty" Type="0" Count="0"/>
      <NODE Name="Has One" Type="1" KeyType="0" Entries="1">
        <TRACK Key="1"/>
      </NODE>
    </NODE>
  </PLAYLISTS>
</DJ_PLAYLISTS>
"""
        root = ET.fromstring(xml)
        nodes = rx.iter_playlist_nodes(root)
        self.assertEqual(
            [(kind, folder, name) for kind, folder, name, _node in nodes],
            [
                ("folder", "", "Empty"),
                ("playlist", "", "Has One"),
            ],
        )
        leaves = rx.iter_playlists(root)
        self.assertEqual([(f, n) for f, n, _ in leaves], [("", "Has One")])

    def test_unreferenced_collection_track_ids_skips_playlist_keys(self) -> None:
        """Given one collection TRACK with no playlist Key: When listing
        unreferenced ids: Then only that TrackID is returned."""
        xml = """\
<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS Version="1.0.0">
  <PRODUCT Name="rekordbox" Version="6.8.5" Company="AlphaTheta"/>
  <COLLECTION Entries="2">
    <TRACK TrackID="1" Name="Listed"/>
    <TRACK TrackID="2" Name="Orphan"/>
  </COLLECTION>
  <PLAYLISTS>
    <NODE Type="0" Name="ROOT" Count="1">
      <NODE Name="Set" Type="1" KeyType="0" Entries="1">
        <TRACK Key="1"/>
      </NODE>
    </NODE>
  </PLAYLISTS>
</DJ_PLAYLISTS>
"""
        root = ET.fromstring(xml)
        self.assertEqual(rx.unreferenced_collection_track_ids(root), ["2"])
        node = rx.unknown_playlist_node(["2"])
        self.assertEqual(node.get("Name"), rx.UNKNOWN_PLAYLIST_NAME)
        self.assertEqual([e.get("Key") for e in node.findall("TRACK")], ["2"])

    def test_resolve_playlist_disambiguates_same_leaf_name(self) -> None:
        xml = """\
<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS Version="1.0.0">
  <PRODUCT Name="rekordbox" Version="6.8.5" Company="AlphaTheta"/>
  <COLLECTION Entries="0"/>
  <PLAYLISTS>
    <NODE Type="0" Name="ROOT" Count="2">
      <NODE Name="Selections" Type="0" Count="1">
        <NODE Name="Night" Type="0" Count="1">
          <NODE Name="Darkprog" Type="1" KeyType="0" Entries="5"/>
        </NODE>
      </NODE>
      <NODE Name="Genres" Type="0" Count="1">
        <NODE Name="Psychedelic" Type="0" Count="1">
          <NODE Name="Progressive" Type="0" Count="1">
            <NODE Name="Darkprog" Type="1" KeyType="0" Entries="671"/>
          </NODE>
        </NODE>
      </NODE>
    </NODE>
  </PLAYLISTS>
</DJ_PLAYLISTS>
"""
        root = ET.fromstring(xml)
        found, errors = rx.resolve_playlist(root, "Darkprog")
        self.assertIsNone(found)
        self.assertEqual(len(errors), 1)
        self.assertIn("duplicate playlist name: Darkprog", errors[0])
        self.assertIn("Selections / Night / Darkprog", errors[0])
        self.assertIn("Genres / Psychedelic / Progressive / Darkprog", errors[0])

        found, errors = rx.resolve_playlist(
            root, "Darkprog", folder="Selections / Night"
        )
        self.assertEqual(errors, [])
        assert found is not None
        self.assertEqual(found[0], "Selections / Night")
        self.assertEqual(found[1], "Darkprog")
        self.assertEqual(found[2].get("Entries"), "5")

        found, errors = rx.resolve_playlist(
            root, "Genres / Psychedelic / Progressive / Darkprog"
        )
        self.assertEqual(errors, [])
        assert found is not None
        self.assertEqual(found[2].get("Entries"), "671")

    def test_parse_selection_single_and_multi(self) -> None:
        entries = [
            ("", "A", ET.Element("NODE")),
            ("f", "B", ET.Element("NODE")),
            ("f", "C", ET.Element("NODE")),
        ]
        chosen, errors = rx.parse_playlist_selection("1", entries)
        self.assertEqual(errors, [])
        self.assertEqual([n for _f, n, _e in chosen], ["A"])
        chosen, errors = rx.parse_playlist_selection("1,3", entries)
        self.assertEqual(errors, [])
        self.assertEqual([n for _f, n, _e in chosen], ["A", "C"])
        chosen, errors = rx.parse_playlist_selection("all", entries)
        self.assertEqual(errors, [])
        self.assertEqual(len(chosen), 3)

    def test_parse_selection_rejects_duplicate_names(self) -> None:
        entries = [
            ("one", "Same", ET.Element("NODE")),
            ("two", "Same", ET.Element("NODE")),
            ("", "Other", ET.Element("NODE")),
        ]
        chosen, errors = rx.parse_playlist_selection("1,2", entries)
        self.assertEqual(chosen, [])
        self.assertTrue(any("same name" in e for e in errors))
        chosen, errors = rx.parse_playlist_selection("all", entries)
        self.assertEqual(chosen, [])
        self.assertTrue(any("same name" in e for e in errors))

    def test_parse_selection_out_of_range(self) -> None:
        entries = [("", "A", ET.Element("NODE"))]
        _, errors = rx.parse_playlist_selection("2", entries)
        self.assertTrue(any("out of range" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
