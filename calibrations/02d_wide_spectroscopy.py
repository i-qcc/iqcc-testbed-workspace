# %% {Imports}
import matplotlib.pyplot as plt
import xarray as xr

from qm.qua import *

from qualang_tools.loops import from_array
from qualang_tools.multi_user import qm_session
from qualang_tools.results import progress_counter
from qualang_tools.units import unit

from qualibration_libs.data import XarrayDataFetcher
from qualibration_libs.parameters import get_qubits
from qualibration_libs.runtime import simulate_and_plot

from qualibrate import QualibrationNode

from config.quam_builder import Quam

from calibration_utils.wide_spectroscopy import (
    Parameters,
    log_summary,
    plan_wide_sweep,
    plot_s21,
    process_raw_dataset,
    readout_ports_at_segment,
    stitch_segments,
)

# %% {Node initialisation}
description = """
        WIDE RESONATOR SPECTROSCOPY (OPX AS A VNA)
Measures the readout transmission S21 over a span wider than the MW-FEM IF range
(+/-500 MHz), e.g. to find resonators on a new chip or to look at the readout line.

The span is measured as several LO segments. Each segment retunes the LO of the
readout ports (with their band, input-port downconverter and resonator RF
frequencies) and sweeps the IF from `lo_notch_in_mhz` to `max_if_in_mhz` above it;
IFs near 0 are distorted, so they are skipped, and the LOs step by the IF window so
the segments tile the span on one RF grid. Each readout port gets its own LO grid,
centred on the readout frequencies of the qubits swept on it. The segments are
stitched into one |S21| trace per qubit.

Prerequisites:
    - Having calibrated the time of flight (node 01b_time_of_flight_mw_fem.py).
    - A readout operation (`operation`) and depletion time per resonator.

State update:
    - None. The LO, band and RF frequencies are restored after every segment.
"""

# Be sure to include [Parameters, Quam] so the node has proper type hinting
node = QualibrationNode[Parameters, Quam](
    name="02d_wide_spectroscopy",  # Name should be unique
    description=description,  # Describe what the node is doing, which is also reflected in the QUAlibrate GUI
    parameters=Parameters(),  # Node parameters defined under quam_experiment/experiments/node_name
    machine=Quam.load(),
)


# Any parameters that should change for debugging purposes only should go in here
# These parameters are ignored when run through the GUI or as part of a graph
@node.run_action(skip_if=node.modes.external)
def custom_param(node: QualibrationNode[Parameters, Quam]) -> None:
    """Allow the user to locally set the node parameters for debugging purposes, or execution in the Python IDE."""
    # You can get type hinting in your IDE by typing node.parameters.
    # node.parameters.qubits = ["q1", "q2"]
    # node.parameters.frequency_span_in_mhz = 2000
    pass


# %% {Create_QUA_program}
@node.run_action(skip_if=node.parameters.load_data_id is not None)
def create_qua_program(node: QualibrationNode[Parameters, Quam]) -> None:
    """Plan the LO segments and build the QUA program (the same program serves every segment)."""
    u = unit(coerce_to_integer=True)
    node.namespace["qubits"] = qubits = get_qubits(node)
    plan = plan_wide_sweep(
        node.machine,
        qubits,
        span_hz=node.parameters.frequency_span_in_mhz * u.MHz,
        step_hz=node.parameters.frequency_step_in_mhz * u.MHz,
        max_if_hz=node.parameters.max_if_in_mhz * u.MHz,
        lo_notch_hz=node.parameters.lo_notch_in_mhz * u.MHz,
    )
    node.namespace["plan"] = plan
    ifs = plan.ifs_hz
    node.log(
        f"{plan.n_segments} LO segment(s) x {ifs.size} IF points "
        f"({ifs[0] / 1e6:.1f}-{ifs[-1] / 1e6:.1f} MHz), LO step {plan.lo_step_hz / 1e6:.1f} MHz"
    )
    for port in plan.ports:
        first, last = plan.segment_lo_hz(port, 0), plan.segment_lo_hz(port, plan.n_segments - 1)
        node.log(
            f"{port.name} ({', '.join(port.swept_qubits)}): RF {(first + ifs[0]) / 1e9:.4f}-"
            f"{(last + ifs[-1]) / 1e9:.4f} GHz, LO {first / 1e9:.4f}-{last / 1e9:.4f} GHz"
        )

    node.namespace["sweep_axes"] = {
        "qubit": xr.DataArray(qubits.get_names()),
        "detuning": xr.DataArray(ifs, attrs={"long_name": "intermediate frequency", "units": "Hz"}),
    }

    operation = node.parameters.operation
    amplitude = node.parameters.operation_amplitude_factor
    n_avg = node.parameters.num_shots
    with program() as node.namespace["qua_program"]:
        I, I_st, Q, Q_st, n, n_st = node.machine.declare_qua_variables()
        df = declare(int)  # IF of the readout tone

        for multiplexed_qubits in qubits.batch():
            # Flux points (flux-tunable QPUs) and any calibrated readout amplifier tones
            for qubit in multiplexed_qubits.values():
                node.machine.initialize_qpu(target=qubit)
            align()
            with for_(n, 0, n < n_avg, n + 1):
                save(n, n_st)
                with for_(*from_array(df, ifs)):
                    for i, qubit in multiplexed_qubits.items():
                        rr = qubit.resonator
                        rr.update_frequency(df)
                        rr.measure(operation, amplitude_scale=amplitude, qua_vars=(I[i], Q[i]))
                        rr.wait(rr.depletion_time * u.ns)
                        save(I[i], I_st[i])
                        save(Q[i], Q_st[i])
                    align()

        with stream_processing():
            n_st.save("n")
            for i in range(len(qubits)):
                I_st[i].buffer(len(ifs)).average().save(f"I{i + 1}")
                Q_st[i].buffer(len(ifs)).average().save(f"Q{i + 1}")


