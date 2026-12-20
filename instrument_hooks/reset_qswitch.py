"""Reset the QSwitch to its power-on state (every line grounded) and print the resulting routing.

Run directly:  uv run python instrument_hooks/reset_qswitch.py

The same file runs in two places: on your machine it submits itself to the IQCC worker as a
pre_hook, and on the worker (launched with -v/-u resource arguments) it resets the relays.
"""
import json
import sys
from pathlib import Path

# IQCC resource name passed to get_url. Change it if the backend registers several
# QSwitches (e.g. "QSWITCH1", "QSWITCH2").
QSWITCH = "QSWITCH"


def reset() -> None:
    from iqcc_cloud_client.runtime import get_url
    from qcodes_contrib_drivers.drivers.QDevil.QSwitch import QSwitch

    qswitch = QSwitch(name="qswitch1", address=get_url(QSWITCH))
    try:
        qswitch.reset()
        print("HOOK_DATA:" + json.dumps({
            "overview": qswitch.overview(),
            "errors": qswitch.errors(),
        }))
    finally:
        qswitch.close()


def submit(backend: str) -> dict:
    from iqcc_cloud_client import IQCC_Cloud

    # The worker writes each "directory" entry relative to its own sandbox, so the
    # hook name must be relative; an absolute path runs outside the worker's environment.
    name = Path(__file__).name
    results = IQCC_Cloud(backend).execute(
        terminal_output=False,
        options={
            "timeout": 60,
            "pre_hook": {
                "directory": {name: Path(__file__).read_bytes()},
                "execute": name,
            },
        },
    )

    hook = (results.get("result") or {}).get("__pre_hook") or {}
    stdout = hook.get("stdout") or results.get("stdout", "")
    rows = [line for line in stdout.splitlines() if line.startswith("HOOK_DATA:")]
    if not rows:
        sys.exit(
            "No QSwitch state returned by the hook.\n"
            f"stdout:\n{stdout}\n"
            f"stderr:\n{hook.get('stderr') or results.get('stderr', '')}"
        )
    return json.loads(rows[-1].removeprefix("HOOK_DATA:"))


def active_backend() -> str:
    # The backend is the active qualibrate project, so no backend name is written here.
    # Switch with `uv run python user_scripts/switch_backend.py <backend>`.
    from qualibrate_config.resolvers import get_qualibrate_config, get_qualibrate_config_path

    return get_qualibrate_config(get_qualibrate_config_path()).project


def on_worker() -> bool:
    # The worker launches hooks as `<file> -v <visa resources> -u <instrument urls>`.
    return "-u" in sys.argv[1:] or "-v" in sys.argv[1:]


if __name__ == "__main__":
    if on_worker():
        reset()
    else:
        backend = active_backend()
        result = submit(backend)
        overview = result["overview"]
        print("--- after reset ---")
        for line in sorted(overview, key=int):
            print(f"  line {line:>2}: {', '.join(overview[line])}")
        if not result["errors"].startswith("0"):
            print(f"QSwitch errors: {result['errors']}")
