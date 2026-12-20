"""Resonator spectroscopy vs readout power (node 02b).

Pipeline per qubit:
1. Every power row gets the 02a line-shape fit (least-squares Lorentzian on the amplitude and the
   phase delay, shapes fixed by ``measurement_type``). The "source" feature, amplitude in
   transmission and phase delay in reflection, gives the row's frequency, FWHM, R^2 and SNR.
2. Good rows: source R^2 >= min_r2, SNR >= min_snr, FWHM within max_fwhm_ratio of the median
   good-row FWHM (a distorted line broadens first), the center within FWHM/2 of the median good-row
   center (rejects the punched-out line), and the center at least FWHM/2 inside the
   frequency scan.
3. Optimal power: smooth the source R^2 over r2_smoothing_rows neighbouring rows, keep the good
   rows within r2_plateau_tolerance of the best smoothed R^2, and take the middle of the longest
   unbroken run of them. That is a power in the middle of the window where the line is closest to
   a clean Lorentzian: a starting point for a later readout-fidelity optimisation.
4. The legacy dip tracking + arctan analysis is kept for comparison only (plotted and logged).
"""

import logging
from dataclasses import dataclass

import numpy as np
import xarray as xr
from qualibrate import QualibrationNode
from qualibration_libs.data import add_amplitude_and_phase, convert_IQ_to_V
from scipy.ndimage import uniform_filter1d
from scipy.optimize import curve_fit

from calibration_utils.resonator_spectroscopy_common import (
    add_phase_delay,
    expected_shapes,
    fit_amplitude_and_phase_delay,
)


@dataclass
class FitParameters:
    """Stores the relevant node-specific fitted parameters used to update the state at the end of the node."""

    success: bool
    failure_reason: str
    resonator_frequency: float
    frequency_shift: float
    optimal_power: float
    fwhm: float
    r2: float
    snr: float
    source: str
    n_good_rows: int
    plateau_low_power: float
    plateau_high_power: float
    arctan_optimal_power: float


def log_fitted_results(fit_results: dict, log_callable=None):
    """Log the per-qubit results: chosen power, frequency, R^2 plateau and the arctan comparison."""
    if log_callable is None:
        log_callable = logging.getLogger(__name__).info
    for q, r in fit_results.items():
        status = " SUCCESS!\n" if r["success"] else f" FAIL! ({r['failure_reason']})\n"
        s_main = (
            f"\tOptimal readout power: {r['optimal_power']:.2f} dBm | "
            f"frequency {1e-9 * r['resonator_frequency']:.6f} GHz (shift {1e-6 * r['frequency_shift']:+.3f} MHz) | "
            f"FWHM {1e-6 * r['fwhm']:.2f} MHz, R2 {r['r2']:.3f}, SNR {r['snr']:.1f} (from {r['source']})\n"
        )
        s_window = (
            f"\tR2 plateau {r['plateau_low_power']:.1f} .. {r['plateau_high_power']:.1f} dBm | "
            f"{r['n_good_rows']} good rows | arctan (comparison) {r['arctan_optimal_power']:.2f} dBm\n"
        )
        log_callable(f"Results for qubit {q}: " + status + s_main + s_window)


def process_raw_dataset(ds: xr.Dataset, node: QualibrationNode):
    """Convert I/Q to V, add amplitude, phase, phase delay, the RF frequency and the row-normalised amplitude."""
    ds = convert_IQ_to_V(ds, node.namespace["qubits"])
    ds = add_amplitude_and_phase(ds, "detuning", subtract_slope_flag=True)
    ds = add_phase_delay(ds, "detuning")
    full_freq = np.array(
        [ds.detuning + q.resonator.RF_frequency for q in node.namespace["qubits"]]
    )
    ds = ds.assign_coords(full_freq=(["qubit", "detuning"], full_freq))
    ds.full_freq.attrs = {"long_name": "RF frequency", "units": "Hz"}
    # Normalize the IQ_abs with respect to the amplitude axis
    ds = ds.assign({"IQ_abs_norm": ds["IQ_abs"] / ds.IQ_abs.mean(dim=["detuning"])})
    return ds


