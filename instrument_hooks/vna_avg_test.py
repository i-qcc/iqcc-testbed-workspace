"""Configure averaging on the FieldFox VNA, trigger N_AVG sweeps (timing each one), read back the
averaged S21 and save it to data/<backend>/<date>/vna_s21_<time>.json.

Run directly:  uv run python instrument_hooks/vna_avg_test.py

The same file runs in two places: on your machine it submits itself to the IQCC worker as a
pre_hook, and on the worker (launched with -v/-u resource arguments) it talks to the VNA.
"""
import json
import sys
from datetime import datetime
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

N_AVG = 3
IF_BANDWIDTH = 100  # Hz
VISA_TIMEOUT_MS = 120_000  # per query; each INIT:IMM;*OPC? blocks for a whole sweep
TIMEOUT_S = 60 + N_AVG * VISA_TIMEOUT_MS // 1000  # worker-side timeout
CHUNK = 16_000  # the worker reads hook stdout line by line with a 64 KiB limit per line


def run() -> None:
    import time
    import numpy as np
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
    try:
        vna.write(f"SENS:BWID {IF_BANDWIDTH}")
        vna.write("INIT:CONT 0")
        vna.write(f"SENS:AVER:COUN {N_AVG}")
        vna.write("SENS:AVER:CLE")

        sweep_times = []
        for n in range(N_AVG):
            t0 = time.monotonic()
            vna.query("INIT:IMM;*OPC?")
            sweep_times.append(time.monotonic() - t0)
            print(f"Sweep {n + 1}/{N_AVG}: {sweep_times[-1]:.1f} s")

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
            "sweep_times_s": sweep_times,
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
    return json.loads("".join(row.removeprefix("HOOK_DATA:") for row in rows))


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
        run()
    else:
        backend = active_backend()
        vna_data = submit(backend)
        out_file = save(vna_data, backend)
        print(f"Saved {vna_data['npoints']} S21 points ({vna_data['n_avg']} averages) to {out_file}")
