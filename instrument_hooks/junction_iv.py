"""Four-wire junction IV: reset the QSwitch, route four Fischer lines to chosen taps, then run an
IV curve on the Keithley 2450 (source current, measure voltage) and save it to
data/<backend>/<date>/junction_iv_<time>.json.

Run directly:  uv run python instrument_hooks/junction_iv.py

The same file runs in two places: on your machine it submits itself to the IQCC worker as a
pre_hook, and on the worker (launched with -v/-u resource arguments) it does the measurement.
"""
import json
import sys
from datetime import datetime
from pathlib import Path

# IQCC resource name passed to get_url. Change it if the backend registers several
# QSwitches (e.g. "QSWITCH1", "QSWITCH2").
QSWITCH = "QSWITCH"

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# Fischer input lines (1-24): [V_sense+, V_sense-, I+, I-].
JUNCTION_CONNECTIONS = [1, 2, 3, 4]
# QSwitch taps (1-8 = BNC breakout, 9 = Fischer output) for each line above, in the same order.
QSWITCH_TAPS = [1, 2, 3, 4]

I_START = -5e-6  # A
I_STOP = 5e-6  # A
NPOINTS = 20
VOLTAGE_LIMIT = 10.0  # V, compliance while sourcing current
NPLC = 1  # integration time per point, in power-line cycles

TIMEOUT_S = 60 + NPOINTS  # worker-side timeout


def measure() -> None:
    import numpy as np
    from iqcc_cloud_client.runtime import get_url
    from qcodes.instrument_drivers.Keithley import Keithley2450
    from qcodes_contrib_drivers.drivers.QDevil.QSwitch import QSwitch

    qswitch = QSwitch(name="qswitch1", address=get_url(QSWITCH))
    try:
        qswitch.reset()
        for line, tap in zip(JUNCTION_CONNECTIONS, QSWITCH_TAPS, strict=True):
            qswitch.close_relay(line, tap)
            qswitch.open_relay(line, 0)
        overview = qswitch.overview()
    finally:
        qswitch.close()

    smu = Keithley2450("keithley", f"TCPIP::{get_url('SMU')}::5025::SOCKET")
    try:
        smu.source_function("current")
        smu.sense_function("voltage")
        smu.source.limit(VOLTAGE_LIMIT)
        smu.source.auto_range(True)
        smu.sense.auto_range(True)
        smu.sense.nplc(NPLC)

        currents = np.linspace(I_START, I_STOP, NPOINTS)
        voltages = []
        smu.source.current(0)
        smu.output_enabled(True)
        for i in currents:
            smu.source.current(float(i))
            voltages.append(smu.sense.voltage())
        limit_tripped = smu.source.limit_tripped()
        smu.source.current(0)
        smu.output_enabled(False)

        print("HOOK_DATA:" + json.dumps({
            "mode": "source current, measure voltage",
            "junction_connections": dict(zip(["v_sense+", "v_sense-", "i+", "i-"], JUNCTION_CONNECTIONS)),
            "qswitch_taps": dict(zip(["v_sense+", "v_sense-", "i+", "i-"], QSWITCH_TAPS)),
            "qswitch_overview": overview,
            "npoints": NPOINTS,
            "voltage_limit_v": VOLTAGE_LIMIT,
            "nplc": NPLC,
            "limit_tripped": bool(limit_tripped),
            "current_a": [float(i) for i in currents],
            "voltage_v": [float(v) for v in voltages],
        }))
    finally:
        smu.source.current(0)
        smu.output_enabled(False)
        smu.close()


def mxc_temperature_k(results: dict) -> float | None:
    fridge_info = results.get("__fridge_info") or (results.get("result") or {}).get("__fridge_info") or {}
    # IQCC spells the mixing-chamber key "MCX_flange".
    temperature_k = (fridge_info.get("MCX_flange") or {}).get("temperature_kelvin")
    print(f"MXC flange: {temperature_k} K" if temperature_k is not None else "MXC flange: no reading")
    return temperature_k


def submit(backend: str) -> dict:
    from iqcc_cloud_client import IQCC_Cloud

    # The worker writes each "directory" entry relative to its own sandbox, so the
    # hook name must be relative; an absolute path runs outside the worker's environment.
    name = Path(__file__).name
    results = IQCC_Cloud(backend).execute(
        terminal_output=False,
        options={
            "timeout": TIMEOUT_S,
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
            "No IV data returned by the hook.\n"
            f"stdout:\n{stdout}\n"
            f"stderr:\n{hook.get('stderr') or results.get('stderr', '')}"
        )
    data = json.loads(rows[-1].removeprefix("HOOK_DATA:"))
    data["mxc_temperature_k"] = mxc_temperature_k(results)
    return data


def save(iv_data: dict, backend: str) -> Path:
    now = datetime.now()
    iv_data["timestamp"] = now.isoformat()
    iv_data["backend"] = backend

    out_dir = DATA_DIR / backend / now.strftime("%Y-%m-%d")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"junction_iv_{now.strftime('%H%M%S')}.json"
    out_file.write_text(json.dumps(iv_data, indent=2))
    return out_file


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
        measure()
    else:
        backend = active_backend()
        iv_data = submit(backend)
        print(iv_data["qswitch_overview"])
        out_file = save(iv_data, backend)
        print(f"Saved {iv_data['npoints']} IV points to {out_file}")
        if iv_data["limit_tripped"]:
            print(f"WARNING: voltage limit of {VOLTAGE_LIMIT:g} V was hit during the sweep")
