from typing import Literal

from qualibrate import NodeParameters
from qualibrate.core.parameters import RunnableParameters
from qualibration_libs.parameters import (
    CommonNodeParameters,
    QubitsExperimentNodeParameters,
)


class NodeSpecificParameters(RunnableParameters):
    num_shots: int = 100
    """Number of averages to perform. Default is 100."""
    frequency_span_in_mhz: float = 30
    """Span of frequencies to sweep in MHz; must hold the line plus baseline on both sides at every power.
    Default is 30 MHz."""
    frequency_step_in_mhz: float = 0.1
    """Step size for frequency sweep in MHz. Default is 0.1 MHz (300 points at the default span)."""
    max_power_dbm: int = -5
    """Maximum power level in dBm. Default is -5 dBm."""
    min_power_dbm: int = -40
    """Minimum power level in dBm. Default is -40 dBm."""
    num_power_points: int = 30
    """Number of points of the readout power axis. Default is 30."""
    max_amp: float = 1.0
    """Maximum readout amplitude for the experiment. Default is 1.0."""
    derivative_crossing_threshold_in_hz_per_dbm: int = -50_000
    """Threshold for derivative crossing in Hz/dBm. Default is -50000 Hz/dBm."""
    buffer_from_crossing_threshold_in_dbm: int = 1
    """Buffer from the crossing threshold in dBm - the optimal readout power will be set to be this number in dB below
    the threshold. Default is 1 dBm."""
    outlier_clip_left_mhz: float = 1.5
    """Allowed range below the resonator frequency (negative detuning) in MHz. Points with detuning < -this value
    are excluded as outliers. Default is 1.5 MHz."""
    outlier_threshold_n_steps: int = 5
    """Outlier threshold expressed as a number of frequency steps. Points deviating more than this many steps from
    the local rolling median are excluded. Default is 5."""
    operation: str = "readout"
    """Readout operation to measure with. Default is "readout"."""
    measurement_type: Literal["reflection", "transmission"] = "reflection"
    """Resonator measurement geometry. "reflection": amplitude dip, phase-delay peak at resonance.
    "transmission": amplitude peak, phase-delay dip. The frequency per power row comes from the
    amplitude in transmission and from the phase delay in reflection. Default is "reflection"."""
    min_r2: float = 0.8
    """Minimum R^2 of a row's source fit for the row to count as good. Default is 0.8."""
    min_snr: float = 5.0
    """Minimum SNR (fitted height / residual std) of a row's source fit. Default is 5."""
    max_fwhm_ratio: float = 1.5
    """A good row's FWHM must be within this factor of the median good-row FWHM; a distorted line
    broadens first. Good rows also need their center at least FWHM/2 inside the frequency scan.
    Default is 1.5."""
    min_good_rows: int = 1
    """Fewer good rows than this fails the qubit; a single good row is enough. Default is 1."""
    r2_smoothing_rows: int = 3
    """R^2 is smoothed over this many neighbouring power rows before the plateau is found, so one
    noisy row cannot decide. Default is 3."""
    r2_plateau_tolerance: float = 0.04
    """The R^2 plateau holds the good rows within this of the best smoothed R^2; the optimal power is
    the middle of its longest unbroken run. Default is 0.04."""


class Parameters(
    NodeParameters,
    CommonNodeParameters,
    NodeSpecificParameters,
    QubitsExperimentNodeParameters,
):
    pass
