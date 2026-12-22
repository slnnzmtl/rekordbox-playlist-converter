---
name: patch
description: 'Patch this app: fix a bug whose cause or place is known, or make a small change, ending in a reviewed pull request. Use when the user asks for such a fix or change ("fix the counter", "rename this button"), or says to go ahead with one you described. A symptom with an unknown cause is debug; new behaviour is feature.'
argument-hint: "<what is wrong, or what to change>"
---

A **patch** is one small change whose cause or place is already known. Read `.claude/factory/PIPELINE.md` and follow it, on a `fix/` branch, with this for Brief and Build.

**Brief.** What happens now, what should happen, and what must stay the same. Then decide whether it is a patch:

- The cause is not known: tell the user it is a `/debug`, and go on as `.claude/skills/debug/SKILL.md` says.
- It needs a product decision, or more than about five source files: tell the user it is a `/feature`, and go on as `.claude/skills/feature/SKILL.md` says, which waits for their yes.

**Build.** Write the test first and see it red. Then fix the cause with the smallest change that turns it green. Look for the same mistake in sibling code (WAV and AIFF, window and command line, playlists and tracks): fix it when it is the same fault, and name anything else for the user instead of fixing it.
