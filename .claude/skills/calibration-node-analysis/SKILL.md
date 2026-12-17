---
name: calibration-node-analysis
description: Iterate on the analysis, fitting, or plotting of a calibration node in this IQCC calibration workspace — debugging a bad fit, changing a fit model, adjusting success criteria, or replaying a stored dataset via load_data_id without touching hardware.
---

# Analysis and fit iteration

Analysis work touches two files: the node's `analysis.py` and `plotting.py` under
`calibration_utils/<pkg>/`. The node script is read only to confirm which package it imports and
what `update_state` consumes. Nothing else needs reading — do not survey other nodes' fits to find
a model. (Node → package names differ; the map is in the `calibration-node-edit` skill, or take the
`from calibration_utils.<pkg>` line in the node script.)

## The iteration loop (no hardware)

1. Ask the user for a `load_data_id` from a run that shows the problem, if they haven't given one.
   Runs are stored per backend as `data/<backend>/<date>/#<id>_<node_name>_<time>/` — the number
   after `#` is the id. Listing one date folder to find it is fine; don't read the run contents
   unless asked.
2. Setting `node.parameters.load_data_id` (in `custom_param`, or as a parameter override in
   `01_workflow.ipynb` / `01_workflow_marimo.py`) routes through `load_data`, skipping
   `create_qua_program` / `execute_qua_program` entirely — the dataset is replayed from storage.
   Make sure the active backend (`user_scripts/switch_backend.py`) is the one the run was taken on.
3. Edit `analysis.py` / `plotting.py`, then the `analyse_data` and `plot_data` cells get re-run.
4. The user runs the cells; report what to look at. Do not run against hardware, and do not attempt
   a QOP connection.

If the symptom is in the QUA program rather than the fit, that is `simulate = True` →
`simulate_qua_program`, and belongs to the node script, not here (see `calibration-node-edit`).

## The data contract

| Object | Where it lives | What it is |
|---|---|---|
| `node.results["ds_raw"]` | set by `execute_qua_program` or `load_data` | raw xarray dataset, dims from `node.namespace["sweep_axes"]`; `I`/`Q`, or `state` when `use_state_discrimination` |
| `node.results["ds_fit"]` | returned by `fit_raw_data` | `ds_raw` merged with `fit_data`, plus fitted values as coords |
| `node.results["fit_results"]` | dict of qubit name to `asdict(Fit)` | per-qubit dataclass, always including `success: bool` |
| `node.outcomes` | set in `analyse_data` | qubit name to `"successful"` or `"failed"`, read by `update_state` |

`process_raw_dataset` calls `convert_IQ_to_V(ds, node.namespace["qubits"])` when state
discrimination is off. Fitted quantities become coords via `assign_coords`, each with
`attrs={"long_name": ..., "units": ...}`. Datasets carry hardware units (ns, Hz); conversion to SI
happens in the node's `update_state`, not in `analysis.py`.

## Fit helpers

Prefer the shared helpers in `qualibration_libs.analysis` over a hand-rolled `scipy.optimize` call
(this workspace has no repo-local fitting module):

- `fitting.py` — `fit_decay_exp`, `fit_oscillation`, `fit_oscillation_decay_exp`, … (signature
  `(da, dim)`).
- `lmfit_fits.py` — `fit_line`, `fit_lorentzian`, `fit_gaussian2d`: take a DataArray plus the dim
  and return a Dataset (`<param>`, `<param>_err`, `redchi`, `rsquared`, `best_fit`); optional
  `weights`, `fixed_values` and `x` can be DataArrays.
- `models.py`, `guess.py`, `feature_detection.py` (`peaks_dips`) — model functions, initial guesses,
  peak finding.

Check the installed `qualibration_libs/analysis/__init__.py` for the exact exported name before
inventing one — that one file, not the whole package. Locate it with
`uv run python -c "import qualibration_libs.analysis as m; print(m.__file__)"` (the `.venv` layout
differs between Windows and macOS/Linux and between Python versions).

A `fitting.py` fit returns a `fit_data` DataArray indexed by a `fit_vals` coord (`"a"`, `"offset"`,
`"decay"`, and paired entries such as `"decay_decay"` for the covariance diagonal). Derive errors
from those, as `calibration_utils/T1/analysis.py` does:
`tau_error = -tau * sqrt(fit_data.sel(fit_vals="decay_decay")) / fit_data.sel(fit_vals="decay")`.

## Success criteria

Every node decides `success` explicitly in `_extract_relevant_fit_parameters` — typically a physical
sanity bound plus a relative-error bound:

```python
success_criteria = (tau.data > 16) & (tau_error.data / tau.data < 1)
fit = fit.assign_coords(success=("qubit", success_criteria))
```

When a fit "fails" for a good qubit, check the criteria before the model — an over-tight bound is
the more common cause. Never loosen a criterion to make a run pass without saying so explicitly.

## Debugging a bad fit, in order

1. Plot the raw data for the failing qubit — is the signal there at all? A flat or noise-only trace
   is an acquisition problem, not a fit problem.
2. Check the sweep axis range against the expected scale (idle times far shorter than T1, a
   frequency window off resonance).
3. Check initial guesses / bounds in the fit helper.
4. Check the `success_criteria` bounds.
5. Only then change the fit model.

## Never read

- `.venv/` (except the one `qualibration_libs/analysis` file named above), `**/__pycache__/`, `uv.lock`.
- `data/` run contents and `logs/` — list a folder to find an id, don't read the files.
- `config/quam-state/` — large state/wiring JSON.
- No repo-wide `Glob`/`Grep` hunting for a fit model; consult the helper modules named above.

## Finish

- Keep the four coordinated spots in sync when a fitted quantity changes: the Fit dataclass,
  the coord assignment, `log_fitted_results`, and the plot annotation.
- Lint once, scoped to the touched files: `uvx ruff check <paths>` (ruff isn't a project
  dependency), falling back to `uv run python -m py_compile <paths>`.
- Report what changed and which `load_data_id` to replay to confirm it.
