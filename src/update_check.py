#!/usr/bin/env python3
"""Check GitHub Releases for application updates."""

from __future__ import annotations

import json
import re
import urllib.request
from dataclasses import dataclass
from enum import Enum
from typing import Any

GITHUB_OWNER = "slnnzmtl"
GITHUB_REPO = "rekordbox-playlist-converter"
LATEST_RELEASE_URL = (
    f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"
)


RELEASES_PAGE_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases"


@dataclass(frozen=True)
class ReleaseInfo:
    version: str
    tag_name: str
    html_url: str
    release_notes: str = ""


class UpdateCheckKind(str, Enum):
    UPDATE_AVAILABLE = "update_available"
    UP_TO_DATE = "up_to_date"
    ERROR = "error"


@dataclass(frozen=True)
class UpdateCheckResult:
    kind: UpdateCheckKind
    release: ReleaseInfo | None = None
    message: str = ""

    @classmethod
    def update_available(cls, release: ReleaseInfo) -> UpdateCheckResult:
        return cls(kind=UpdateCheckKind.UPDATE_AVAILABLE, release=release)

    @classmethod
    def up_to_date(cls) -> UpdateCheckResult:
        return cls(kind=UpdateCheckKind.UP_TO_DATE)

    @classmethod
    def error(cls, message: str) -> UpdateCheckResult:
        return cls(kind=UpdateCheckKind.ERROR, message=message)

    @property
    def is_update_available(self) -> bool:
        return self.kind == UpdateCheckKind.UPDATE_AVAILABLE

    @property
    def is_up_to_date(self) -> bool:
        return self.kind == UpdateCheckKind.UP_TO_DATE

    @property
    def is_error(self) -> bool:
        return self.kind == UpdateCheckKind.ERROR


def _first_paragraph(body: str) -> str:
    text = body.strip()
    if not text:
        return ""
    return text.split("\n\n", 1)[0].strip()


def fetch_latest_release(timeout: float = 10.0) -> ReleaseInfo:
    request = urllib.request.Request(
        LATEST_RELEASE_URL,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "rekordbox-playlist-converter"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload: dict[str, Any] = json.loads(response.read().decode())
    if payload.get("draft") or payload.get("prerelease"):
        raise ValueError("Latest release is draft or prerelease")
    tag_name = str(payload["tag_name"])
    html_url = str(payload.get("html_url") or "")
    if not html_url.startswith(RELEASES_PAGE_URL + "/"):
        html_url = RELEASES_PAGE_URL  # only ever open this project's releases
    return ReleaseInfo(
        version=_normalize_version(tag_name),
        tag_name=tag_name,
        html_url=html_url,
        release_notes=_first_paragraph(str(payload.get("body") or "")),
    )


def _normalize_version(version: str) -> str:
    version = version.strip()
    if version.startswith("v") or version.startswith("V"):
        version = version[1:]
    return version


def _version_key(version: str) -> tuple[tuple[int, ...], tuple]:
    """Sortable key: 2.1-beta.2 < 2.1-beta.10 < 2.1rc1 < 2.1 == 2.1.0."""
    text = _normalize_version(version).split("+", 1)[0]
    found = re.match(r"\d+(?:\.\d+)*", text)
    number = found.group() if found else ""
    numbers = [int(part) for part in number.split(".") if part]
    while numbers and numbers[-1] == 0:
        numbers.pop()
    words = re.findall(r"\d+|[a-z]+", text[len(number) :].lower())
    if not words:
        return tuple(numbers), (1,)  # a release beats its own prereleases
    return tuple(numbers), (
        0,
        *((0, int(w), "") if w.isdigit() else (1, 0, w) for w in words),
    )


def is_newer(current: str, latest: str) -> bool:
    """Return True when latest is a newer semver than current."""
    return _version_key(latest) > _version_key(current)


def check_for_update(current_version: str, timeout: float = 10.0) -> UpdateCheckResult:
    try:
        release = fetch_latest_release(timeout=timeout)
    except Exception as exc:  # noqa: BLE001 — surface as user-facing error on manual check
        return UpdateCheckResult.error(str(exc))
    if is_newer(current_version, release.version):
        return UpdateCheckResult.update_available(release)
    return UpdateCheckResult.up_to_date()
