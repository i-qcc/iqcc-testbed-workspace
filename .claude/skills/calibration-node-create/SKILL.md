---
name: calibration-node-create
description: Create a new QUAlibrate calibration node in this IQCC calibration workspace (rendered from the iqcc-starter template) — the numbered script under calibrations/ plus its matching package under calibration_utils/. Use whenever a new node, experiment, or measurement is being added.
---

# Creating a calibration node

Every node in this workspace has one fixed shape. Do NOT explore to discover that shape — it is
documented here, and the read budget below is sufficient.

If the node already exists in the public qua-libs repo, import it with the `node-import` skill
instead of writing it.

## Read budget (do not exceed without saying why)

Read exactly these, once:

1. `calibrations/05_T1.py` — the canonical node script.
2. `calibration_utils/T1/parameters.py`, `analysis.py`, `plotting.py`, `__init__.py` — the canonical package.
3. **One** shape-matched sibling from the table below, only if the new node's shape differs from T1.

| New node's shape | Shape-matched sibling to read |
|---|---|
| 1D sweep, exponential/decay fit | none — T1 is enough |
| 1D sweep, damped-oscillation fit | `calibration_utils/ramsey/` |
| 1D amplitude sweep, oscillation fit | `calibration_utils/power_rabi/` |
| 2D sweep (freq × time/amp) | `calibration_utils/rabi_chevron/` |
| Frequency sweep + resonance fit | `calibration_utils/resonator_spectroscopy/` |
| Sweep vs. flux | `calibration_utils/qubit_spectroscopy_vs_flux/` ¹ |
| Qubit **pair** node | `calibration_utils/cz_leakage_amp/` + `calibrations/32a_cz_leakage_amplification.py` ¹ (plots via `calibration_utils/pair_grid.py` → `QubitPairGrid`) |
| IQ blobs / state discrimination | `calibration_utils/iq_blobs/` |
| Randomized benchmarking | `calibration_utils/single_qubit_randomized_benchmarking/` |
| Readout optimization | `calibration_utils/readout_frequency_optimization/` |

¹ Present only when the workspace includes a flux-tunable backend. If it's missing, the workspace
was set up for fixed-frequency hardware only: for a pair node read `calibration_utils/pair_grid.py`
alone and follow T1 for the rest; say so to the user.

### Never read

- `.venv/`, `**/__pycache__/`, `uv.lock`.
- `data/`, `logs/` — run outputs.
- `config/quam-state/` — `state.json`/`wiring.json` are large; if you need a field name, grep for
  that one key instead of reading the file.
- `_build_assets/`, `install.py` — environment plumbing, irrelevant to nodes.
- `calibration_utils/two_qubit_rb/` — large, special-purpose; not a template.
- Do not run `Glob`/`Grep` across `calibrations/` or `calibration_utils/` to "see how others do it."
  One `ls` of a single directory is fine; a repo-wide sweep is not.

## Before writing: confirm these five things

If the user's request does not already answer them, ask all of them in one go (do not ask one at a time):

1. Experiment name (snake_case — becomes the `calibration_utils/` folder name).
2. Numeric prefix / where it sits in the calibration sequence.
3. Sweep axes and their units.
4. Single qubit or qubit pair.
5. Which QuAM state fields `update_state` writes (or none).

## Steps

1. **Pick the prefix.** `ls calibrations/` and choose the next free/logical number+letter for the
   stage it belongs to. `80_`/`81_` are calibration *graphs*, not nodes — don't put nodes there.
   Prefer a prefix the iqcc-starter template is unlikely to use later (`copier update` would
   conflict on an identical filename).

