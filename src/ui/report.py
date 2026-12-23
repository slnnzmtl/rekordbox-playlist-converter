"""The dialog "done": what a conversion did, and what is left to do.

props of the dialog "done" (its title is the headline):
  good      a tick, or else a warning sign
  sub       line under the headline, in the tone subTone
  problems  [Problem], what needs attention
  lines     messages of a run that broke off, instead of problems
  note      sentence under the problems, or ""
  steps     show how to import the result into Rekordbox
  importStep  the last of those steps: which playlists to drag
  noSteps   why there is nothing to import, when steps is false; or ""
  importFile  name of the import file
  canReveal
Answers: "copy", "reveal", "guide", and "done" or "cancel".
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypedDict

from convert.models import (
    ConvertStats,
    ItemResult,
    PreparedConversion,
    conversion_report_title,
)
from convert.preview import short_reason
from ui.preview import Tracks, missing_paths
from ui.text import count, tidy

AGAIN = "When you convert again, only the tracks that are not done yet are processed."
LOST_TRACK = (
    "A playlist has a line “(missing track)”: its track is not in the XML file. "
    "Untick that line, or export the collection from Rekordbox again."
)


class Problem(TypedDict):
    track: str  # or the name of a playlist
    path: str  # tooltip
    problem: str  # "Missing"
    what: str  # what to do
    detail: str  # the message of the program, or ""


@dataclass(frozen=True)
class Report:
    verdict: str  # of conversion_report_title()
    trouble: bool  # something went wrong that the preview did not show
    title: str
    done: int  # tracks that are converted now, also by an earlier run
    total: int
    props: dict[str, Any]


def _failure(result: ItemResult) -> str:
    """What to do about a track that failed."""
    error = (result.error or "").lower()
    if "no space left" in error or "disk full" in error:
        return "The disk is full. Free up space, then convert again."
    if error.startswith("too long"):
        return "Too long for one file. Choose a lower quality, or split the track."
    if "unsupported format" in error:
        return "This format cannot be converted. Use FLAC, WAV, AIFF or Apple Lossless."
    if "invalid rekordbox file url" in error:
        return "Rekordbox has no usable path for it. Relocate it there, then export again."
    if result.action == "keep_modified":
        return "Your version is not a readable audio file. Convert again and choose “Overwrite”."
    if "permission denied" in error or "read-only" in error:
        return "The app may not read or write this file. Check its permissions."
    if result.action == "unreadable_source" or "not a readable audio" in error:
        return "The file could not be read. It may be damaged."
    return "It could not be converted. Check that the file plays, then convert again."


def _problem(result: ItemResult, tracks: Tracks) -> Problem | None:
    detail = ""
    if result.outcome == "failed":
        problem, what = "Failed", _failure(result)
        detail = short_reason(result.error or "", result.source)
    elif result.outcome == "conflict":
        problem = "Changed"
        what = "The converted file was changed meanwhile, so it was left alone. Convert again to choose."
    elif result.outcome == "state_changed":
        problem, what = "Changed", "The file changed after the preview. Convert again."
    else:
        return None
    path = tidy(result.source)
    if result.playlists:
        path += "\nin " + ", ".join(result.playlists)
    return {
        "track": tracks.name(result.source), "path": path,
        "problem": problem, "what": what, "detail": detail,
    }


def _problems(
    prepared: PreparedConversion, stats: ConvertStats, tracks: Tracks
) -> list[Problem]:
    found: list[Problem] = [
        {
            "track": tracks.name(path), "path": tidy(path), "problem": "Missing",
            "what": "The source file was not found. Reconnect the drive or fix the path in "
                    "Rekordbox, then export again.",
            "detail": "",
        }
        for path in missing_paths(prepared.plans)
    ]
    results = [_problem(result, tracks) for result in stats.item_results]
    found += sorted(
        (row for row in results if row is not None),
        key=lambda row: (row["problem"] != "Failed", row["track"].casefold()),
    )
    return found


def _unwritten_playlists(prepared: PreparedConversion, stats: ConvertStats) -> list[str]:
    return [
        plan.wav_playlist_name
        for plan, result in zip(prepared.plans, stats.playlist_results)
        if not result.fully_synced
    ]


def _playlist_problem(name: str) -> Problem:
    return {
        "track": name, "path": name, "problem": "Not updated",
        "what": "None of its tracks converted, so the import file has no new version of "
                "this playlist.",
        "detail": "",
    }


def _import_step(prepared: PreparedConversion, unwritten: list[str]) -> str:
    """Only playlists that were written may be imported."""
    names = [plan.wav_playlist_name for plan in prepared.plans]
    safe = [name for name in names if name not in unwritten]
    where = "from the rekordbox xml pane into Playlists. Do not use File → Import."
    if not safe:
        return ""
    if unwritten:
        return f"Drag only {', '.join(f'“{name}”' for name in safe)} {where}"
    suffix = "[AIFF]" if prepared.plans[0].output_format == "aiff" else "[WAV]"
    return f"Drag the {suffix} {'playlist' if len(safe) == 1 else 'playlists'} {where}"


def _done_title(converted: int, updated: int) -> str:
    if converted:
        return f"{count(converted, 'track')} converted"
    if updated:
        return f"{count(updated, 'track')} updated"
    return "Everything was converted already"


def finish_report(
    prepared: PreparedConversion, stats: ConvertStats, tracks: Tracks, *, cancelled: bool
) -> Report:
    """A run that came to its end, or was cancelled."""
    problems = _problems(prepared, stats, tracks)
    missing = sum(1 for row in problems if row["problem"] == "Missing")
    unwritten = _unwritten_playlists(prepared, stats)
    verdict = conversion_report_title(stats, cancelled=cancelled, missing=missing)

    kinds: Counter[str] = Counter()
    for result in stats.item_results:
        if result.outcome == "succeeded":
            if result.action == "update_metadata":
                kinds["updated"] += 1
            else:
                kinds["converted" if result.write else "same"] += 1
    done = sum(kinds.values())
    total = len(stats.item_results) + missing
    attention = len(problems)
    if not cancelled:
        # After Cancel it is no surprise that a playlist is not there yet.
        problems += [_playlist_problem(name) for name in unwritten]

    sub, tone, note = f"Saved to {tidy(prepared.library_dir)}", "soft", ""
    if verdict == "Done":
        title = _done_title(kinds["converted"], kinds["updated"])
        others = []
        if kinds["converted"] and kinds["updated"]:
            others.append(f"{count(kinds['updated'], 'track')} updated")
        if kinds["same"] and (kinds["converted"] or kinds["updated"]):
            others.append(f"{kinds['same']:,} already converted")
        if others:
            sub = f"{', '.join(others)}. {sub}"
    else:
        tone = "warn"
        if attention:
            needs = "needs" if attention == 1 else "need"
            sub = f"{count(attention, 'track')} {needs} attention"
        elif unwritten and not cancelled:
            needs = "needs" if len(unwritten) == 1 else "need"
            sub = f"{count(len(unwritten), 'playlist')} {needs} attention"
        if verdict == "Cancelled":
            title = "Cancelled"
            sub = f"{done:,} of {count(total, 'track')} converted. {sub}"
            note = AGAIN
        elif verdict == "Partial":
            title = f"{done:,} of {count(total, 'track')} converted"
            note = f"Everything else is ready to import. {AGAIN}"
        else:  # "Failed" or "No conversions"
            title = "No tracks were converted"

    step = _import_step(prepared, unwritten)
    return Report(
        verdict=verdict,
        trouble=attention > missing,
        title=title,
        done=done,
        total=total,
        props={
            "good": verdict == "Done",
            "sub": sub,
            "subTone": tone,
            "problems": problems,
            "lines": [],
            "note": note,
            "steps": bool(step),
            "importStep": step,
            "noSteps": "" if step else "No playlist was written, so there is nothing new to import.",
            "importFile": prepared.output.name,
            "canReveal": True,
        },
    )


def broken_report(errors: list[str], *, written: int) -> tuple[str, dict[str, Any]]:
    """Title and props for a run that broke off after *written* files."""
    home = str(Path.home()) + "/"
    errors = list(dict.fromkeys(
        LOST_TRACK if error.startswith("missing collection track") else error for error in errors
    ))
    errors = [error[:1].upper() + error[1:].replace(home, "~/") for error in errors]
    if written:
        title = "The conversion stopped"
        sub = f"{count(written, 'track')} converted before that"
        note = "Those files are kept, but the import file may not list them yet. Convert again to finish."
    else:
        title, sub, note = "Nothing was converted", "The conversion could not run", ""
    return title, {
        "good": False, "sub": sub, "subTone": "warn", "problems": [], "lines": errors,
        "note": note, "steps": False, "importStep": "", "noSteps": "", "importFile": "",
        "canReveal": written > 0,
    }
