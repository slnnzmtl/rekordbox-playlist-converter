"""Removing playlists and tracks from the converted library."""

from __future__ import annotations

from ui.part import Part


class Manage(Part):
    active = False
    dirty = False  # there are changes that Save would write
