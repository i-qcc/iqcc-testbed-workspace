from qualibrate import NodeParameters
from qualibrate.core.parameters import RunnableParameters
from qualibration_libs.parameters import CommonNodeParameters, QubitsExperimentNodeParameters


class NodeSpecificParameters(RunnableParameters):
    num_shots: int = 50
    """Number of averages."""

    frequency_span_in_mhz: float = 2000.0
    """RF span to sweep, centred on the readout frequencies of the qubits on each readout port."""

    frequency_step_in_mhz: float = 0.2
    """Step of the sweep. Keep it below the resonator linewidth to see the resonators."""

    max_if_in_mhz: float = 400.0
    """Highest IF swept per LO segment (MW-FEM limit: 500 MHz)."""

    lo_notch_in_mhz: float = 5.0
    """IFs within this distance of the LO are not used: the signal there is distorted
    (deep dips about +/-4 MHz wide around IF = 0 on the test bed this was tuned on). Each segment sweeps
    IF = ``lo_notch_in_mhz`` .. ``max_if_in_mhz`` above its LO, and the LOs step by
    that width, so the segments tile the span without gaps."""

    operation: str = "readout"
    """Readout operation to play (e.g. ``readout_square`` where ``readout`` is a shaped pulse)."""

    operation_amplitude_factor: float = 1.0
    """Amplitude scale applied to the readout operation."""


class Parameters(
    NodeParameters,
    CommonNodeParameters,
    NodeSpecificParameters,
    QubitsExperimentNodeParameters,
):
    pass
