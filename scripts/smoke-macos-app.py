#!/usr/bin/env python3
"""Open a built .app in an empty home folder and check that it really starts.

Usage: python3 scripts/smoke-macos-app.py [path/to/App.app]

Checks the version, both bundled ffmpeg tools, and that on each architecture this
Mac can run the main window stays open and passes the app's own --self-check
(page, menu shortcuts, closing). Analytics is off and the app gets no network.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "Simple Rekordbox Converter"
PREFS = "Library/Application Support/io.github.slnnzmtl.rekordboxWavConverter"
WINDOW_TIMEOUT_S = 90
STAY_OPEN_S = 5
SELF_CHECK_S = 180


def _window_sizes(pid: int) -> list[tuple[int, int]]:
    """On-screen windows of *pid*; needs no Screen Recording permission."""
    ptr = ctypes.c_void_p
    cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))
    cg = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreGraphics"))
    for func, result, args in (
        (cg.CGWindowListCopyWindowInfo, ptr, [ctypes.c_uint32, ctypes.c_uint32]),
        (cf.CFArrayGetCount, ctypes.c_long, [ptr]),
        (cf.CFArrayGetValueAtIndex, ptr, [ptr, ctypes.c_long]),
        (cf.CFDictionaryGetValue, ptr, [ptr, ptr]),
        (cf.CFStringCreateWithCString, ptr, [ptr, ctypes.c_char_p, ctypes.c_uint32]),
        (cf.CFNumberGetValue, ctypes.c_bool, [ptr, ctypes.c_long, ptr]),
        (cf.CFRelease, None, [ptr]),
    ):
        func.restype, func.argtypes = result, args

    def get(dictionary, name: bytes):
        key = cf.CFStringCreateWithCString(None, name, 0x08000100)
        value = cf.CFDictionaryGetValue(dictionary, key)
        cf.CFRelease(key)
        return value

    def number(ref) -> int:
        value = ctypes.c_double()
        cf.CFNumberGetValue(ref, 13, ctypes.byref(value))  # kCFNumberDoubleType
        return int(value.value)

    windows = cg.CGWindowListCopyWindowInfo(1, 0)  # on screen only
    if not windows:
        return []
    sizes = []
    for i in range(cf.CFArrayGetCount(windows)):
        info = cf.CFArrayGetValueAtIndex(windows, i)
        if number(get(info, b"kCGWindowOwnerPID")) == pid:
            bounds = get(info, b"kCGWindowBounds")
            sizes.append((number(get(bounds, b"Width")), number(get(bounds, b"Height"))))
    cf.CFRelease(windows)
    return sizes


def _call_stacks(pid: int) -> str:
    done = subprocess.run(
        ["/usr/bin/sample", str(pid), "1"], capture_output=True, text=True
    )
    return done.stdout[:6000]


@contextmanager
def _home():
    """Environment with an empty home folder, analytics off and no network."""
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        (home / "Documents").mkdir()
        (home / PREFS).mkdir(parents=True)
        (home / PREFS / "preferences.json").write_text(
            json.dumps({"version": 1, "analytics": "off"})
        )
        yield home, {
            "HOME": tmp,
            "PATH": "/usr/bin:/bin",
            "https_proxy": "http://127.0.0.1:9",
            "http_proxy": "http://127.0.0.1:9",
        }


def _self_check(exe: Path, arch: str) -> str | None:
    """Let the app test itself; return the problems it found, or None."""
    with _home() as (home, env):
        report, log = home / "report.json", home / "log.txt"
        with open(log, "w+b") as out:
            proc = subprocess.Popen(
                ["/usr/bin/arch", f"-{arch}", str(exe), "--self-check", str(report)],
                env=env, stdout=out, stderr=out,
            )
            try:
                proc.wait(SELF_CHECK_S)
                ended = "" if proc.returncode == 0 else f"exited with {proc.returncode}"
            except subprocess.TimeoutExpired:
                ended = "did not end; it was busy with:\n" + _call_stacks(proc.pid)
                proc.kill()
                proc.wait()
        found = json.loads(report.read_text()) if report.exists() else None
        if found:
            print(f"  {json.dumps(found['facts'])}")
        problems = (found["problems"] if found else ["wrote no report"]) + [ended] * bool(ended)
        if not problems:
            return None
        tail = log.read_text(errors="replace")[-3000:]
        return "\n  ".join(["", *problems]) + f"\n{tail}"


def _launch(exe: Path, arch: str) -> str | None:
    """Return what went wrong, or None once a main window stayed open."""
    with _home() as (home, env):
        with open(home / "log.txt", "w+b") as log:
            proc = subprocess.Popen(
                ["/usr/bin/arch", f"-{arch}", str(exe)], env=env, stdout=log, stderr=log
            )
            problem = "no main window appeared"
            try:
                deadline = time.monotonic() + WINDOW_TIMEOUT_S
                while proc.poll() is None and time.monotonic() < deadline:
                    if any(w > 600 and h > 400 for w, h in _window_sizes(proc.pid)):
                        problem = ""
                        break
                    time.sleep(0.2)
                if not problem:
                    try:
                        proc.wait(STAY_OPEN_S)
                    except subprocess.TimeoutExpired:
                        return None
                if proc.poll() is not None:
                    problem = f"exited with {proc.returncode}"
                else:
                    problem += "; it was busy with:\n" + _call_stacks(proc.pid)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
            log.seek(0)
            return f"{problem}\n{log.read().decode(errors='replace')[-3000:]}"


def main(argv: list[str]) -> int:
    app = Path(argv[0]) if argv else ROOT / "dist" / f"{NAME}.app"
    contents = app / "Contents"
    failed = False

    def report(label: str, problem: str | None) -> None:
        nonlocal failed
        failed = failed or problem is not None
        print(f"{label}: {problem or 'ok'}", flush=True)

    version: dict = {}
    exec((ROOT / "src" / "version.py").read_text(), version)
    want = version["__version__"]
    built = plistlib.loads((contents / "Info.plist").read_bytes()).get(
        "CFBundleShortVersionString"
    )
    report(f"version {want}", None if built == want else f"app says {built}")

    arches = [
        arch
        for arch in ("arm64", "x86_64")
        if subprocess.run(
            ["/usr/bin/arch", f"-{arch}", "/usr/bin/true"], capture_output=True
        ).returncode
        == 0
    ]
    if not arches:
        report("architectures", "this Mac can run none of them")
    for arch in arches:
        for tool in ("ffmpeg", "ffprobe"):
            path = contents / "Frameworks" / tool
            done = subprocess.run(
                ["/usr/bin/arch", f"-{arch}", str(path), "-version"],
                capture_output=True,
                text=True,
                env={"HOME": os.devnull, "PATH": "/usr/bin:/bin"},
            )
            report(
                f"{tool} {arch}",
                None if done.returncode == 0 else f"exit {done.returncode} {done.stderr}",
            )
        report(f"app {arch}", _launch(contents / "MacOS" / NAME, arch))
        report(f"self-check {arch}", _self_check(contents / "MacOS" / NAME, arch))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
