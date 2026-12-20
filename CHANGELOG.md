# Changelog

Notable changes to the IQCC starter template, newest first. Every push to `cloud`
publishes a tagged snapshot (`v0.1.<run>`); significant releases get a named tag
(`v0.2.0`, ...) and an entry here. To move a checkout to a newer version, see
"Updating your checkout" in the [README](README.md).

## Unreleased

- Two new nodes for every checkout: `02b_resonator_spectroscopy_vs_power` (readout power
  sweep; Lorentzian fit per power, optimal power from the fit-quality plateau, also stores the
  resonator linewidth) and `02d_wide_spectroscopy` (S21 over GHz spans, stitching LO segments).
  Test-bed `instrument_hooks/`: new `query_qdac.py`, `set_qdac.py`, `query_dmm.py`, a
  `run_instrument_hooks.ipynb` notebook, a `QSWITCH` resource-name constant in each QSwitch hook,
  and `instruments_hook.py` talks to the VNA with pyvisa. **Migration:** `--update` adds them.

- qualibrate's demo nodes (`config/qualibrate/calibrations/`, copied there by
  `qualibrate start`) are now gitignored; `--update` used to commit them. **Migration:**
  `--update` untracks them (they stay on disk).

- iqcc-cloud-client 0.22.0 → 0.24.0. **Migration:** `--update` bumps the pin and
  re-syncs the environment.

