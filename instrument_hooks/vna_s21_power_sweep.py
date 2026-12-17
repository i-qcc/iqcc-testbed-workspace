"""Measure S21 on the FieldFox VNA at each source power in POWERS_DBM and save all traces to
data/<backend>/<date>/vna_s21_power_sweep_<time>.json.

Run directly:  uv run python instrument_hooks/vna_s21_power_sweep.py

The same file runs in two places: on your machine it submits itself to the IQCC worker as a
pre_hook, and on the worker (launched with -v/-u resource arguments) it does the measurement.
"""
import json
import sys
from datetime import datetime
from pathlib import Path

import numpy as np

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# Source powers to sweep [dBm]. The allowed range depends on the FieldFox model.
POWERS_DBM = np.linspace(-30, 0, 5)
# Sweeps averaged on the instrument at each power above, in the same order; 1 = no averaging.
AVERAGES = [5, 4, 3, 2, 1]

if len(AVERAGES) != len(POWERS_DBM):
    raise ValueError(f"AVERAGES has {len(AVERAGES)} entries but POWERS_DBM has {len(POWERS_DBM)}")

# if_bandwidth must be one of 10, 30, 100, 300, 1000, 10_000, 30_000, 100_000 Hz.
IF_BANDWIDTH = 1000  # Hz
FREQ_START = 2e9  # Hz
FREQ_STOP = 5e9  # Hz
NPOINTS = 1601

VISA_TIMEOUT_MS = 120_000  # per query; each INIT:IMM;*OPC? blocks for a whole sweep
# Worker-side timeout: a fixed overhead plus a budget per sweep, counting every average.
TIMEOUT_S = 30 + 15 * sum(AVERAGES)
CHUNK = 16_000  # the worker reads hook stdout line by line with a 64 KiB limit per line


def emit(record: dict) -> None:
    payload = json.dumps(record)
    for i in range(0, len(payload), CHUNK):
        print("HOOK_DATA:" + payload[i:i + CHUNK])
    print("HOOK_END")


def measure() -> None:
    import time
    import pyvisa
    from iqcc_cloud_client.runtime import get_url

    # Piped stdout is block-buffered, and a hook killed on timeout loses anything unflushed.
    sys.stdout.reconfigure(line_buffering=True)

    vna = pyvisa.ResourceManager("@py").open_resource(
        f"TCPIP0::{get_url('VNA')}::inst0::INSTR", open_timeout=10_000
    )
    vna.timeout = VISA_TIMEOUT_MS
    vna.read_termination = "\n"
    vna.write_termination = "\n"
    original_alc = original_power = original_avg = None
    try:
        print("Connected to:", vna.query("*IDN?").strip())
        vna.write('INST:SEL "NA"')
        vna.query("*OPC?")

        vna.write("CALC:PAR1:DEF S21")
        vna.write("CALC:PAR1:SEL")
        vna.write(f"SENS:BWID {IF_BANDWIDTH}")
        vna.write(f"SENS:FREQ:STAR {FREQ_START}")
        vna.write(f"SENS:FREQ:STOP {FREQ_STOP}")
        vna.write(f"SENS:SWE:POIN {NPOINTS}")
        vna.write("FORM:DATA ASC")
        vna.query("*OPC?")

        original_alc = vna.query("SOUR:POW:ALC?").strip()
        original_power = vna.query("SOUR:POW?").strip()
        original_avg = vna.query("SENS:AVER:COUN?").strip()
        vna.write("SOUR:POW:ALC MAN")

        start = float(vna.query("SENS:FREQ:STAR?"))
        stop = float(vna.query("SENS:FREQ:STOP?"))
        npoints = int(float(vna.query("SENS:SWE:POIN?")))
        emit({
            "kind": "header",
            "npoints": npoints,
            "if_bandwidth_hz": float(vna.query("SENS:BWID?")),
            "frequency_hz": [float(f) for f in np.linspace(start, stop, npoints)],
        })

        for power, n_avg in zip(POWERS_DBM, AVERAGES):
            vna.write(f"SOUR:POW {power}")
            vna.write("INIT:CONT 0")
            vna.write(f"SENS:AVER:COUN {n_avg}")
            vna.write("SENS:AVER:CLE")

            sweep_times = []
            for n in range(n_avg):
                t0 = time.monotonic()
                vna.query("INIT:IMM;*OPC?")
                sweep_times.append(time.monotonic() - t0)
                print(f"{power:g} dBm sweep {n + 1}/{n_avg}: {sweep_times[-1]:.1f} s")

            sdata = vna.query_ascii_values("CALC:DATA:SDAT?")  # re0, im0, re1, im1, ...
            emit({
                "kind": "trace",
                "power_set_dbm": float(power),
                "power_dbm": float(vna.query("SOUR:POW?")),
                "n_avg": int(float(vna.query("SENS:AVER:COUN?"))),
                "sweep_times_s": sweep_times,
                "s21_real": [float(x) for x in sdata[0::2]],
                "s21_imag": [float(x) for x in sdata[1::2]],
            })
        print("Errors:", vna.query("SYST:ERR?").strip())
    finally:
        if original_alc is not None:
            vna.write(f"SOUR:POW:ALC {original_alc}")
        if original_power is not None:
            vna.write(f"SOUR:POW {original_power}")
        if original_avg is not None:
            vna.write(f"SENS:AVER:COUN {original_avg}")
        vna.write("INIT:CONT 1")
        vna.close()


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
    print("\n".join(line for line in stdout.splitlines() if not line.startswith("HOOK_")))
    rows, chunks = [], []
    for line in stdout.splitlines():
        if line.startswith("HOOK_DATA:"):
            chunks.append(line.removeprefix("HOOK_DATA:"))
        elif line == "HOOK_END":
            rows.append(json.loads("".join(chunks)))
            chunks = []
    header = next((r for r in rows if r["kind"] == "header"), None)
    traces = [r for r in rows if r["kind"] == "trace"]
    if header is None or not traces:
        sys.exit(
            "No S21 data returned by the hook.\n"
            f"stderr:\n{hook.get('stderr') or results.get('stderr', '')}"
        )
    if len(traces) < len(POWERS_DBM):
        print(f"WARNING: only {len(traces)} of {len(POWERS_DBM)} power points returned")

    return {
        "parameter": "S21",
        "npoints": header["npoints"],
        "if_bandwidth_hz": header["if_bandwidth_hz"],
        "frequency_hz": header["frequency_hz"],
        "power_set_dbm": [t["power_set_dbm"] for t in traces],
        "power_dbm": [t["power_dbm"] for t in traces],
        "n_avg": [t["n_avg"] for t in traces],
        "sweep_times_s": [t["sweep_times_s"] for t in traces],
        "mxc_temperature_k": mxc_temperature_k(results),
        # Indexed [power][frequency]
        "s21_real": [t["s21_real"] for t in traces],
        "s21_imag": [t["s21_imag"] for t in traces],
    }


def save(vna_data: dict, backend: str) -> Path:
    now = datetime.now()
    vna_data["timestamp"] = now.isoformat()
    vna_data["backend"] = backend

    out_dir = DATA_DIR / backend / now.strftime("%Y-%m-%d")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"vna_s21_power_sweep_{now.strftime('%H%M%S')}.json"
    out_file.write_text(json.dumps(vna_data))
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
        vna_data = submit(backend)
        out_file = save(vna_data, backend)
        print(
            f"Saved S21 at {len(vna_data['power_dbm'])} powers "
            f"({vna_data['npoints']} points each) to {out_file}"
        )
