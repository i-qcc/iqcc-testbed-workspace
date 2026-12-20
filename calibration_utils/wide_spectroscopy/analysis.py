from __future__ import annotations

import logging

import numpy as np
import xarray as xr
from scipy.ndimage import median_filter

from .lo_segments import WideSweepPlan


def stitch_segments(segments: list[xr.Dataset], plan: WideSweepPlan) -> xr.Dataset:
    """Join the per-segment datasets (``qubit`` x ``detuning`` = IF) along ``point``.

    Adds ``if_hz`` and ``segment`` per point and ``full_freq`` (probed RF) per qubit
    and point; ports have their own LO grid, so ``full_freq`` differs between qubits
    on different ports.
    """
    parts = []
    for k, ds in enumerate(segments):
        ds = ds[[v for v in ("I", "Q") if v in ds]]
        ds = ds.rename({"detuning": "point"})
        ds = ds.assign_coords(
            point=np.arange(k * plan.ifs_hz.size, (k + 1) * plan.ifs_hz.size),
            if_hz=("point", plan.ifs_hz.astype(float)),
            segment=("point", np.full(plan.ifs_hz.size, k)),
        )
        parts.append(ds)
    ds = xr.concat(parts, dim="point")
    rf = np.array([plan.rf_hz(str(q)) for q in ds.qubit.values])
    ds = ds.assign_coords(full_freq=(("qubit", "point"), rf))
    ds.full_freq.attrs = {"long_name": "RF frequency", "units": "Hz"}
    return ds


def process_raw_dataset(ds: xr.Dataset, qubits, operation: str) -> xr.Dataset:
    """I/Q -> volts (demodulation sums / readout length), |S21| in mV and dB, phase."""
    lengths = xr.DataArray(
        [q.resonator.operations[operation].length for q in qubits],
        coords=[("qubit", [q.name for q in qubits])],
    )
    ds = ds.assign({key: ds[key] * 2**12 / lengths for key in ("I", "Q")})
    amplitude = np.sqrt(ds.I**2 + ds.Q**2)
    ds = ds.assign(
        IQ_abs=1e3 * amplitude,
        S21_dB=20 * np.log10(amplitude),
        phase=np.arctan2(ds.Q, ds.I),
    )
    ds.IQ_abs.attrs = {"long_name": "|S21|", "units": "mV"}
    ds.S21_dB.attrs = {"long_name": "|S21|", "units": "dB (re 1 V)"}
    ds.phase.attrs = {"long_name": "phase", "units": "rad"}
    return ds


def deepest_dip(rf_hz: np.ndarray, s21_db: np.ndarray, window_hz: float = 10e6) -> tuple[float, float]:
    """RF [Hz] and depth [dB] of the deepest dip below a ``window_hz`` moving median.

    The median follows the slow ripple and roll-off of the line, so the result is the
    sharpest local dip (a resonator), not the lowest point of the trace.
    """
    order = np.argsort(rf_hz)
    rf, s21 = rf_hz[order], s21_db[order]
    step = float(np.median(np.diff(rf))) if rf.size > 1 else window_hz
    size = max(3, int(round(window_hz / step)) | 1)
    excess = s21 - median_filter(s21, size=size, mode="nearest")
    i = int(np.nanargmin(excess))
    return float(rf[i]), float(excess[i])


def log_summary(ds: xr.Dataset, qubits, log=logging.getLogger(__name__).info) -> dict[str, str]:
    """Log the swept range and the deepest local dip of every qubit; return outcomes."""
    outcomes = {}
    for q in qubits:
        s = ds.sel(qubit=q.name)
        rf = np.asarray(s.full_freq.values, dtype=float)
        s21 = np.asarray(s.S21_dB.values, dtype=float)
        if not np.isfinite(s21).any():
            outcomes[q.name] = "failed"
            log(f"{q.name}: no finite data")
            continue
        outcomes[q.name] = "successful"
        f_dip, depth = deepest_dip(rf, s21)
        log(
            f"{q.name}: {rf.min() / 1e9:.4f}-{rf.max() / 1e9:.4f} GHz, {rf.size} points; "
            f"deepest dip {depth:.1f} dB at {f_dip / 1e9:.5f} GHz "
            f"(state readout frequency {q.resonator.RF_frequency / 1e9:.5f} GHz)"
        )
    return outcomes
