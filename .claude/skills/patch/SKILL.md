---
name: patch
description: Fix a known bug or make a small change, from fresh master to a reviewed pull request.
argument-hint: "<what is wrong, or what to change>"
disable-model-invocation: true
---

A **patch** is one small change whose cause or place is already known. Read `.claude/factory/PIPELINE.md` and follow it, on a `fix/` branch, with this for Brief and Build.

**Brief.** What happens now, what should happen, and what must stay the same. Then decide whether it is a patch:

- The cause is not known: tell the user it is a `/debug`, and go on as `.claude/skills/debug/SKILL.md` says.
- It needs a product decision, or more than about five source files: tell the user it is a `/feature`, and stop.

**Build.** Write the test first and see it red. Then fix the cause with the smallest change that turns it green. Look for the same mistake in sibling code (WAV and AIFF, window and command line, playlists and tracks): fix it when it is the same fault, and name anything else for the user instead of fixing it.
