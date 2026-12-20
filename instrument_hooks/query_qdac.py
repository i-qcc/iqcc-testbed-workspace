"""Print QDAC-II DC voltages without changing anything.

Run directly:  uv run python instrument_hooks/query_qdac.py

Set CHANNEL below to a channel number (1-24) to read that channel, or leave it
None to read every channel.

The same file runs in two places: on your machine it submits itself to the IQCC
worker as a pre_hook, and on the worker (launched with -v/-u resource arguments)
it reads the voltages.
"""
import sys
from pathlib import Path

# IQCC resource name passed to get_url.
QDAC = "QDAC"
# Channel number (1-24). None reads every channel.
CHANNEL = None


def query() -> None:
    from iqcc_cloud_client.runtime import get_url
    from qcodes_contrib_drivers.drivers.QDevil.QDAC2 import QDac2

    qdac = QDac2(name="qdac", address=f"TCPIP::{get_url(QDAC)}::5025::SOCKET", visalib="@py")
    try:
        n = qdac.n_channels()
        if CHANNEL is None:
            channels = range(1, n + 1)
        elif 1 <= CHANNEL <= n:
            channels = (CHANNEL,)
        else:
            sys.exit(f"CHANNEL must be 1-{n}, got {CHANNEL}")
        for ch in channels:
            voltage = qdac.channel(ch).dc_constant_V()
            print(f"ch {ch:2d}: {voltage:.6g} V")
    finally:
        qdac.close()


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
        query()
    else:
        submit(active_backend())