- **Features replace hardware layers.** The copier answer `hardware_layers` is now
  `features`: the same layer names (`fixed_freq`, `tunable_transmon`, `tunable_coupler`)
  plus optional extras. `iqcc_setup.py` gains a repeatable `--feature <name>`; `--update`
  only ever adds features (recorded answers ∪ new backends' needs ∪ `--feature`).
  `install.py` accepts `--backend <name>:<hardware>` for a backend not on the built-in list,
  and records its hardware in `config/backends.toml` (committed; `config/quam_builder`
  reads it first). **Migration:** `--update` reads an old `hardware_layers` answer as
  `features` and rewrites the answers file; nothing is removed. Commit `config/backends.toml`
  if `install.py` creates it.

- New `node-import` skill: imports a node or graph from the public qua-libs repo
  (`qualibration_graphs/superconducting`) with the `calibration_utils` packages it needs,
  adapts its imports to the workspace, and checks it loads; existing files are never
  changed without consent. **Migration:** `--update` adds it.

- The qualibrate config (`config/qualibrate/config.toml`, `config/qualibrate/projects/`)
  is now per-machine: gitignored, and rebuilt by `install.py` whenever a project's state
  path or storage doesn't point into the current checkout (a clone, copy or move). On a
  fresh clone, `uv run install.py` with no arguments finds the backends from
  `config/quam-state/<backend>/`. **Migration:** `--update` untracks the committed
  config files (they stay on disk); other clones of the checkout then run
  `uv run install.py` once after pulling.

- Every nested uv call (`uv sync`, `uv run`, `uvx copier`) now trusts the OS certificate
  store (`UV_SYSTEM_CERTS` / `UV_NATIVE_TLS`), fixing `invalid peer certificate:
  UnknownIssuer` behind TLS-inspecting proxies. **Migration:** none.
- New `node-run` skill: runs a node or graph on hardware through the Qualibrate runner
  (`uv run qualibrate start`), follows it, and reports results and state updates (written
  only when accepted). **Migration:** `--update` adds it.
- New `workspace-update` skill: checks the workspace's template version against the
  newest release, summarizes the changelog, runs `iqcc_setup.py --update` (optionally
  `--backend`), and walks through conflict resolution. **Migration:** `--update` adds it.
- `iqcc_setup.py` no longer re-runs `install.py` on an existing checkout: any
  non-empty destination stops it, pointing at `--update` for checkouts. The
  destination may be a name (created in the current directory) or a full/`~` path,
  for keeping several independent workspaces side by side.
- Backend `lucy` is renamed `toshiko` (upgraded machine, same `fixed_freq`
  architecture). **Migration:** automatic on `--update` (workstation and Learn): the
  `lucy` project, `config/quam-state/lucy` and `data/lucy` move to `toshiko`, keeping
  local state and run data. Then register the toshiko token with
  `uv run install.py --backend toshiko` (workstation; no state is re-downloaded).
- `install.py` no longer overwrites local state: a backend that already has
  `state.json` or `wiring.json` is not re-downloaded (the token is still checked), and
  the install prints how to sync or download instead. Re-running install is now
  always safe for your calibrations.
- Workstation checkouts now ship AI-assistant skills in `.claude/skills/`
  (`calibration-node-create`, `-edit`, `-analysis`, `workspace-backends`,
  `update-state`, `workspace-troubleshoot`), used by both Claude Code and
  Cursor, with a one-page index in `SKILLS.md`. **Migration:** `--update` adds them; if you
  already put your own copies at those paths, expect `copier update` conflict markers
  there — keep whichever version you want.
- New `user_scripts/sync_state_and_wiring.py`: three-way merge of the local `state.json`
  with the latest cloud state (base = the cloud version the files were downloaded from),
  dry run by default, `--apply` asks about each conflicting or locally changed value
  (Enter = cloud), pins via `--keep` / `.sync_keep`, backup to `.sync_backup/`.
- Both state scripts are also commands: `uv run download_state_and_wiring` and
  `uv run sync_state_and_wiring` (`[project.scripts]`; `--update` runs `uv sync`, which
  installs them). Running the files by path still works.
- `download_state_and_wiring.py` now records the downloaded dataset IDs in
  `config/quam-state/<backend>/.sync_base/` (gitignored). **Migration:** none for new
  downloads; a state folder downloaded before this has no base, so the first sync asks
  about every difference (or pass `--prefer`); re-download once to start with a base.

## v0.2.0 — 2026-11-16

**Multi-backend workspaces.** One checkout can now hold several backends.

- Each backend is its own `qualibrate` project (`config/qualibrate/projects/<backend>/`)
  with its own state (`config/quam-state/<backend>/`) and data (`data/<backend>/`)
  folders. The active project decides which one nodes load and save, and which QUAM
  class is used (`config/quam_builder/` maps backend → hardware).
- Setup takes several backends (`iqcc_setup.py --backend a --backend b`, or a
  multi-select prompt). The checkout renders only the node layers its backends need
  (`hardware_layers` answer: `fixed_freq`, `tunable_transmon`, `tunable_coupler`).
- New `user_scripts/switch_backend.py` (`<backend> [--download]`); adding a backend is
  `install.py --backend <b>`, or `iqcc_setup.py --update --backend <b>` when its
  hardware needs nodes the checkout lacks.
- The environment bootstrap no longer sets `QUAM_STATE_PATH` (and unsets an inherited
  one); the active project provides the state path.
- **Migration:** `iqcc_setup.py --update` converts a single-backend checkout: its
  backend becomes a project (same state, data, token) and stays active; nothing is
  re-downloaded. Run it twice and the second run is a no-op.
- Learn (`environment=learn`) is unchanged and still single-backend.
- Added `00_start_here.ipynb`, `01_workflow.ipynb`, `01_workflow_marimo.py`.
- Repo commit: `bc62a2c`.

## Earlier (v0.1.x)

- Dependency bump: quam-builder v0.7.0, qualibration-libs v0.3.2, qualibrate 2.0.0,
  qm-qua 1.5.0, iqcc-cloud-client 0.22.0 (`8cb9876`).
- IQCC token verified against the cloud at install; `--update` defaults to the newest
  tagged version; saved tokens reused; `--update` stops on conflict markers
  (`abac4f7`, `a0599ae`).
- Public distribution via `iqcc-starter` and `iqcc_setup.py` / `iqcc_learn_setup.py`.
