---
name: workspace-troubleshoot
description: Diagnose errors in this IQCC calibration workspace — setup/install failures, IQCC cloud token problems, wrong or unknown backend, missing state, import errors, a node that fails on the wrong hardware, bootstrap warnings, uv sync problems, and copier update conflicts. Use whenever a command, node, notebook, or install.py fails or prints a warning.
---

# Troubleshooting the workspace

Most failures here come from the setup (backend, state, token, environment), not from node code.
Run the three diagnostics first, then match the symptom in the table. Don't open node code until
the setup checks out.

## Diagnostics (read-only, safe to run)

```
uv run python user_scripts/switch_backend.py         # backends + the active one
uv run python -c "import os; print('REPO_ROOT', os.environ.get('REPO_ROOT')); print('QUAM_STATE_PATH', os.environ.get('QUAM_STATE_PATH'))"
uv run python -c "from qualibrate_config.resolvers import get_qualibrate_config, get_qualibrate_config_path; from qualibrate.core.config.resolvers import get_quam_state_path; c = get_qualibrate_config(get_qualibrate_config_path()); print(c.project, get_quam_state_path(c))"
```

Healthy: a known backend is active, `REPO_ROOT` is the workspace, `QUAM_STATE_PATH` is `None`, and
the state folder contains `state.json` + `wiring.json`.

## Symptom → cause → fix

| Symptom | Cause | Fix |
|---|---|---|
| `ModuleNotFoundError: config` / `calibration_utils` / `qualibrate` | Not the workspace's venv: system Python, wrong Jupyter kernel, or a run from outside the workspace | Run through `uv run …` from the workspace, pick the `.venv` kernel; then `uv sync` |
| `ImportError: The active qualibrate project 'X' is not a known backend` | Active project isn't a backend name | `switch_backend.py <backend>` |
| `'X' is not the active qualibrate project ('Y')` (download/sync) | These scripts work on the active backend only | Switch first (ask: it changes what nodes run on) |
| After cloning, copying or moving the workspace: nodes or downloads use another machine's or folder's paths, or qualibrate has no project | The qualibrate config holds absolute paths and is per-machine (gitignored) | `uv run install.py`: it rebuilds every project config that doesn't point into this folder ("Rebuilding qualibrate project …"); state and data are kept |
| `FileNotFoundError` for `state.json`, or an empty state folder | State was never downloaded (no token at install) | `uv run install.py --backend <b>` (asks for the token, then downloads) |
| A flux-tunable node (`02c`, `03b`, `09a`, `30`, `32a`, `80`/`81`) fails on missing flux attributes, e.g. `.z`, or the state won't load | Node and active backend have different hardware | Switch to a backend of the node's hardware; hardware per backend is in `config/backends.toml`, else `BACKEND_TO_FEATURES` in `config/quam_builder/__init__.py` |
| `install.py`: "This checkout does not have the calibration nodes for …" | That backend's hardware layer was never rendered | Run the `iqcc_setup.py --update <folder> --backend <b>` command it prints (with `--feature <hardware>` for a backend not in `BACKEND_TO_FEATURES`), from the parent folder |
| `install.py`: "Unknown backend '…'" | The backend is in neither `BACKEND_TO_FEATURES` nor `config/backends.toml` | Give its hardware: `uv run install.py --backend <b>:<fixed_freq\|tunable_transmon\|tunable_coupler>` |
| `install.py`: "Backend '…' is … hardware, not …" | `<b>:<hardware>` disagrees with the hardware already known for it | Drop the `:<hardware>` part (or fix the entry in `config/backends.toml`) |
| `install.py`: token "does not look valid" | Not a JWT with a `qpu` claim (bad paste, wrong string) | Get the token for that backend and re-run `uv run install.py --backend <b>` |
| `install.py`: "IQCC cloud check FAILED … rejected the token" | Token invalid, expired, or without access to that backend | New token → `uv run iqcc-cloud setup --IQCC-API-token <token>` → `uv run install.py --backend <b>` |
| `install.py`: "… has no QUAM state for this backend" | The cloud has nothing for it yet | Contact IQCC support; nothing to fix locally |
| `install.py`: WARNING "no IQCC token provided" | Prompt skipped (Enter or no TTY) | Re-run in a real terminal, or set `IQCC_API_TOKEN_<BACKEND>` |
| download/sync prints a 403, or fails on `.data` of `None` | The cloud rejected the saved token | Same as "rejected the token" |
| `[iqcc-bootstrap] unsetting inherited QUAM_STATE_PATH…` | A shell profile or parent process exports it | Harmless (the bootstrap removes it); suggest deleting the export. `IQCC_BOOTSTRAP_QUIET=1` silences the warnings |
| `[iqcc-bootstrap] could not locate project root` | Interpreter isn't the workspace's `.venv` | `uv run` from the workspace |
| `QUAM_STATE_PATH is still set` (install.py) | Stale bootstrap copy in site-packages | `uv sync --reinstall-package iqcc_client_tools`, re-run install |
| `Could not find the 'qualibrate' executable` | venv missing or incomplete | `uv sync` (or `uv run install.py --no-iqcc-setup`) |
| `uv sync` fails on a `git+https://…` dependency | `git` missing or no network | Install git, check the connection |
| Node ran but state didn't change | `simulate=True`, the fit failed (outcome `failed` → skipped), or another backend was active | Check the run's outcome and the active backend; see the `calibration-node-analysis` skill for fits |
| Run output is "missing" | It's under `data/<active backend>/<date>/` | List that folder |
| Execution times out or waits | QM queue busy, or a long program | Raise the node's `timeout` parameter (default 120 s, from `CommonNodeParameters`), and check `simulate=True` first. The cloud client's own timeout is `IQCC_DEFAULT_TIMEOUT` (`[tool.iqcc] default-timeout` in `pyproject.toml`) |
| Template update: `<<<<<<<` markers / "dirty tree" | Local edits overlap the template, or uncommitted changes | `git grep -n '<<<<<<<'`, resolve each file, `uv run install.py --no-iqcc-setup`, run the `git rm --cached` command the message prints, commit. Commit before updating. The whole update flow is the `workspace-update` skill |

If nothing matches, read the full traceback from the top frame inside the workspace
(`calibrations/`, `calibration_utils/`, `config/`, `user_scripts/`) and stop at the first frame
from an installed package. Report it instead of digging through `.venv`.

## Rules

- `uv run install.py --backend <b>` is safe to re-run: it downloads state only when the backend has
  none locally, and otherwise prints "Existing QUAM state found … NOT downloading". That note is
  expected, not an error. Fresh cloud state comes from a sync or a download (the `update-state` skill).
- Diagnose read-only first. Ask before anything that changes state or setup: a download, a backend
  switch, `install.py`, `uv sync --reinstall…`, or a template update.
- Never read, print or paste API tokens. That rules out `~/.config/iqcc_cloud/config.toml` and
  `IQCC_API_TOKEN*` values; to check that a token is set, only test whether it is.
- Never "fix" something by setting `QUAM_STATE_PATH`, editing `config/qualibrate/**/config.toml`,
  or editing `_build_assets/`.
- Don't run nodes against hardware to reproduce an error. Use `simulate=True` or a `load_data_id`
  replay.
- Changing state (sync, download, a manual value) goes through the `update-state` skill;
  backends and reading state through `workspace-backends`.
