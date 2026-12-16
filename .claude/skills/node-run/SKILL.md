---
name: node-run
description: Run a calibration node or graph on hardware in this IQCC calibration workspace through the Qualibrate runner — submit, watch status (queued / executing / analysing), stop, and report results and state updates. Use whenever the user asks to run, execute, launch, or re-run a node or graph, or asks whether a run is waiting or executing.
---

# Running nodes and graphs

Every run goes through the Qualibrate runner (the `qualibrate start` server, the same one
behind the web app) using `node_run.py` in this folder. Runs are headless: figures are saved
to the run folder, never shown, so nothing blocks.

All commands, from the workspace root: `uv run python .claude/skills/node-run/node_run.py <cmd>`.
Override the server with `QUALIBRATE_URL` (default `http://127.0.0.1:8001`).

Runs go to the **active backend** (qualibrate project): its QUAM state, its hardware, its
`data/<backend>/` folder. Say which backend before submitting; switching is `workspace-backends`.

## Never
- Run `python calibrations/X.py` directly, or import a node to call `.run()`.
- Read a node script to learn its parameters — use `info`.
- Start the runner without asking. Retry a failed run. Debug a failure on your own
  (hand it to `workspace-troubleshoot`, or `calibration-node-analysis` for a bad fit).
- Read `state.json` whole to see what changed — `result` lists the updates.

## Procedure
1. **Runner check** — `ping`. On `RUNNER_DOWN`, stop and ask the user (AskUserQuestion):
   - *They start it in a visible terminal* (recommended): `uv run qualibrate start` in the
     workspace root, then tell you.
   - *You start it in the background*: Bash `run_in_background` with
     `uv run qualibrate start > <scratchpad>/qualibrate.log 2>&1`, then `ping` until `UP`.
   Ask once per session. The runner follows the project that was active when it started;
   if the backend was switched since, the user restarts it.
2. **Parameters** — only if the user's overrides need checking: `info node <name>` /
   `info graph <name>`. Names are the script names without `.py` (e.g. `05_T1`).
   Pass only overrides: `-p qubits='["qA1","qA2"]' -p num_shots=500`
   (values are JSON-parsed) or `--json '{...}'`. Graph per-node overrides go in
   `--json '{"parameters": {...}, "nodes": {"<node>": {...}}}'`.
3. **Submit** — `node <name> ...` or `graph <name> ...`.
   `BUSY` → report what's running and stop (don't queue).
4. **Graph notice** — as soon as a graph is submitted, tell the user in one line:
   "⚠️ Graph `<name>` is running and will write its calibration results to the QUAM
   state as each node finishes." Graphs update state by design; don't ask, don't block.
5. **Watch** — Monitor (or Bash `run_in_background`) on `watch --interval 30`. It prints a
   line only on change and exits on `finished / error / aborted / skipped`. Relay changes in
   one short line each, e.g. `06a_ramsey: queued → executing`, `graph 3/7 executing`.
   Don't poll `status` in a loop yourself; use `status` only when the user asks.
   `phase` comes from the last log lines: `queued` = waiting in the IQCC cloud queue,
   `executing` = on hardware, `analysing`, `saving`; plain `running` = phrase not recognised.
6. **Report** — `result`, then summarise:
   - status, run id (`idx`) → `data/<backend>/<date>/#<idx>_<node>_<time>/`, duration;
   - per-qubit outcomes;
   - **node**: proposed `state_updates` as a table (key, old → new). A single node runs
     interactively, so nothing is written to state unless the user says to accept;
     then `accept <key> ...`.
   - **graph**: per-node history and the state values it changed (already written).
   - On request, show one figure PNG from the run folder (Read it; don't open a viewer).
   Local state now differs from the cloud; pulling cloud state later is `update-state`
   (its three-way sync keeps these local changes).
7. **Errors** — show the error message from `result` and hand back. No retry, no fix.
8. **Stop** — only when the user asks: `stop`.

## If a route is missing
`node_run.py` finds routes in `/openapi.json` by handler name (`submit_node_run`,
`submit_workflow_run`, `get_last_run`, `get_workflow_status`, `get_execution_history`,
`check_running`, `get_output_logs`, `stop_running`, `state_updated`, `get_node`,
`get_graph`). If one fails, run `routes` once and fix the name/param mapping in
`node_run.py` — don't hand-craft curl calls.
