---
name: node-import
description: Import a calibration node from the public qua-libs repository (qualibration_graphs/superconducting) into this IQCC calibration workspace — fetch the node and every calibration_utils package it needs, adapt its imports to the workspace, place it, and check that it loads. Use when the user wants a node or graph that exists in qua-libs but not here, or asks which qua-libs nodes are available.
---

# Importing a node from qua-libs

Upstream: `github.com/qua-platform/qua-libs`, folder `qualibration_graphs/superconducting`
(public, no credential). All the mechanics live in `node_import.py` in this folder, run from the
workspace root:

```
uv run python .claude/skills/node-import/node_import.py list [filter] [--ref REF]
uv run python .claude/skills/node-import/node_import.py import <node> [--ref REF] [--dry-run] [--overwrite]
```

`--ref` is a qua-libs branch or tag (default `main`). `<node>` is the file stem
(`06c_dynamical_decoupling`) or a unique part of it.

What `import` does, so you don't redo it by hand:
- takes the node plus every `calibration_utils.*` package it imports, transitively;
- applies this workspace's only adaptations: `from quam_config import Quam` →
  `from config.quam_builder import Quam` (the machine class of the active backend), and
  `quam_config.instrument_limits` → `calibration_utils.instrument_limits`;
- writes flat: `calibrations/<node>.py`, `calibration_utils/<package>/`;
- never changes an existing file unless `--overwrite` is given (and refuses even then if that file
  has uncommitted changes, so it can be undone with git);
- verifies: compiles the files, imports the packages, prints the active backend's hardware, and
  checks the node appears in the qualibrate library.

## Do not
- Copy files from qua-libs by hand, or edit imports yourself: the script does both.
- Explore `calibrations/` / `calibration_utils/` or clone qua-libs to look around. `list` is the catalogue;
  after importing, read only the new node file's docstring.
- Change `pyproject.toml` (dependency pins). It is managed by the template; bumping it yourself
  causes conflicts on the next workspace update. See "Version mismatch" below.
- Run the node on hardware. That is the `node-run` skill, and only when the user asks.

## Steps
1. **Find the node.** If the user didn't name an exact file, run `list <word>` and confirm the
   choice with them. `*` marks nodes the workspace already has; for those, say so and stop unless
   they want the upstream version (see step 3, `differs`).
2. **Dry run.** `import <node> --dry-run`. Each file is listed as:
   - `new`: will be written.
   - `same`: already here, identical; untouched.
   - `differs`: already here with different content (another qua-libs version, or the user's edits).
   - `local`: a module this workspace provides itself (e.g. `instrument_limits`); fine.
3. **If anything `differs`**, the script writes nothing. Show the user the list and explain the
   choice: a shared package (e.g. `common_utils`, a sibling node's package) is also used by nodes
   they already have, so replacing it can change or break those. Options:
   - Import from a qua-libs tag closer to the workspace (`--ref <tag>`) so the files match; or
   - `--overwrite`, after committing (`git add -A && git commit -m "before importing <node>"`),
     then check the other nodes using that package still load (step 5 does this for the library).
   Never pick `--overwrite` without the user's OK.
4. **Import.** `import <node>` (plus the chosen option). Report the files written and the upstream
   commit it prints.
5. **Check the result** from the `verify:` block:
   - `library: <name> found` → the node loads.
   - `IMPORT ...` or `LIBRARY ...` → see "Failures" below.
   - **Hardware fit:** read the new node's docstring (description and **Prerequisites**). If it
     uses flux (`z` line, flux points, `vs_flux`) or tunable couplers while the active backend's
     hardware is `fixed_freq`, or couplers while it is `tunable_transmon`, tell the user it will
     fail on this backend (it may still work on another one; see `workspace-backends`).
   - **Prerequisites:** list the nodes it says must run first that are not in `calibrations/`.
   - `GRAPH ...` (graph scripts): the nodes it lists are missing; offer to import each one.
6. **Suggest committing** the new files, with the upstream commit in the message, e.g.
   `git add calibrations calibration_utils && git commit -m "Import 06c_dynamical_decoupling from qua-libs <sha>"`.
   Then offer a `simulate=True` run or a `node-run` run; don't start either unprompted.

## Failures
- **`ImportError` / `AttributeError` naming `qualibration_libs`, `quam_builder`, `quam` or `qualibrate`**
  (`IMPORT ...` line, or when loading the node): **version mismatch**. The node needs a newer
  library than this workspace pins. Don't patch the node or bump `pyproject.toml`. Tell the user and
  give them two options: update the workspace (`workspace-update`; newer templates bump the pins), or
  re-import from an older qua-libs tag (`--ref`) that matches the pinned versions (they're in
  `pyproject.toml`).
- **`uses quam_config in a way this workspace has no equivalent for`**: the node needs a
  qua-libs module this workspace doesn't have. Nothing was written. Report the line; don't work around it.
- **`imported but exists neither upstream nor here`**: an upstream bug or a moved package. Nothing
  was written; try another `--ref`.
- **`LIBRARY ... not in the qualibrate library`**: the node failed to load. See why with
  `uv run python -c "from qualibrate import QualibrationLibrary; QualibrationLibrary.get_active_library()"`
  (qualibrate logs each node that fails to load, with the error). Never run the node file itself
  to debug it: that executes the node, on hardware.
- **`git clone failed`**: no network or GitHub blocked; for certificate errors see `workspace-troubleshoot`.

## Later
- An imported node is the user's own file. If a later template version ships a node with the same
  file name, the workspace update reports it as a file that "existed in your checkout before the
  template shipped them"; `workspace-update` handles that case (usually: take the template's version).
- Re-importing to pick up upstream fixes is the same command; files the user edited show as
  `differs`, so their edits are never silently lost.
