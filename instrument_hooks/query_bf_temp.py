"""Print the Bluefors mixing-chamber (MXC) flange temperature that IQCC returns alongside a job.

Run directly:  uv run python instrument_hooks/query_bf_temp.py

The same file runs in two places: on your machine it submits itself to the IQCC worker as a
pre_hook, and on the worker (launched with -v/-u resource arguments) it does nothing; the
fridge info comes back with the job results.
"""
import sys
from pathlib import Path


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
    fridge_info = results.get("__fridge_info")
    if fridge_info is None:
        fridge_info = (results.get("result") or {}).get("__fridge_info")
    if fridge_info is None:
        sys.exit(
            "No __fridge_info in the results.\n"
            f"top-level keys: {list(results)}\n"
            f"result keys: {list(results.get('result') or {})}"
        )
    # IQCC spells the mixing-chamber key "MCX_flange".
    temperature_k = fridge_info["MCX_flange"]["temperature_kelvin"]
    print(f"MXC flange: {temperature_k} K" if temperature_k is not None else "MXC flange: no reading")


def active_backend() -> str:
    # The backend is the active qualibrate project, so no backend name is written here.
    # Switch with `uv run python user_scripts/switch_backend.py <backend>`.
    from qualibrate_config.resolvers import get_qualibrate_config, get_qualibrate_config_path

    return get_qualibrate_config(get_qualibrate_config_path()).project


def on_worker() -> bool:
    # The worker launches hooks as `<file> -v <visa resources> -u <instrument urls>`.
    return "-u" in sys.argv[1:] or "-v" in sys.argv[1:]


if __name__ == "__main__":
    if not on_worker():
        submit(active_backend())
