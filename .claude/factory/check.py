#!/usr/bin/env python3
"""Run this checkout's checks. Use the checkout's own .venv/bin/python.

  check.py                 ruff, mypy and every test. On a clean commit it records
                           the result, which pr.sh requires, and prints it as
                           Markdown for the pull request.
  check.py --only NAME...  just these tests: test_module[.Class[.test]]
  check.py --red NAME...   prove tests are red without the change: runs them on
                           origin/master's code with this checkout's tests, then here

Exit code 0 means the checks passed (for --red: red before, green now).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC, TESTS = Path("src"), Path("src/tests")
SHARD_TIMEOUT_S = 600


def _ffmpeg_major() -> int:
    out = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout
    found = re.match(r"ffmpeg version n?(\d+)", out)
    return int(found.group(1)) if found else 0


# setup.sh provides Tk, a display and ffmpeg, so a test that skips for lack of
# one is a failure. The window tests turn every TclError into such a skip, also
# one that the app itself caused.
NEEDED = re.compile(r"tkinter|TclError|display|ffmpeg|window was not mapped|playwright")

# test id -> (when it is known to fail, why). Only for a red this machine
# causes and CI does not have; anything else gets fixed, not listed.
KNOWN_RED = {
    "test_source_integrity.DamagedSourceTests.test_flac_with_flipped_bytes_is_rejected": (
        lambda: _ffmpeg_major() == 6,
        "ffmpeg 6 accepts this damaged FLAC; CI has a newer one",
    ),
}


def git(*args: str, cwd: Path = ROOT) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(f"git {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout.strip()


# --- the process that runs some tests ----------------------------------------


def worker(names: list[str], out: Path) -> None:
    """Run test names in this process and write the result as JSON."""
    import gc
    import unittest

    class Result(unittest.TextTestResult):
        def startTest(self, test):
            gc.collect()
            super().startTest(test)

    # Python may collect garbage on any thread, and Tcl aborts the process when
    # a leftover window is freed on another thread than its own. So collect only
    # here, between tests, on the main thread.
    gc.disable()

    sys.path[:0] = [str(TESTS.resolve()), str(SRC.resolve())]
    import isolated_home  # noqa: F401  a home folder of its own, before anything else

    # Importing cdj_wav or cdj_aiff first hits an import cycle, so several test
    # files only load after another one has. This import makes order irrelevant.
    import rb_playlist_to_wav  # noqa: F401

    suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    result = unittest.TextTestRunner(verbosity=1, resultclass=Result).run(suite)

    def rows(pairs, kind):
        # A subtest reports under its parent test's id.
        return [
            {"id": getattr(t, "test_case", t).id(), "kind": kind, "text": text}
            for t, text in pairs
        ]

    bad = rows(result.failures, "FAIL") + rows(result.errors, "ERROR")
    bad += [
        {"id": t.id(), "kind": "FAIL", "text": "passed, but is marked expectedFailure"}
        for t in result.unexpectedSuccesses
    ]
    skips = [{"id": t.id(), "why": why} for t, why in result.skipped]
    skipped = [s for s in skips if not NEEDED.search(s["why"])]
    bad += [
        {"id": s["id"], "kind": "SKIPPED", "text": f"it must run here, but skipped: {s['why']}"}
        for s in skips
        if s not in skipped
    ]
    passed = result.testsRun - len({r["id"] for r in bad + skipped})
    out.write_text(json.dumps({"ran": result.testsRun, "passed": passed, "bad": bad, "skipped": skipped}))


@contextmanager
def display():
    """Environment with a screen of its own on Linux; the real one elsewhere."""
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    if not sys.platform.startswith("linux"):
        yield env
        return
    if not shutil.which("Xvfb"):
        raise SystemExit("Xvfb is missing: run .claude/factory/setup.sh")
    server = subprocess.Popen(
        ["Xvfb", "-displayfd", "1", "-screen", "0", "1400x1000x24", "-nolisten", "tcp"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    try:
        number = server.stdout.readline().strip()
        if not number:
            raise SystemExit("Xvfb did not start")
        yield {**env, "DISPLAY": f":{number}"}
    finally:
        server.terminate()
        server.wait()


def run_tests(names: list[str], cwd: Path = ROOT) -> dict:
    with display() as env, tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "result.json"
        cmd = [sys.executable, str(Path(__file__).resolve()), "--worker", str(out), *names]
        try:
            done = subprocess.run(
                cmd, cwd=cwd, env=env, text=True, errors="replace",
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=SHARD_TIMEOUT_S,
            )
            log = done.stdout
        except subprocess.TimeoutExpired as exc:
            log = f"no result after {SHARD_TIMEOUT_S} s\n{exc.stdout or ''}"
        if out.is_file():
            return json.loads(out.read_text())
        text = f"the test process died:\n{log[-3000:]}"
        return {"ran": 0, "passed": 0, "skipped": [], "bad": [{"id": " ".join(names), "kind": "ERROR", "text": text}]}


def merge(results: list[dict]) -> dict:
    return {
        "ran": sum(r["ran"] for r in results),
        "passed": sum(r["passed"] for r in results),
        "bad": [b for r in results for b in r["bad"]],
        "skipped": [s for r in results for s in r["skipped"]],
    }


def shards(count: int) -> list[list[str]]:
    """Test modules split into groups of about equal file size."""
    files = sorted((ROOT / TESTS).glob("test_*.py"), key=lambda p: -p.stat().st_size)
    groups: list[list[str]] = [[] for _ in range(count)]
    sizes = [0] * count
    for path in files:
        i = sizes.index(min(sizes))
        groups[i].append(path.stem)
        sizes[i] += path.stat().st_size
    return [g for g in groups if g]


def require_tk() -> None:
    """Without a working Tk the window tests skip and the run still looks green."""
    with display() as env:
        done = subprocess.run(
            [sys.executable, "-c", "import tkinter; tkinter.Tk().destroy()"],
            env=env, capture_output=True, text=True,
        )
    if done.returncode:
        last = (done.stderr.strip().splitlines() or ["no error text"])[-1]
        raise SystemExit(
            f"FAIL: no window can open ({last}). Run .claude/factory/setup.sh and use .venv/bin/python."
        )


def show(result: dict, limit: int = 12) -> None:
    for bad in result["bad"][:limit]:
        print(f"\n{bad['kind']}: {bad['id']}\n{bad['text'][-1500:]}")
    if len(result["bad"]) > limit:
        print(f"\n… and {len(result['bad']) - limit} more")


def _reason(traceback: str) -> str:
    """The exception line; what follows it is only a diff."""
    lines = traceback.strip().splitlines()
    raised = [line for line in lines if re.match(r"[A-Za-z_][\w.]*(: |$)", line)]
    return (raised or lines)[-1]


# --- the three commands --------------------------------------------------------


def full() -> int:
    require_tk()

    def state() -> str:
        return git("rev-parse", "HEAD") + (" dirty" if git("status", "--porcelain") else "")

    before, started = state(), time.monotonic()
    # On a Mac the windows share one screen and take focus from each other.
    count = min(4, os.cpu_count() or 1) if sys.platform.startswith("linux") else 1

    def lint(*cmd: str) -> tuple[int, str]:
        done = subprocess.run([sys.executable, "-m", *cmd], cwd=ROOT, capture_output=True, text=True)
        return done.returncode, done.stdout + done.stderr

    with ThreadPoolExecutor() as pool:
        ruff, mypy = pool.submit(lint, "ruff", "check", "."), pool.submit(lint, "mypy")
        result = merge(list(pool.map(run_tests, shards(count))))
    seconds = round(time.monotonic() - started)

    known = {b["id"] for b in result["bad"] if b["id"] in KNOWN_RED and KNOWN_RED[b["id"]][0]()}
    result["bad"] = [b for b in result["bad"] if b["id"] not in known]
    failed = {b["id"] for b in result["bad"]}
    show(result)
    for name, (code, text) in (("ruff", ruff.result()), ("mypy", mypy.result())):
        if code:
            failed.add(name)
            print(f"\n{name}:\n{text[-3000:]}")
    if not result["ran"]:
        failed.add("no tests ran")

    skipped = result["skipped"]
    commit = before.split()[0]
    lines = [
        f"- Commit `{commit[:10]}` on {sys.platform}, Python {sys.version.split()[0]}, {seconds} s",
        f"- ruff: {'failed' if 'ruff' in failed else 'clean'}; mypy: {'failed' if 'mypy' in failed else 'clean'}",
        f"- Tests: {result['ran']} ran, {result['passed']} passed, {len(skipped)} skipped, {len(known)} known red",
        *(f"- Known red: `{k}` ({KNOWN_RED[k][1]})" for k in sorted(known)),
        *(f"- Skipped: `{s['id']}` ({s['why']})" for s in skipped),
    ]
    print("\n" + "\n".join(lines) + "\n")
    if failed:
        print(f"FAIL: {', '.join(sorted(failed))}")
        return 1
    # Read again after the run: an edit made during it must not count as tested.
    if before.endswith("dirty") or state() != before:
        print("PASS, not recorded: there were uncommitted changes. Commit and run again.")
        return 0
    record = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir")) / "factory-tests" / commit
    record.parent.mkdir(exist_ok=True)
    record.write_text("\n".join(lines) + "\n")
    print("PASS. Recorded.")
    return 0


def only(names: list[str]) -> int:
    require_tk()
    result = run_tests(names)
    show(result)
    skipped = "".join(f"\n  skipped {s['id']}: {s['why']}" for s in result["skipped"])
    verdict = "FAIL" if result["bad"] else "PASS" if result["passed"] else "NOTHING RAN"
    print(f"\n{verdict}: {result['ran']} ran{skipped}")
    return 0 if verdict == "PASS" else 1


def red(names: list[str]) -> int:
    require_tk()
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "master"
        git("worktree", "add", "--quiet", "--detach", str(base), "origin/master")
        try:
            shutil.rmtree(base / TESTS)
            shutil.copytree(ROOT / TESTS, base / TESTS, ignore=shutil.ignore_patterns("__pycache__"))
            old = [(name, run_tests([name], base)) for name in names]
        finally:
            git("worktree", "remove", "--force", str(base))
    ok = True
    print(f"On origin/master {git('rev-parse', '--short', 'origin/master')}, with this checkout's tests:")
    for name, result in old:
        if not any(bad["kind"] != "SKIPPED" for bad in result["bad"]):
            ok = False
            print(f"- {name}: NOT RED ({result['ran']} ran, {len(result['skipped'])} skipped)")
        for bad in result["bad"][:3]:
            print(f"- {name}: {bad['kind']}: {_reason(bad['text'])}")
            if bad["kind"] == "ERROR":
                print("  (an error, not a failed assertion: is this the fault, or only a missing name?)")
    new = run_tests(names)
    show(new)
    green = not new["bad"] and new["passed"] > 0
    print(f"Here: {'green' if green else 'NOT GREEN'} ({new['ran']} ran, {len(new['skipped'])} skipped)")
    return 0 if ok and green else 1


def main() -> int:
    if sys.argv[1:2] == ["--worker"]:
        worker(sys.argv[3:], Path(sys.argv[2]))
        return 0
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--only", nargs="+", metavar="NAME")
    group.add_argument("--red", nargs="+", metavar="NAME")
    args = parser.parse_args()
    if args.only:
        return only(args.only)
    if args.red:
        return red(args.red)
    return full()


if __name__ == "__main__":
    raise SystemExit(main())