# %% {Simulate}
@node.run_action(skip_if=node.parameters.load_data_id is not None or not node.parameters.simulate)
def simulate_qua_program(node: QualibrationNode[Parameters, Quam]) -> None:
    """Simulate the program of the first LO segment."""
    qmm = node.machine.connect()
    with readout_ports_at_segment(node.namespace["plan"], 0):
        config = node.machine.generate_config()
    samples, fig, wf_report = simulate_and_plot(qmm, config, node.namespace["qua_program"], node.parameters)
    node.results["simulation"] = {"figure": fig, "wf_report": wf_report, "samples": samples}


# %% {Execute}
@node.run_action(skip_if=node.parameters.load_data_id is not None or node.parameters.simulate)
def execute_qua_program(node: QualibrationNode[Parameters, Quam]) -> None:
    """Run one job per LO segment and stitch them into "ds_raw"."""
    qmm = node.machine.connect()
    plan = node.namespace["plan"]
    segments = []
    for k in range(plan.n_segments):
        node.log(f"segment {k + 1}/{plan.n_segments}")
        with readout_ports_at_segment(plan, k):
            config = node.machine.generate_config()
        with qm_session(qmm, config, timeout=node.parameters.timeout) as qm:
            job = qm.execute(node.namespace["qua_program"])
            data_fetcher = XarrayDataFetcher(job, node.namespace["sweep_axes"])
            for dataset in data_fetcher:
                progress_counter(
                    data_fetcher.get("n", 0), node.parameters.num_shots, start_time=data_fetcher.t_start
                )
            node.log(job.execution_report())
        segments.append(dataset)
    node.results["ds_raw"] = stitch_segments(segments, plan)


# %% {Load_historical_data}
@node.run_action(skip_if=node.parameters.load_data_id is None)
def load_data(node: QualibrationNode[Parameters, Quam]) -> None:
    """Load a previously acquired dataset."""
    load_data_id = node.parameters.load_data_id
    node.load_from_id(node.parameters.load_data_id)
    node.parameters.load_data_id = load_data_id
    node.namespace["qubits"] = get_qubits(node)


# %% {Analyse_data}
@node.run_action(skip_if=node.parameters.simulate)
def analyse_data(node: QualibrationNode[Parameters, Quam]) -> None:
    """Convert to volts and compute |S21| (mV, dB) and phase."""
    qubits = node.namespace["qubits"]
    node.results["ds_s21"] = ds = process_raw_dataset(node.results["ds_raw"], qubits, node.parameters.operation)
    node.outcomes = log_summary(ds, qubits, log=node.log)


# %% {Plot_data}
@node.run_action(skip_if=node.parameters.simulate)
def plot_data(node: QualibrationNode[Parameters, Quam]) -> None:
    """Plot |S21| vs RF frequency."""
    fig = plot_s21(node.results["ds_s21"], node.namespace["qubits"])
    plt.show()
    node.results["figures"] = {"s21": fig}


# %% {Save_results}
@node.run_action()
def save_results(node: QualibrationNode[Parameters, Quam]) -> None:
    node.save()
