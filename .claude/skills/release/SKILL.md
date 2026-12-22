---
name: release
description: 'Release a version of this app: version bump and changelog pull request, macOS package, publishing. Use when the user asks to bump the version, build or package the app for release, or publish it.'
argument-hint: "[version]"
---

A **release** has three parts: *Prepare* ends at a pull request, *Package* builds the app from it on a Mac for the user to try, and *Publish* starts once it is merged. Any part starts only on the user's own ask in this session.

Find where you are, after `git fetch origin --tags`:

- An open pull request changes `src/version.py`: go to *Package*.
- `src/version.py` on `origin/master` is newer than the newest tag: go to *Publish*.
- Otherwise: *Prepare*.

## Prepare

Read `.claude/factory/PIPELINE.md` and follow it, on `release/<version>`, with this for Brief and Build.

**Brief.** List what changed since the last tag. Take the version from the user, or propose one: patch for fixes only, minor for new behaviour, major when an older version can't open the new libraries or a workflow breaks. Name open pull requests that will miss it, and ask whether to wait. Criteria: the version is the same everywhere, the changelog covers every change users notice, and an upgrade from the last release keeps working.

**Build.**
- Find the old version with `git grep -nF <old>` and update every place that means "this version": code, tests, guides and download links. Leave history alone (changelog entries, recorded test runs, "screenshots are from …").
- Turn "Unreleased" in `CHANGELOG.md` into the version, with an opening paragraph on what it means for the user and whether existing libraries keep working. Compare it with the commits since the tag.
- The reviewer reviews everything since the last tag, `git diff <tag>...<commit>`, not only this branch. Say so when you start it.

Then go on to *Package*.

## Package

In a cloud session, tell the user to run `/release` on the Mac for this, and stop. On the Mac, work in the release worktree; when the pull request came from another machine, make one from its branch: `git worktree add --detach .claude/worktrees/release-<version> origin/<its branch>`. Run `.claude/factory/package.sh <version>` there. If `output/release-<version>/commit.txt` already holds the pull request's commit, it is done. Give the user the app's path and the checks only a person can do: convert a few real tracks and listen, and import the result into Rekordbox.

The download links point at the new version, so they are dead between merging and publishing. Tell the user to merge once they have tried the app, and then to run `/release` again.

## Publish

1. The packaged commit must be what is on master: `git diff --quiet <packaged commit> origin/master`. `package.sh` prints that commit and keeps it in `commit.txt` beside the zip. When they differ, or there is no zip, check out `origin/master` in a new worktree and package that.
2. Write the notes in a temporary file, in the shape of the last release (`gh release view`): the summary, the download name, what to know before upgrading, the changes, links to the changelog and usage guide at the tag, and the zip's SHA-256.
3. Show the user the notes, the commit, CI's state on it, and what nobody has tested. **Then wait for their "publish" in reply to this.** The request that started the skill does not count, even if it said publish. The app offers this version to everyone from then on.
4. `gh release create v<version> <zip> --target <full sha of origin/master> --title v<version> --notes-file <file>`.
5. Check it: the uploaded file's digest equals the local SHA-256, the tag is on that commit, the release is the latest, and every download link in `README.md` and `USAGE.md` answers.

Report the link and what is still untested. Offer to remove the release worktree and branch.
