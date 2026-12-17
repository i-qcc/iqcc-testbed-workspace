---
name: workspace-backends
description: Backends in this IQCC calibration workspace — which backend is active, switching or adding a backend, where each backend's QUAM state, wiring and run data live, and reading state values (T1, frequencies, active qubits). Read-only on state; anything that changes state.json goes through the update-state skill.
---

# Backends and where things live

## The one fact everything follows

A workspace holds one **qualibrate project per backend**. The **active project** decides:

| What | Where |
|---|---|
| QUAM state the nodes load and save | `config/quam-state/<backend>/state.json` + `wiring.json` |
| Run output | `data/<backend>/<date>/#<id>_<node>_<time>/` |
| QUAM class (`from config.quam_builder import Quam`) | backend → hardware map in `config/quam_builder/__init__.py` |

Nodes, notebooks, the marimo app and the `qualibrate` web app all follow the active project. Nothing
else selects the backend: no env var, no argument to `Quam.load()`.

## Commands

```
uv run python user_scripts/switch_backend.py              # list backends + show the active one
uv run python user_scripts/switch_backend.py <backend>    # switch
uv run install.py --backend <backend>                     # add a backend whose hardware the workspace already has
```

The list also shows `demo_project`, qualibrate's built-in project. It isn't a backend, so ignore it.
The `qm - INFO Starting session` log line on every command is normal.

Switching changes what every node runs on, so ask before switching on your own initiative.
`switch_backend.py <backend> --download` also overwrites that backend's state: that belongs to the
`update-state` skill, so don't use it here.

Print the active project and its state folder (use this instead of guessing paths):

```
uv run python -c "from qualibrate_config.resolvers import get_qualibrate_config, get_qualibrate_config_path; from qualibrate.core.config.resolvers import get_quam_state_path; c = get_qualibrate_config(get_qualibrate_config_path()); print(c.project, get_quam_state_path(c))"
```

## Adding a backend

- **Same hardware as one you have:** `uv run install.py --backend <backend>`. It asks for that
  backend's IQCC token and downloads its state, but only if the backend has no local state yet.
  Install never overwrites existing state, so re-running it is safe.
- **Different hardware:** the workspace also needs that hardware's nodes, and only the setup
  script can render them. Run it from the folder that *contains* the workspace:
  ```
  uv run https://raw.githubusercontent.com/i-qcc/iqcc-testbed-workspace/cloud/iqcc_setup.py --update <workspace-folder> --backend <backend>
  ```
  `install.py` prints exactly this command when the nodes are missing.

Hardware per backend: `config/backends.toml` (`[hardware]`, for backends added as
`--backend <name>:<hardware>`) if it lists the backend, else the `BACKEND_TO_FEATURES` dict in
`config/quam_builder/__init__.py`; `from config.quam_builder import HARDWARE` gives the active one. A
backend on neither list is added with `uv run install.py --backend <name>:<fixed_freq|tunable_transmon|tunable_coupler>`
(it must be hardware the workspace has nodes for). A node
written for other hardware than the active backend's fails when it runs, so check the active
backend before blaming a node.

## Reading state

`state.json` is large: don't read it whole. Either load it through QUAM and print the field you need:

```
uv run python -c "from config.quam_builder import Quam; m = Quam.load(); print({n: (m.qubits[n].T1, m.qubits[n].f_01) for n in m.active_qubit_names})"
```

or pull one JSON path with a few lines of `json` in `uv run python -c`. Qubit names are
backend-specific (e.g. `qA1`), so take them from `active_qubit_names` (pairs:
`active_qubit_pair_names`, e.g. `qA2-qA1`) and don't guess. QUAM resolves references such as
`"#./inferred_intermediate_frequency"` when you load it, so read derived values through QUAM, not
the raw JSON. Values are SI (s, Hz, V).

Loading reads only. Never call `.save()` on a loaded machine from here. To change a value, or to
bring in cloud state, use the `update-state` skill.

## Never

- Set or export `QUAM_STATE_PATH` or `PROJECT_NAME`. The bootstrap unsets them, and if one leaked
  through it would override the active project.
- Hand-edit `config/qualibrate/**/config.toml`. Use `switch_backend.py`, `qualibrate project ...`
  or `install.py`.
- Read or print `~/.config/iqcc_cloud/config.toml`: it holds the user's API tokens.
- Read `data/` run contents unless a task needs one specific file.
- Run nodes against hardware without the user asking.
