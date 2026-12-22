---
name: debug
description: 'Debug this app: find and prove the cause of a symptom, then fix it in a reviewed pull request. Use when the user reports something broken, wrong, slow or crashing without a known cause, and wants it solved. A question about how something works is not a report.'
argument-hint: "<what you saw, and when>"
---

**Debug** starts from a symptom. No source file changes until the cause is proven. Read `.claude/factory/PIPELINE.md` and follow it, on a `fix/` branch, with this between Start and Build.

1. **Reproduce.** Get one command that goes red on the user's symptom: a test, a script against `src/`, or a `shots.py` driver for the window. Build the demo tracks and XML it needs in a temporary folder. If it depends on the user's own files, macOS, or Rekordbox, ask for exactly what you need. Done when the command is red twice in a row, or fails at a rate you measured.
2. **Shrink** it until every part left is needed for the red.
3. **Explain.** Write three or more possible causes, each with an observation that would rule it out. Make those observations, cheapest first, one change at a time. Done when one sentence with `file:line` explains every symptom reported, and changing only that cause turns the command green.
4. **Date it.** Use `git log -S` or `git bisect` to find when it came in, and whether a release has it.

**Brief.** The symptom, the proven cause, the criteria for the fix, and other places with the same cause.

**Build.** Turn the reproduction into a red test at the level where the user meets the fault. Fix the cause. If no test can reach it, say why in the pull request.

**No cause found** is a valid end. Open no pull request; report what you tried, what it ruled out, and the one thing that would help most. If the fix turns out to need a product decision, stop after the brief and ask.

Put the cause in the pull request's opening lines.
