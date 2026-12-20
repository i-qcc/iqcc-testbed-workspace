from __future__ import annotations

import math

import matplotlib.pyplot as plt
import numpy as np
import xarray as xr


def plot_s21(ds: xr.Dataset, qubits) -> plt.Figure:
    """|S21| [dB] vs RF frequency, one panel per qubit; dashed line = state readout frequency."""
    n = len(qubits)
    n_cols = min(n, 2)
    n_rows = math.ceil(n / n_cols)
    fig, axes = plt.subplots(n_rows, n_cols, figsize=(7 * n_cols, 3.2 * n_rows), squeeze=False)
    for ax, q in zip(axes.flat, qubits):
        s = ds.sel(qubit=q.name)
        rf_ghz = np.asarray(s.full_freq.values, dtype=float) * 1e-9
        ax.plot(rf_ghz, np.asarray(s.S21_dB.values, dtype=float), lw=0.8, color="tab:blue")
        ax.axvline(float(q.resonator.RF_frequency) * 1e-9, color="tab:red", lw=0.8, ls="--", label="readout frequency (state)")
        ax.set_title(q.name)
        ax.set_xlabel("RF frequency [GHz]")
        ax.set_ylabel("|S21| [dB]")
        ax.grid(True, alpha=0.3)
        ax.legend(loc="lower right", fontsize=8)
    for ax in list(axes.flat)[n:]:
        ax.set_visible(False)
    fig.suptitle("Wide resonator spectroscopy")
    fig.tight_layout()
    return fig
