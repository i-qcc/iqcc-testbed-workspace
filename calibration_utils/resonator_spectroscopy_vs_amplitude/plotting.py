import numpy as np
import xarray as xr
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from qualang_tools.units import unit
from qualibration_libs.plotting import QubitGrid, grid_iter
from quam_builder.architecture.superconducting.qubit import AnyTransmon

u = unit(coerce_to_integer=True)


def plot_raw_data_with_fit(
    ds: xr.Dataset,
    qubits: list[AnyTransmon],
    fits: xr.Dataset,
    variable: str = "IQ_abs_norm",
    title: str = "Resonator spectroscopy vs power (amplitude)",
    clip_left_mhz: float | None = None,
    clip_right_mhz: float | None = 1.0,
) -> Figure:
    """2D map of ``variable`` vs detuning and power per qubit, with the fit overlays.

    Each power row is scaled to 0..1. Overlays: the R^2 plateau (green band), the chosen power
    (green line) and the legacy arctan track (orange, comparison only).
    """
    grid = QubitGrid(ds, [q.grid_location for q in qubits])
    legend_entries = {}
    for ax, qubit in grid_iter(grid):
        ax2 = plot_individual_raw_data_with_fit(
            ax,
            ds,
            qubit,
            fits.sel(qubit=qubit["qubit"]),
            variable=variable,
            clip_left_mhz=clip_left_mhz,
            clip_right_mhz=clip_right_mhz,
        )
        for handle, label in zip(*ax2.get_legend_handles_labels()):
            legend_entries.setdefault(label, handle)

    if legend_entries:
        grid.fig.legend(
            legend_entries.values(),
            legend_entries.keys(),
            loc="upper right",
            fontsize="small",
        )
    grid.fig.suptitle(title)
    grid.fig.set_size_inches(15, 9)
    grid.fig.tight_layout()
    return grid.fig


def plot_individual_raw_data_with_fit(
    ax: Axes,
    ds: xr.Dataset,
    qubit: dict[str, str],
    fit: xr.Dataset,
    variable: str = "IQ_abs_norm",
    clip_left_mhz: float | None = None,
    clip_right_mhz: float | None = 1.0,
) -> Axes:
    """One qubit's 2D map (each power row scaled to 0..1) with the R^2 plateau and the chosen power."""
    data = ds.loc[qubit][variable]
    lo, hi = data.min(dim="detuning"), data.max(dim="detuning")
    data = (data - lo) / (hi - lo)
    data.assign_coords(freq_GHz=ds.loc[qubit].full_freq / 1e9).plot(
        ax=ax,
        add_colorbar=False,
        x="freq_GHz",
        y="power",
        cmap="viridis",
        vmin=0,
        vmax=1,
    )
    ax.set_ylabel("Power (dBm)")
    ax.set_xlabel("RF frequency [GHz]")
    ax2 = ax.twiny()
    ax2.set_xlim((ds.detuning.min() / u.MHz).item(), (ds.detuning.max() / u.MHz).item())
    ax2.set_xlabel("Detuning [MHz]")

    power = fit.power.values
    if np.isfinite(float(fit.plateau_low_power)):
        ax2.axhspan(
            float(fit.plateau_low_power),
            float(fit.plateau_high_power),
            color="g",
            alpha=0.15,
            label="R2 plateau",
        )
    if "rr_track_arctan_fit" in fit:
        ax2.plot(
            fit.rr_track_arctan_fit / u.MHz,
            power,
            color="orange",
            linewidth=1,
            linestyle="--",
            label="Arctan (comparison)",
        )
    if bool(fit.success):
        ax2.axhline(
            float(fit.optimal_power),
            color="g",
            linewidth=1.5,
            label="Optimal power (middle of the R2 plateau)",
        )
    if clip_left_mhz is not None:
        ax2.axvline(
            -clip_left_mhz,
            color="red",
            linestyle=":",
            linewidth=1,
            alpha=0.6,
            label="Arctan clip bounds",
        )
    if clip_right_mhz is not None:
        ax2.axvline(clip_right_mhz, color="red", linestyle=":", linewidth=1, alpha=0.6)
    return ax2
