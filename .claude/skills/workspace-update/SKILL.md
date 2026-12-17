---
name: workspace-update
description: Update this IQCC calibration workspace to a newer iqcc-starter template version — check which version the checkout is on and what's new, run iqcc_setup.py --update (optionally adding a backend that needs new nodes), resolve copier conflict markers, and verify the result. Use when the user wants to "update the workspace/template/checkout", get new nodes or fixes, or asks which version they have.
---

# Updating the workspace template

The workspace was rendered from the public `iqcc-starter` template. Updating pulls new nodes,
fixes and setup changes into it with a three-way merge: the user's own edits are kept, and the
local QUAM state (`config/quam-state/`) is never touched or re-downloaded.

This is **not** about state. Pulling the latest cloud `state.json` is the `update-state` skill.

## 1. Where are we? (read-only)

```
grep '^_commit' .copier-answers.yml                                   # current version
git ls-remote --tags --sort=-v:refname https://github.com/i-qcc/iqcc-testbed-workspace.git | head -5   # newest published
git status --short                                                    # uncommitted work
```

What changed between versions: the changelog lives in the public repo, not in the workspace:
`https://raw.githubusercontent.com/i-qcc/iqcc-testbed-workspace/cloud/CHANGELOG.md`. Fetch it and summarize
the entries newer than the current version, especially any **Migration** notes. Automatic
`v0.1.<n>` tags fall under the last named entry above them.

If the current version is already the newest tag, say so and stop.

## 2. Before running: tell the user

- **Everything uncommitted gets committed** as "Before template update" (copier needs a clean
  tree; that commit is also the restore point). If `git status` shows work in progress, ask
  whether that's fine, or whether they want to commit it themselves with a proper message first.
- Their edits to template files (nodes, `calibration_utils/`, skills) are merged, not overwritten.
  Where an edit overlaps a template change, the update stops with conflict markers (step 4).
- Any migration from the changelog that applies to them (e.g. a backend rename).

Ask before running the update: it changes files and commits.

## 3. Run it

From the workspace root (`.` is the checkout; the script is fetched, not part of the workspace):

```
uv run https://raw.githubusercontent.com/i-qcc/iqcc-testbed-workspace/cloud/iqcc_setup.py --update .
```

Options:
- `--vcs-ref <tag>` — a specific version instead of the newest.
- `--backend <name>` (repeatable) — also add a backend. If its hardware needs nodes the workspace
  doesn't have, they're rendered; then that backend's token is asked for and its state downloaded.
  Existing backends keep their local state. This is the fix when `install.py` says "This checkout
  does not have the calibration nodes for …".
- `--feature <name>` (repeatable) — also render a feature's nodes (e.g. a hardware layer:
  `fixed_freq`, `tunable_transmon`, `tunable_coupler`) the workspace doesn't have yet. An update
  only ever adds features (recorded as `features` in `.copier-answers.yml`; older workspaces
  recorded `hardware_layers`, which the update converts); it never removes any.

What it does: commit → `copier update` → `install.py --no-iqcc-setup` (no token, no download) →
new backends' install → final commit "Update iqcc-starter template to <version>".

Old single-backend workspaces are converted on the way (the backend becomes a qualibrate project,
same state and data folders, still active). That's expected, not an error.

## 4. Conflicts

If it ends with "'copier update' left merge conflicts in: …", nothing was installed or committed.

```
git grep -n -e '^<<<<<<<' -e '^>>>>>>>'
```

For each file: show the user both sides (theirs above `=======`, the template's below) and
explain what the template changed. Keep their intent; take the template's change where it doesn't
conflict with it. Ask when it's a real choice. Remove every marker.

If the message adds "These files existed in your checkout before the template shipped them", those
files were added by hand before the template had them, so the local side is usually an older draft.
Check `git log --oneline -- <file>`. If only the commit that added the file touches it, run the
`git checkout --theirs -- …` command from the message (it takes the template's version). If the
user changed the file later, merge it like any other conflict.

Then run exactly what the error message printed, typically:

```
uv run install.py --no-iqcc-setup          # + --migrate-from <b> if the message says so
git rm -r -q --cached --ignore-unmatch -- config/qualibrate/config.toml config/qualibrate/projects config/qualibrate/calibrations   # per-machine config and qualibrate's demo nodes, gitignored
uv run install.py --backend <b>            # only for backends being added, if the message lists them
git add -A && git commit -m "Update iqcc-starter template to <version> (resolved conflicts)"
```

To abandon instead: `git reset --hard HEAD && git clean -fd` restores the pre-update commit.
Ask first: it discards the half-applied update.

## 5. Verify

```
grep '^_commit' .copier-answers.yml               # new version
git status --short                                # clean
git grep -n '^<<<<<<<'                            # nothing
uv run python user_scripts/switch_backend.py      # same backends, same active one
```

Report the old → new version and the changelog highlights. On any error, go to the
`workspace-troubleshoot` skill.

## Rules

- Never edit `.copier-answers.yml` by hand, and never run `copier update` directly instead of
  `iqcc_setup.py --update` (it skips install, migrations and the layer bookkeeping).
- Never re-render into a new folder to "update": local state and run data stay behind.
- Never touch `config/quam-state/`, `config/qualibrate/` or `data/` as part of an update.
- Never read or print API tokens (adding a backend prompts the user for theirs).
- Backend switching and reading state: `workspace-backends`. State changes: `update-state`.
