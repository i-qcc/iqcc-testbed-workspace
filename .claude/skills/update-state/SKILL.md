---
name: update-state
description: Every change to the local QUAM state (state.json / wiring.json) in this IQCC calibration workspace — pulling the latest IQCC cloud state by a three-way sync (the default) or a full download (overwrite), a manual change to one value, .sync_keep pins, backups and undo. Use when the user wants to "update", "sync", "refresh", "pull" or "reset" state, keep their local calibrations, or set a state value by hand.
---

# Updating the local state

Local `state.json` holds every value the user's calibration runs wrote. Every change here starts
from the same question: **keep those values, or throw them away?**

| The user wants | Use | Local changes |
|---|---|---|
| The cloud's latest values, keeping their own work (the default for "update" / "sync" / "pull") | **sync**: `uv run sync_state_and_wiring` | kept where they choose |
| A clean copy of the cloud ("reset", "start over", "discard my changes") | **download**: `uv run download_state_and_wiring` | **lost** (no backup) |
| One value set by hand | **manual change** (below) | kept |

When in doubt, sync. Download only on an explicit yes, after a sync dry run has shown what would be
lost.

Everything here works on the **active** backend only. Check it with
`uv run python user_scripts/switch_backend.py` (see the `workspace-backends` skill). To work on
another backend, ask, then switch first.

`install.py` never overwrites state. It downloads only for a backend with no local state, so it
isn't a way to refresh state. A calibration node's own `update_state` is the normal way values
change, and that belongs to the `calibration-node-*` skills.

## Sync (three-way merge)

`sync_state_and_wiring` merges three versions of `state.json`, value by value:

- **base**: the cloud version the local files came from. Its id is in
  `<state folder>/.sync_base/meta.json`, written by every download and every applied sync.
- **local**: the current `state.json`.
- **cloud**: the latest cloud state.

| Value changed in | Result |
|---|---|
| cloud only | cloud value, silently |
| local only | open decision `local-only` (silently local with `--keep-local-changes`) |
| both, differently | open decision `conflict` |
| pinned path (`--keep` / `.sync_keep`) | always local, never asked, even if only the cloud changed |

`wiring.json` is never merged: an applied sync replaces it with the cloud copy. Lists are compared
whole. It is a **dry run unless you pass `--apply`**, and a dry run writes nothing.

1. **Dry run.** `uv run sync_state_and_wiring`. It prints the base, the pins, and one line per open
   decision: `[conflict|local-only] <path>: local=… cloud=…` (values cut to 40 characters). It exits
   with code 1 when decisions are open. That isn't an error.
2. **Show the full values** when the shortened ones aren't enough. Local is in `state.json`, base
   is in `.sync_base/state.json`, and cloud comes from:
   ```
   uv run python -c "import sys; from iqcc_cloud_client import IQCC_Cloud; from functools import reduce; d = IQCC_Cloud(quantum_computer_backend=sys.argv[1]).state.get_latest('state').data; [print(p, '=', reduce(lambda x, k: x.get(k) if isinstance(x, dict) else None, p.split('/'), d)) for p in sys.argv[2:]]" <backend> <path> [<path> ...]
   ```
3. **Present the decisions** grouped by field across qubits, e.g. "readout frequency changed in
   the cloud for qA1–qA4 and you also re-tuned it locally". For each group give a recommendation:
   - Local values written by calibration runs since the download (check recent `data/<backend>/`
     run folders) are usually the user's work → local.
   - Cloud-side changes to values the user never touched → cloud.
   - Unclear → ask. The tool's own default is cloud.

   The user decides. Don't apply anything before they answer.
4. **Apply without prompts.** `--apply` alone asks interactively, which an agent shell can't answer.
   Use one of these:
   - All the same answer: `uv run sync_state_and_wiring --apply --prefer cloud` (or `local`).
     `--prefer cloud` answers the `local-only` decisions too, which **reverts local tuning** to the
     cloud value. Add `--keep-local-changes` when only the conflicts should go to the cloud.
   - Mostly cloud, a few local: `--apply --prefer cloud --keep '<path>' --keep '<path>'`. A
     `--keep` holds only for this run, and an exact path is a valid pattern.
   - Mostly local, a few cloud: pipe one answer per open decision, in dry-run order, using only
     `l` or `c`. Re-run the dry run right before so the order is current:
     `printf 'l\nc\nl\n' | uv run sync_state_and_wiring --apply`.
     If there are too few answers it stops with an EOFError **before** writing anything.

   Never combine `--diff` with `--apply` here: that asks one more interactive question.
5. **Report** what it printed: the number of values taken from each side, the backup folder
   (`<state folder>/.sync_backup/<timestamp>/`), and that the base now points to the new cloud
   version.

`--diff` (without `--apply`) opens a cloud-vs-merged diff in VS Code (`code --diff`). Offer it when
the user wants to look for themselves.

## Download (overwrite)

```
uv run download_state_and_wiring                                   # active backend
uv run python user_scripts/switch_backend.py <backend> --download  # switch, then download
```

This replaces `state.json` and `wiring.json` with the latest cloud version and resets the base.
It makes **no backup**, so:

1. Run a sync dry run first. If it lists `local-only` or `conflict` decisions, tell the user which
   values would be lost and offer a sync instead.
2. If they still want the download, copy both files to
   `<state folder>/.sync_backup/download-<timestamp>/` first, then download.

An empty state folder (no `state.json` yet) needs no dry run: just download.

## Manual change to one value

1. Ask first, and confirm the exact JSON path (grep that one key in `state.json`). Pin or change the
   real value, not a reference: `"readout": "#./readout_drachma"` only points to
   `.../readout_drachma`.
2. Copy `state.json` to `<state folder>/.sync_backup/manual-<timestamp>/`.
3. Change that one path with a short `json` script. Write SI units, keep the file's 4-space indent,
   and touch nothing else.
4. Show the old and new value. A later sync counts the edit as a local change, which is what you
   want.

## Pins

For "always keep my …", add the pattern to `.sync_keep` at the workspace root: one `fnmatch`
pattern per line, `#` comments, `/`-separated JSON paths. Example:

```
qubits/*/resonator/operations/readout_drachma/amplitude   # my readout amplitudes
qubits/qA3/xy/RF_frequency
```

A pin also blocks cloud-only updates to that path, so keep patterns narrow, and show the user the
pattern before writing it. Running a dry run afterwards prints the active pins.

## Special cases

- **"No base"** (the state was downloaded before base tracking existed, or `.sync_base/` was
  deleted): every difference becomes a decision. Use `--prefer`, or, with the user's consent, a
  download, which starts a fresh base but loses local changes.
- **Undo** an applied sync, download or manual change: copy `state.json` (and `wiring.json`) from
  the chosen `.sync_backup/<…>/` folder back into the state folder. After a sync or download the
  base stays on the newer cloud version, so the next sync shows the restored values as local
  changes. That is correct.
- **Locally edited `wiring.json`**: a sync or a download overwrites it. Warn the user first.
- `.sync_base/` and `.sync_backup/` are bookkeeping and gitignored: never edit `.sync_base/`.
- Nothing here writes to the cloud. There is no upload from this workspace, so don't invent one.
