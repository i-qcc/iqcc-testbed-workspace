"""Reset the QSwitch, then route one Fischer line to one tap.

Run directly:  uv run python instrument_hooks/qswitch_change_terminals.py

The same file runs in two places: on your machine it submits itself to the IQCC worker as a
pre_hook, and on the worker (launched with -v/-u resource arguments) it changes the relays.
"""
import sys
from pathlib import Path

# IQCC resource name passed to get_url. Change it if the backend registers several
# QSwitches (e.g. "QSWITCH1", "QSWITCH2").
QSWITCH = "QSWITCH"


# Fischer input line (1-24).
LINE = 1
# Tap: 1-8 = BNC breakout, 9 = Fischer output.
TAP = 1


def switch() -> None:
    from iqcc_cloud_client.runtime import get_url
    from qcodes_contrib_drivers.drivers.QDevil.QSwitch import QSwitch

    qswitch = QSwitch(name="qswitch1", address=get_url(QSWITCH))
    try:
        qswitch.reset()
        qswitch.close_relay(LINE, TAP)
        qswitch.open_relay(LINE, 0)
        print(qswitch.overview())
    finally:
        qswitch.close()


def submit(backend: str) -> None:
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
    print(hook.get("stdout") or results.get("stdout", ""))
    stderr = hook.get("stderr") or results.get("stderr", "")
    if stderr:
        sys.exit(stderr)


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
        switch()
    else:
        submit(active_backend())