def fit_raw_data(
    ds: xr.Dataset, node: QualibrationNode
) -> tuple[xr.Dataset, dict[str, FitParameters]]:
    """Fit every power row, filter the good rows and pick the middle of the R^2 plateau."""
    p = node.parameters
    src = "amp_" if p.measurement_type == "transmission" else "phase_"

    fit = fit_amplitude_and_phase_delay(ds, "detuning", p.measurement_type)
    center, fwhm = fit[f"{src}center"], fit[f"{src}fwhm"]
    r2, snr = fit[f"{src}r2"], fit[f"{src}snr"]

    # --- Good rows: strong enough signal, undistorted line, center at least FWHM/2 inside the scan ---
    inside = (center - fwhm / 2 >= ds.detuning.min()) & (
        center + fwhm / 2 <= ds.detuning.max()
    )
    basic = (r2 >= p.min_r2) & (snr >= p.min_snr) & inside
    fwhm_ref = fwhm.where(basic).median(dim="power")
    good = (
        basic
        & (fwhm <= p.max_fwhm_ratio * fwhm_ref)
        & (fwhm >= fwhm_ref / p.max_fwhm_ratio)
    )
    # The punched-out line at high power is a clean Lorentzian too, several MHz away: keep only rows
    # whose center is within FWHM/2 of the median good-row center.
    center_ref = center.where(good).median(dim="power")
    good = good & (np.abs(center - center_ref) <= fwhm_ref / 2)

    # --- R^2 plateau: good rows near the best smoothed R^2; the optimum is the middle of the longest run ---
    r2_smooth = xr.apply_ufunc(
        uniform_filter1d,
        r2.fillna(0),
        kwargs={"size": p.r2_smoothing_rows, "mode": "nearest"},
        input_core_dims=[["power"]],
        output_core_dims=[["power"]],
        vectorize=True,
    ).transpose(*r2.dims)
    best = r2_smooth.where(good).max(dim="power")
    plateau = good & (r2_smooth >= best - p.r2_plateau_tolerance)

    powers = fit.power.values
    opt, lo, hi, length = [], [], [], []
    for q in fit.qubit.values:
        i0, i1 = _longest_run(plateau.sel(qubit=q).values)
        if i0 is None:
            opt.append(np.nan), lo.append(np.nan), hi.append(np.nan), length.append(0)
            continue
        mid = (powers[i0] + powers[i1]) / 2
        opt.append(powers[np.argmin(np.abs(powers - mid))])
        lo.append(powers[i0]), hi.append(powers[i1]), length.append(i1 - i0 + 1)

    fit = fit.assign(
        good=good,
        plateau=plateau,
        r2_smooth=r2_smooth,
        n_good=good.sum(dim="power"),
        optimal_power=("qubit", np.array(opt)),
        plateau_low_power=("qubit", np.array(lo)),
        plateau_high_power=("qubit", np.array(hi)),
        plateau_rows=("qubit", np.array(length)),
    )
    fit.optimal_power.attrs = {"long_name": "optimal readout power", "units": "dBm"}

    # --- Legacy dip tracking + arctan, for comparison only ---
    amp_is_peak, _ = expected_shapes(p.measurement_type)
    fit = xr.merge([fit, _arctan_reference(ds, node, amp_is_peak)])
    fit.attrs["source"] = src
    return _extract_relevant_fit_parameters(fit, node, src)


def _longest_run(mask: np.ndarray) -> tuple[int | None, int | None]:
    """First and last index of the longest run of True in ``mask`` (None, None if there is none)."""
    best, start = (None, None), None
    for i, m in enumerate(list(mask) + [False]):
        if m and start is None:
            start = i
        elif not m and start is not None:
            if best[0] is None or i - 1 - start > best[1] - best[0]:
                best = (start, i - 1)
            start = None
    return best


