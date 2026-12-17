"""Measure S21 on the FieldFox VNA with raw SCPI over VISA and save it to
data/<backend>/<date>/vna_s21_<time>.json.

Run directly:  uv run python instrument_hooks/vna_s21_sweep_visa.py

The same file runs in two places: on your machine it submits itself to the IQCC worker as a
pre_hook, and on the worker (launched with -v/-u resource arguments) it does the measurement.
"""
import json
import sys
from datetime import datetime
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# if_bandwidth must be one of 10, 30, 100, 300, 1000, 10_000, 30_000, 100_000 Hz.
IF_BANDWIDTH = 5000  # Hz
FREQ_START = 10e4  # Hz
FREQ_STOP = 40e4  # Hz
NPOINTS = 1601
POWER = -20 #dBm
N_AVG = 1  # sweeps averaged on the instrument; 1 = no averaging

VISA_TIMEOUT_MS = 120_000  # per query; each INIT:IMM;*OPC? blocks for a whole sweep
# Worker-side timeout: must exceed VISA_TIMEOUT_MS so a stuck query raises before the worker
# kills the hook, plus a rough budget for N_AVG sweeps of NPOINTS at IF_BANDWIDTH.
TIMEOUT_S = 60 + VISA_TIMEOUT_MS // 1000 + int(3 * N_AVG * NPOINTS / IF_BANDWIDTH)
CHUNK = 16_000  # the worker reads hook stdout line by line with a 64 KiB limit per line


def measure() -> None:
    import time

    import numpy as np
    import pyvisa
    from iqcc_cloud_client.runtime import get_url

    # Piped stdout is block-buffered, and a hook killed on timeout loses anything unflushed.
    sys.stdout.reconfigure(line_buffering=True)

    address = f"TCPIP0::{get_url('VNA')}::inst0::INSTR"
    print("Opening", address)
    vna = pyvisa.ResourceManager("@py").open_resource(address, open_timeout=10_000)
    vna.timeout = VISA_TIMEOUT_MS
    vna.read_termination = "\n"
    vna.write_termination = "\n"
    try:
        print("Connected to:", vna.query("*IDN?").strip())
        vna.write("*CLS")

        vna.write('INST:SEL "NA"')
        vna.query("*OPC?")

        vna.write("CALC:PAR1:DEF S21")
        vna.write(f"SENS:BWID {IF_BANDWIDTH}")
        vna.write(f"SENS:FREQ:STAR {FREQ_START}")
        vna.write(f"SENS:FREQ:STOP {FREQ_STOP}")
        vna.write(f"SENS:SWE:POIN {NPOINTS}")
        vna.write(f"SOUR:POW {POWER}")

        vna.query("*OPC?")
        print("Config errors:", vna.query("SYST:ERR?").strip())

        vna.write("INIT:CONT 0")
        vna.write(f"SENS:AVER:COUN {N_AVG}")
        vna.write("SENS:AVER:CLE")
        for n in range(N_AVG):
            t0 = time.monotonic()
            vna.query("INIT:IMM;*OPC?")
            print(f"Sweep {n + 1}/{N_AVG}: {time.monotonic() - t0:.1f} s")
        print("Reading S21")

        vna.write("CALC:PAR1:SEL")
        vna.write("FORM:DATA ASC")
        sdata = np.array(vna.query_ascii_values("CALC:DATA:SDAT?"))  # re0, im0, re1, im1, ...

        start = float(vna.query("SENS:FREQ:STAR?"))
        stop = float(vna.query("SENS:FREQ:STOP?"))
        npoints = int(float(vna.query("SENS:SWE:POIN?")))
        freqs = np.linspace(start, stop, npoints)

        payload = json.dumps({
            "parameter": "S21",
            "npoints": npoints,
            "if_bandwidth_hz": float(vna.query("SENS:BWID?")),
            "n_avg": int(float(vna.query("SENS:AVER:COUN?"))),
            "errors": vna.query("SYST:ERR?").strip(),
            "frequency_hz": [float(f) for f in freqs],
            "s21_real": [float(x) for x in sdata[0::2]],
            "s21_imag": [float(x) for x in sdata[1::2]],
        })
        for i in range(0, len(payload), CHUNK):
            print("HOOK_DATA:" + payload[i:i + CHUNK])
    finally:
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
    print("\n".join(line for line in stdout.splitlines() if not line.startswith("HOOK_DATA:")))
    rows = [line for line in stdout.splitlines() if line.startswith("HOOK_DATA:")]
    if not rows:
        sys.exit(
            "No S21 data returned by the hook.\n"
            f"stderr:\n{hook.get('stderr') or results.get('stderr', '')}"
        )
    data = json.loads("".join(row.removeprefix("HOOK_DATA:") for row in rows))
    data["mxc_temperature_k"] = mxc_temperature_k(results)
    return data


def save(vna_data: dict, backend: str) -> Path:
    now = datetime.now()
    vna_data["timestamp"] = now.isoformat()
    vna_data["backend"] = backend

    out_dir = DATA_DIR / backend / now.strftime("%Y-%m-%d")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"vna_s21_{now.strftime('%H%M%S')}.json"
    out_file.write_text(json.dumps(vna_data, indent=2))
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
        print(f"Saved {vna_data['npoints']} S21 points to {out_file}")
