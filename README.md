# IQCC Test-bed Workspace

The starting point for running **pulse-level experiments on a test-bed QPU** through the
Quantum Machines (QM) software stack. Rendering it gives you a working set of calibration
scripts, a structured model of your quantum setup, and the plumbing to pull your system's
current state from the IQCC cloud and run against it. Inside a rendered checkout, its own
`README.md` explains the stack and the folders.

Render your own checkout with:

```
uv run https://raw.githubusercontent.com/i-qcc/iqcc-testbed-workspace/cloud/iqcc_setup.py
```

No credential is needed to fetch the template — this repo is public. You'll be asked for:

1. **Your backend name** — the name of your QPU on IQCC cloud. It decides which features
   (calibration nodes and tools) your checkout gets; for a backend with no features
   registered yet, you pick them yourself.
2. **Your IQCC Cloud API token** for that backend, used to download your QPU's current
   state. A token already saved in `~/.config/iqcc_cloud/config.toml`, or given in
   `IQCC_API_TOKEN_<BACKEND>` / `IQCC_API_TOKEN`, is used without asking.

Options (append them to the command above):

- `<dest_dir>` — where to render (default `./iqcc-workspace`). If it exists and is not
  empty, the script stops without changing it.
- `--backend <name>` — skip the backend prompt; repeatable.
- `--feature <name>` — also render a feature: `fixed_freq`, `tunable_transmon`,
  `tunable_coupler` (calibration nodes by hardware), `instruments` (lab-instrument
  scripts), `instruments_hooks` (`instrument_hooks/`: measurements on your backend's lab
  instruments, run as IQCC pre-hooks on the active backend), `cloud_hooks` (Claude Code
  hooks for IQCC cloud). Repeatable.
- `--update` — update an existing checkout to the newest version, keeping your edits.
  With `--backend` / `--feature` it also adds backends or features. An update never
  removes a feature.

**`cloud_hooks` is opt-in, and updates may change its hook scripts.** Review what an
update changed under `.claude/hooks/` (it's committed in your checkout's git history).

Requirements: [uv](https://docs.astral.sh/uv/) and git.