def _extract_relevant_fit_parameters(fit: xr.Dataset, node: QualibrationNode, src: str):
    """Read the frequency and FWHM at the chosen power and apply the strict failure rule."""
    p = node.parameters
    full_freq = {q.name: q.resonator.RF_frequency for q in node.namespace["qubits"]}
    fit_results, success, res_freq = {}, [], []
    for q in fit.qubit.values:
        f = fit.sel(qubit=q)
        opt = float(f.optimal_power)
        row = f.sel(power=opt) if np.isfinite(opt) else None
        values = {
            k: float(row[f"{src}{k}"]) if row is not None else np.nan
            for k in ("center", "fwhm", "r2", "snr")
        }
        n_good = int(f.n_good)

        reason = ""
        if n_good < p.min_good_rows:
            reason = f"only {n_good} good rows (< {p.min_good_rows})"
        elif not all(np.isfinite(v) for v in values.values()):
            reason = "invalid fit at the chosen power"
        ok = reason == ""
        success.append(ok)
        res_freq.append(values["center"] + full_freq[q])

        fit_results[q] = FitParameters(
            success=ok,
            failure_reason=reason,
            resonator_frequency=values["center"] + full_freq[q],
            frequency_shift=values["center"],
            optimal_power=opt,
            fwhm=values["fwhm"],
            r2=values["r2"],
            snr=values["snr"],
            source="amplitude" if src == "amp_" else "phase delay",
            n_good_rows=n_good,
            plateau_low_power=float(f.plateau_low_power),
            plateau_high_power=float(f.plateau_high_power),
            arctan_optimal_power=float(f.arctan_optimal_power),
        )
    fit = fit.assign_coords(
        success=("qubit", np.array(success)), res_freq=("qubit", np.array(res_freq))
    )
    fit.res_freq.attrs = {"long_name": "resonator frequency", "units": "Hz"}
    return fit, fit_results


# --- Legacy dip tracking + arctan (comparison only) ---


def _arctan_reference(
    ds: xr.Dataset, node: QualibrationNode, amp_is_peak: bool
) -> xr.Dataset:
    """Track the amplitude extremum per power, fit an arctan, and take the old derivative-crossing power."""
    p = node.parameters
    track = (
        ds.IQ_abs_norm.idxmax(dim="detuning")
        if amp_is_peak
        else ds.IQ_abs_norm.idxmin(dim="detuning")
    )
    clip_left_hz = p.outlier_clip_left_mhz * 1e6
    track = track.where((track >= -clip_left_hz) & (track <= 1e6))
    rolling_med = track.rolling(power=5, center=True, min_periods=1).median()
    track = track.where(
        np.abs(track - rolling_med)
        <= p.outlier_threshold_n_steps * p.frequency_step_in_mhz * 1e6
    )

    power_vals = ds.power.values
    arctan_fit = np.full((ds.sizes["qubit"], len(power_vals)), np.nan)
    arctan_deriv = np.full_like(arctan_fit, np.nan)
    for i, q in enumerate(ds.qubit.values):
        rr = track.sel(qubit=q).values
        valid = ~np.isnan(rr)
        if np.sum(valid) > 4:
            try:
                popt, _ = _fit_arctan(power_vals[valid], rr[valid])
                arctan_fit[i] = _arctan_model(power_vals, *popt)
                arctan_deriv[i] = _arctan_derivative(power_vals, *popt)
            except RuntimeError:
                pass
    coords = {"qubit": ds.qubit.values, "power": power_vals}
    arctan_fit = xr.DataArray(arctan_fit, dims=["qubit", "power"], coords=coords)
    arctan_deriv = xr.DataArray(arctan_deriv, dims=["qubit", "power"], coords=coords)
    below = arctan_deriv < p.derivative_crossing_threshold_in_hz_per_dbm
    arctan_power = (
        below.idxmax(dim="power").where(below.any(dim="power"))
        - p.buffer_from_crossing_threshold_in_dbm
    )
    return xr.Dataset(
        {
            "rr_track": track,
            "rr_track_arctan_fit": arctan_fit,
            "arctan_optimal_power": arctan_power,
        }
    )


def _arctan_model(x, a, b, x0, c):
    """Arctan model: a * arctan(b * (x - x0)) + c"""
    return a * np.arctan(b * (x - x0)) + c


def _arctan_derivative(x, a, b, x0, _c):
    """Analytical derivative of the arctan model."""
    return a * b / (1 + (b * (x - x0)) ** 2)


def _fit_arctan(x, y):
    """Fit the arctan model to data with automatic initial guesses.

    The fit is constrained so that a < 0 and b > 0, enforcing a monotonically
    decreasing curve (higher frequency at low power, lower at high power).
    """
    a_guess = (y[-1] - y[0]) / np.pi
    p0 = [
        -abs(a_guess) if a_guess != 0 else -1.0,
        abs(2.0 / (x[-1] - x[0])),
        np.median(x),
        np.mean(y),
    ]
    bounds = (
        [-np.inf, 0, -np.inf, -np.inf],
        [0, np.inf, np.inf, np.inf],
    )
    return curve_fit(_arctan_model, x, y, p0=p0, bounds=bounds, maxfev=10_000)