2. **Create the `calibration_utils/<name>/` package** with four files:

   - `parameters.py` — imports exactly as in T1:
     ```python
     from qualibrate import NodeParameters
     from qualibrate.core.parameters import RunnableParameters
     from qualibration_libs.parameters import QubitsExperimentNodeParameters, CommonNodeParameters
     ```
     then a `NodeSpecificParameters(RunnableParameters)` holding only the node-specific fields
     (each with a default and a docstring line), then:
     ```python
     class Parameters(
         NodeParameters,
         CommonNodeParameters,
         IdleTimeNodeParameters,          # only for a time sweep
         NodeSpecificParameters,
         QubitsExperimentNodeParameters,  # or QubitPairExperimentNodeParameters
     ):
         pass
     ```
     Available from `qualibration_libs.parameters`: `CommonNodeParameters`,
     `IdleTimeNodeParameters`, `QubitsExperimentNodeParameters`,
     `QubitPairExperimentNodeParameters`, `get_qubits`, `get_qubit_pairs`,
     `get_idle_times_in_clock_cycles`.

   - `analysis.py` — a `@dataclass` Fit class with the fitted values, their errors, and a
     `success: bool`; `process_raw_dataset(ds, node)` (calls `convert_IQ_to_V` unless
     `use_state_discrimination`); `fit_raw_data(ds, node)` returning a tuple of the fit dataset and
     a dict of qubit name to Fit; a private `_extract_relevant_fit_parameters(fit, node)` that
     assigns fitted values as coords with `attrs={"long_name": ..., "units": ...}` and a `success`
     coord from explicit criteria; `log_fitted_results(ds, log_callable=None)` logging one
     `--> SUCCESS!` / `--> FAIL!` line per qubit. Fitting helpers come from
     `qualibration_libs.analysis` (e.g. `fit_decay_exp`, `fit_oscillation`).

   - `plotting.py` — `plot_raw_data_with_fit(ds, qubits, fits)` building a
     `QubitGrid(ds, [q.grid_location for q in qubits])` (from `qualibration_libs.plotting`),
     looping with `grid_iter`, delegating to `plot_individual_data_with_fit(ax, ds, qubit, fit)`,
     setting `suptitle`, `set_size_inches(15, 9)` and `tight_layout()`, returning `grid.fig`.
     For pair nodes use `QubitPairGrid` / `grid_pair_names` from `calibration_utils.pair_grid`.

   - `__init__.py` — re-export exactly the names the node script imports, and list them in `__all__`.

3. **Create the node script** `calibrations/<NN>_<name>.py` with `# %%` cell markers. Imports
   follow `05_T1.py`; in particular the machine class is `from config.quam_builder import Quam`
   (never import a concrete QuAM class from `quam_builder` directly). Node construction passes the
   machine in the constructor:
   ```python
   node = QualibrationNode[Parameters, Quam](
       name="<NN>_<name>",
       description=description,
       parameters=Parameters(),
       machine=Quam.load(),
   )
   ```
   The `description` docstring covers the physics, **Prerequisites:** (node numbers that must have
   run) and **State update:** (fields written). Then the run_actions in this exact order:

   | run_action | `skip_if` |
   |---|---|
   | `custom_param` | `node.modes.external` |
   | `create_qua_program` | `node.parameters.load_data_id is not None` |
   | `simulate_qua_program` | `load_data_id is not None or not node.parameters.simulate` |
   | `execute_qua_program` | `load_data_id is not None or node.parameters.simulate` |
   | `load_data` | `node.parameters.load_data_id is None` |
   | `analyse_data` | `node.parameters.simulate` |
   | `plot_data` | `node.parameters.simulate` |
   | `update_state` | `node.parameters.simulate` |
   | `save_results` | none — always runs |

   Keep the T1 QUA-program conventions: `node.machine.declare_qua_variables()`, loop
   `for multiplexed_qubits in qubits.batch():`, `node.machine.initialize_qpu(target=qubit)`,
   `qubit.reset(node.parameters.reset_type, node.parameters.simulate, log_callable=node.log)`,
   `align()` barriers between reset / manipulation / readout, and execution inside
   `qm_session(qmm, config, timeout=node.parameters.timeout)` with `XarrayDataFetcher` +
   `progress_counter`. Pair nodes use `get_qubit_pairs(node)` and store
   `node.namespace["qubit_pairs"]`.

4. **Register in a graph** only if the user asked for it. Graphs here are scripts, not a
   `graphs/` folder: `80_`/`81_calibration_graph_*_flux_tunable_transmon.py` (flux-tunable) or
   `90_`/`91_calibration_graph_*_fixed_frequency_transmon.py` (fixed-frequency) — bring-up and
   retuning; only those for this workspace's hardware are present. Add
   `"<key>": library.nodes["<NN>_<name>"].copy(name="<key>", ...)` to `nodes` and an edge to
   `connectivity`.

## Invariants to check before reporting done

- `node.name` equals the filename stem and is unique: grep for that exact `name="..."` string under
  `calibrations/` and confirm only the new file matches.
- Sweep axes registered as `node.namespace["sweep_axes"]` with `long_name` and `units` attrs
  (plus the `"qubit"` / `"qubit_pair"` axis).
- `analyse_data` sets `node.outcomes` from `fit_result["success"]`.
- `update_state` is wrapped in `with node.record_state_updates():` and `continue`s on
  `node.outcomes[q.name] == "failed"`.
- State is written in SI (e.g. a ns dataset value times `1e-9` into `q.T1`).
- Every name the node imports from its `calibration_utils` package is exported in `__init__.py`.
- Lint once, scoped to the touched files. `ruff` is not a project dependency here, so use
  `uvx ruff check <paths>`; if that is unavailable, fall back to
  `uv run python -m py_compile <paths>`. Never a before/after comparison.

Do not execute the node against hardware. Offer the `simulate=True` path or a
`load_data_id` replay instead, and let the user run it.
