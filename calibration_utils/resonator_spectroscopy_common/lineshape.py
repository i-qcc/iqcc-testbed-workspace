"""Resonator line-shape tools shared by the resonator spectroscopy nodes (02a, 02b, ...).

Every trace (one qubit, or one qubit at one power) is fitted on its own with a least-squares
Lorentzian plus offset (``qualibration_libs.analysis.fit_lorentzian``). The expected shape at
resonance is fixed by the measurement geometry instead of being auto-detected.
"""

from typing import Literal

import numpy as np
import xarray as xr
from qualibration_libs.analysis import fit_lorentzian
from scipy.ndimage import gaussian_filter1d

MeasurementType = Literal["reflection", "transmission"]

PHASE_SMOOTHING_SIGMA = 3
"""Gaussian smoothing width of the phase before differentiating, in sweep points."""
PHASE_DELAY_EDGE_TRIM = 3 * PHASE_SMOOTHING_SIGMA
"""Sweep points dropped at each end of the phase delay before fitting: the smoothing and the
gradient are distorted there."""


def expected_shapes(measurement_type: MeasurementType) -> tuple[bool, bool]:
    """(amplitude is a peak, phase delay is a peak) at resonance for the given geometry.

    reflection: amplitude dip, phase-delay peak. transmission: amplitude peak, phase-delay dip.
    """
    is_transmission = measurement_type == "transmission"
    return is_transmission, not is_transmission


def add_phase_delay(ds: xr.Dataset, dim: str) -> xr.Dataset:
    """Add ``phase_delay``: the gradient (per sweep point) of the Gaussian-smoothed phase."""
    smoothed_phase = xr.apply_ufunc(
        gaussian_filter1d,
        ds["phase"],
        kwargs={"sigma": PHASE_SMOOTHING_SIGMA, "mode": "reflect"},
        input_core_dims=[[dim]],
        output_core_dims=[[dim]],
        vectorize=True,
    )
    ds["phase_delay"] = xr.apply_ufunc(
        np.gradient,
        smoothed_phase,
        input_core_dims=[[dim]],
        output_core_dims=[[dim]],
        vectorize=True,
    )
    return ds


def trim_edges(da: xr.DataArray, dim: str, n_points: int) -> xr.DataArray:
    """Drop ``n_points`` sweep points at each end of ``dim``."""
    if n_points <= 0:
        return da
    return da.isel({dim: slice(n_points, da.sizes[dim] - n_points)})


def fit_lineshape(
    da: xr.DataArray, dim: str, is_peak: bool, prefix: str = ""
) -> xr.Dataset:
    """Least-squares Lorentzian + offset along ``dim``, one fit per trace, shape fixed by ``is_peak``.

    Returns (each name prefixed with ``prefix``):
        center, center_err : resonance position along ``dim``
        fwhm               : full width at half maximum (2 * lmfit sigma)
        height             : signed peak height above the offset (negative for a dip)
        offset             : constant background
        r2                 : coefficient of determination of the fit
        snr                : |height| / standard deviation of the fit residual
        best_fit           : the fitted curve, on the ``dim`` points of ``da``
    """
    fit = fit_lorentzian(da, dim, negative=not is_peak)
    height = fit.amplitude / (np.pi * fit.sigma)
    noise = (da - fit.best_fit).std(dim=dim)
    out = xr.Dataset(
        {
            "center": fit.center,
            "center_err": fit.center_err,
            "fwhm": 2 * np.abs(fit.sigma),
            "height": height,
            "offset": fit.c,
            "r2": fit.rsquared,
            "snr": np.abs(height) / noise,
            "best_fit": fit.best_fit,
        }
    )
    attrs = {
        "center": {"long_name": "resonance position", "units": "Hz"},
        "fwhm": {"long_name": "resonance FWHM", "units": "Hz"},
        "r2": {"long_name": "R^2"},
        "snr": {"long_name": "SNR (height / residual std)"},
    }
    for name, a in attrs.items():
        out[name].attrs = a
    return out.rename({name: f"{prefix}{name}" for name in out.data_vars})


def fit_amplitude_and_phase_delay(
    ds: xr.Dataset, dim: str, measurement_type: MeasurementType
) -> xr.Dataset:
    """Fit ``IQ_abs`` (prefix ``amp_``) and the edge-trimmed ``phase_delay`` (prefix ``phase_``).

    Each fit's ``best_fit`` is on its own ``dim`` points; they are merged with an outer join, so
    the trimmed phase-delay curve is NaN at the ends.
    """
    amp_is_peak, phase_is_peak = expected_shapes(measurement_type)
    amp = fit_lineshape(ds.IQ_abs, dim, amp_is_peak, prefix="amp_")
    phase = fit_lineshape(
        trim_edges(ds.phase_delay, dim, PHASE_DELAY_EDGE_TRIM),
        dim,
        phase_is_peak,
        prefix="phase_",
    )
    return xr.merge([amp, phase], join="outer")
