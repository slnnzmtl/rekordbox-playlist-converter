---
name: feature
description: 'Build a feature for this app: from a brief the user agrees to, to reviewed pull requests. Use when the user asks to build or continue a roadmap item, new behaviour, or a redesign. Discussing or planning ideas alone does not need it.'
argument-hint: "<roadmap item or idea>"
---

A **feature** changes what the app does, so the user agrees to the brief before you build. Read `.claude/factory/PIPELINE.md` and follow it, on a `feat/` branch, with this for Brief and Build.

**Brief.** Look up facts yourself; ask the user only for decisions, each with your recommendation. Cover:

- what the user sees and does, step by step, including empty, busy, cancelled and failed states
- the command line, when the window gets something it could have too
- existing libraries, manifests and preferences: what happens to those made by the released version, and whether an older version can still open them
- what is left out

If how it looks is the question, make a rough version, show screenshots of it, and let the user choose.

Slice anything over about 800 changed lines into pull requests that each work on their own, in order. Show the brief and the slices, then **wait for the user's yes**. This run builds the first slice; name the next one at the end. A later slice starts from `master` after the one before is merged.

**Build.** One criterion at a time: red test, code, green, commit. Tick the item in `ROADMAP.md` when its whole text is true. When building shows the brief was wrong, change the brief with the user first.
