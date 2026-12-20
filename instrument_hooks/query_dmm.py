"""Connect to the Agilent 34410A, print its IQCC URL, and read the DC voltage.

Run directly:  uv run python instrument_hooks/query_dmm.py

The same file runs in two places: on your machine it submits itself to the IQCC
worker as a pre_hook, and on the worker (launched with -v/-u resource arguments)
it opens the DMM.
"""
import sys
from pathlib import Path

# IQCC resource name passed to get_url.
DMM = "DMM1"
# Integration time in power-line cycles. One of 0.006, 0.02, 0.06, 0.2, 1, 2, 10, 100.
NPLC = 1


def query() -> None:
    from iqcc_cloud_client.runtime import get_url
    from qcodes.instrument_drivers.agilent.Agilent_34410A import Agilent34410A

    url = get_url(DMM)
    print(url)
    dmm = Agilent34410A(
        name="dmm",
        address=f"TCPIP::{url}::5025::SOCKET",
        visalib="@py",
    )
    try:
        print(dmm.IDN())
        dmm.NPLC(NPLC)
        print(f"NPLC {dmm.NPLC():g}: {dmm.volt():.6g} V")
    finally:
        dmm.close()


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
