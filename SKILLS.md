# AI assistant skills

This workspace ships skills for AI coding assistants in `.claude/skills/`.
[Claude Code](https://claude.com/claude-code) and [Cursor](https://cursor.com) both load them
automatically, so you don't have to set anything up. Just describe what you want in plain words.
The assistant picks the matching skill, or you can name one (in Claude Code: `/<skill-name>`).

| Skill | What it does | Ask for example |
|---|---|---|
| `calibration-node-create` | Adds a new calibration node: the numbered script in `calibrations/` and its package in `calibration_utils/`, following the same shape as the existing nodes. | "Add a node that sweeps the readout length." |
| `calibration-node-edit` | Changes an existing node (sweep, pulse sequence, parameter, fit, plot, state update), going straight to the one file that owns the change. | "Make the T1 sweep go up to 200 µs." |
| `node-import` | Imports a node (or graph) from the public [qua-libs](https://github.com/qua-platform/qua-libs) repository, with the `calibration_utils` packages it needs, adapts it to this workspace, and checks it loads. It never changes files you already have unless you agree. | "Which qua-libs nodes don't I have?" · "Import the dynamical decoupling node." |
| `calibration-node-analysis` | Debugs or improves a node's fit and plots by replaying a stored run (`load_data_id`), without touching hardware. | "Why does the Ramsey fit fail on qA3 in run #412?" |
| `node-run` | Runs a node or graph on hardware through the Qualibrate runner, follows it (queued / executing / analysing), and reports the results and proposed state updates, which it writes only if you accept them. Graphs write their updates as they go. | "Run T1 on qC2 with 500 shots." · "Is my run still queued?" |
| `workspace-backends` | Shows the active backend, switches or adds backends, tells you where state and run data live, and reads state values. It never changes state. | "Switch to my other backend." · "What's the T1 of every active qubit?" |
| `update-state` | Every change to your local state: merges in the latest cloud state (showing what changed on each side and applying your choices), downloads a clean copy only after showing what you'd lose, sets single values by hand, and manages `.sync_keep` pins and backups. | "Pull the latest cloud state but keep my readout tuning." · "Set qA2's T1 to 30 µs." |
| `workspace-update` | Updates the workspace to a newer template version: shows what's new, runs the update (optionally adding a backend that needs new nodes), helps resolve merge conflicts, and checks the result. Your edits and local state are kept. | "Is there a newer version of the workspace? Update it." |
| `workspace-troubleshoot` | Diagnoses failures in setup, the cloud token, the backend, missing state, imports or template updates, and gives the fix. | "install.py says the cloud rejected my token." |

The skills never run calibrations on hardware unless you ask (that's `node-run`'s job, and it needs the `uv run qualibrate start` runner). They ask before overwriting state,
switching backends or re-running setup.
