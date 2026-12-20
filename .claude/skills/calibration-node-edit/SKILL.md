---
name: calibration-node-edit
description: Modify an existing calibration node in this IQCC calibration workspace — change a sweep, pulse sequence, fit, plot, parameter, or state update. Routes each kind of change to the one file that owns it instead of exploring the repo.
---

# Editing a calibration node

Every node is a thin script in `calibrations/` delegating to a package in `calibration_utils/`.
Each kind of change has exactly one owner file. Find the owner in the table, read only that file
(plus the node script when the table says so), edit, verify. Do not read the whole package, and do
not survey sibling nodes.

## Locate the pair first

Node script → package map (names often differ — use this, don't guess). A workspace contains only
the nodes for its backends' hardware: rows marked FT exist only with a flux-tunable backend, TC
only with a tunable-coupler backend, FF only with a fixed-frequency one. A missing file is expected,
not a bug.

| Node script | Package in `calibration_utils/` |
|---|---|
| `00_hello_qua.py` | `hello_qua` |
| `01b_time_of_flight_mw_fem.py` | `time_of_flight_mw` |
| `02a_resonator_spectroscopy.py` | `resonator_spectroscopy` |
| `02b_resonator_spectroscopy_vs_power.py` | `resonator_spectroscopy_vs_amplitude` (+ `resonator_spectroscopy_common`) |
| `02c_resonator_spectroscopy_vs_flux.py` (FT) | `resonator_spectroscopy_vs_flux` |
| `02d_resonator_spectroscopy_vs_coupler_flux.py` (TC) | `resonator_spectroscopy_vs_coupler_flux` |
| `02d_wide_spectroscopy.py` | `wide_spectroscopy` |
| `03a_qubit_spectroscopy.py` | `qubit_spectroscopy` |
| `03b_qubit_spectroscopy_vs_flux.py` (FT) | `qubit_spectroscopy_vs_flux` |
| `03c_qubit_spectroscopy_vs_coupler_flux.py` (TC) | `qubit_spectroscopy_vs_coupler` |
| `04a_rabi_chevron.py` | `rabi_chevron` |
| `04b_power_rabi.py` | `power_rabi` |
| `05_T1.py` | `T1` |
| `06a_ramsey.py` | `ramsey` |
| `06b_echo.py` | `T2echo` |
| `07_iq_blobs.py` | `iq_blobs` |
| `08a_readout_frequency_optimization.py` | `readout_frequency_optimization` |
| `08b_readout_power_optimization.py` | `readout_power_optimization` |
| `09a_ramsey_vs_flux_calibration.py` (FT) | `ramsey_versus_flux_calibration` |
| `10b_drag_calibration_180_minus_180.py` | `drag_calibration_180_minus180` |
| `11a_single_qubit_randomized_benchmarking.py` | `single_qubit_randomized_benchmarking` |
| `11b_single_qubit_randomized_benchmarking_interleaved.py` | `single_qubit_randomized_benchmarking_interleaved` |
| `23b_readout_quantum_efficiency.py` | `readout_quantum_efficiency` |
| `30_cz_iswap_flux_bootstrap.py` (FT) | `cz_iswap_flux_bootstrap` |
| `32a_cz_leakage_amplification.py` (FT) | `cz_leakage_amp` |
| `37a_two_qubit_standard_rb.py`, `37b_two_qubit_interleaved_cz_rb.py` | `two_qubit_rb` (shared; many modules — read only the one the node imports from) |
| `80_…`/`81_…graph_*_flux_tunable_transmon.py` (FT), `90_…`/`91_…graph_*_fixed_frequency_transmon.py` (FF) | none — these are calibration graphs (bring-up / retuning) |

For a node not in the table (added later), open the script and take its `from calibration_utils.<pkg>`
import line — that, not the filename, names the package.

## Routing table

| Change | Owner | Also touch |
|---|---|---|
| Add/rename/redefault a node parameter | the package's `parameters.py` (`NodeSpecificParameters`) | the node's `create_qua_program` if it's swept |
| Sweep range, step, or axis | node script `create_qua_program` (`sweep_axes`) | `parameters.py` if the bounds are parameters |
| Pulse sequence / QUA body | node script `create_qua_program` only | — |
| Stream processing / buffering | node script `create_qua_program`, `stream_processing` block | — |
| Raw-data preprocessing (IQ to V, rescaling) | `analysis.py` → `process_raw_dataset` | — |
| Fit model or fitted quantity | `analysis.py` → `fit_raw_data` + `_extract_relevant_fit_parameters` | the Fit dataclass; `plotting.py` if plotted |
| Success criteria / thresholds | `analysis.py` → `_extract_relevant_fit_parameters` (`success_criteria`) | — |
| Logged result text | `analysis.py` → `log_fitted_results` | — |
| Anything visual | `plotting.py` (pair nodes: grid from `calibration_utils/pair_grid.py`) | — |
| What gets written into QuAM | node script `update_state` | — |
| New public name used by the node | `__init__.py` (`__all__` too) | — |
| Add node to / change a calibration graph | the `80_`/`81_` (flux-tunable) or `90_`/`91_` (fixed-frequency) graph script (`nodes` dict of `library.nodes["<name>"].copy(name=..., **params)`, and `connectivity`) | — |
| Debug-only override of qubits/params | node script `custom_param` — never the `Parameters()` defaults | — |

## Never read

- `.venv/`, `**/__pycache__/`, `uv.lock`.
- `data/`, `logs/` — run outputs.
- `config/quam-state/` — large `state.json`/`wiring.json`; grep for the one key you need instead.
- `_build_assets/`, `install.py` — environment plumbing.
- No repo-wide `Glob`/`Grep` across `calibrations/` or `calibration_utils/` to compare against other
  nodes. If a comparison is genuinely needed, read one named sibling and say why.

## Rules that keep edits consistent

- Preserve the run_action order and the `skip_if` guards; changing them silently breaks the
  simulate / execute / `load_data_id` routing.
- Keep the node construction as `QualibrationNode[Parameters, Quam](name=..., description=...,
  parameters=Parameters(), machine=Quam.load())` with `Quam` from `config.quam_builder`.
- Keep `update_state` inside `with node.record_state_updates():`, skipping qubits whose outcome is
  `"failed"`, and writing SI units.
- A new fitted quantity means four coordinated spots: the Fit dataclass, the coord assignment in
  `_extract_relevant_fit_parameters`, `log_fitted_results`, and the plot annotation.
- New dataset coords carry `attrs={"long_name": ..., "units": ...}`.
- Renaming a node means updating `node.name`, the filename, and every `library.nodes["..."]`
  reference in the graph scripts (`80_`/`81_`/`90_`/`91_`).
- If the node's `description` lists **State update:** fields, keep it in sync with `update_state`.
- Deviation from a sibling node's structure is not itself a bug — flag it only if it breaks one of
  the invariants above.
- These files come from the iqcc-starter template: edits to them may conflict on the next
  `copier update`. Don't avoid needed edits for that reason, but mention it when the edit is large.

## Verify

- Lint once, scoped to the touched files. `ruff` is not a project dependency here: use
  `uvx ruff check <paths>`, falling back to `uv run python -m py_compile <paths>`. No before/after baseline.
- Confirm imports still resolve: every name the node imports is exported from the package `__init__.py`.
- For fit or plot changes, suggest a `node.parameters.load_data_id` replay rather than a
  hardware run; for QUA changes, suggest `simulate = True` first. Do not run against hardware.
