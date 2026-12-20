"""Plan and apply the LO segments of a wide readout sweep.

The MW-FEM reaches at most +/-500 MHz of IF around one LO, so a wide sweep is
measured as a series of LO settings ("segments"). Each segment sweeps the IF from
``lo_notch`` to ``max_if`` above its LO: IFs near 0 are distorted, so they are
never used, and the LOs step by exactly that IF width, so the segments tile the
span on one uniform RF grid with no gaps.

Every readout output port that carries a swept qubit gets its own LO grid, centred
on the readout frequencies of the swept qubits on that port. While a segment runs,
the port's upconverter LO(s), band, the downconverter LO and band of its input
ports, and the ``RF_frequency`` of every resonator on the port are shifted together
(so all IFs, and the generated config, stay valid), and restored afterwards.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterator

import numpy as np

# Upconverter/downconverter LO range of each MW-FEM band [Hz].
MW_FEM_BANDS: dict[int, tuple[float, float]] = {
    1: (50e6, 5.5e9),
    2: (4.5e9, 7.5e9),
    3: (6.5e9, 10.5e9),
}
MW_FEM_MAX_IF_HZ = 500e6


def _port_key(port) -> tuple:
    return (port.controller_id, port.fem_id, port.port_id)


def select_mw_band(lo_hz: float, current_band: int | None = None) -> int:
    """The current band if it still holds ``lo_hz``, else the lowest band that does."""
    if current_band in MW_FEM_BANDS:
        low, high = MW_FEM_BANDS[current_band]
        if low <= lo_hz <= high:
            return int(current_band)
    for band, (low, high) in MW_FEM_BANDS.items():
        if low <= lo_hz <= high:
            return band
    raise ValueError(f"No MW-FEM band reaches an LO of {lo_hz / 1e9:.4f} GHz.")


def _get_port_los(port) -> dict[Any, float]:
    """LO of every upconverter of an MW-FEM output port, keyed as stored."""
    if port.upconverters:
        return {
            key: float(entry["frequency"] if isinstance(entry, dict) else entry.frequency)
            for key, entry in port.upconverters.items()
        }
    return {None: float(port.upconverter_frequency)}


def _set_port_los(port, lo_hz: float) -> None:
    if not port.upconverters:
        port.upconverter_frequency = float(lo_hz)
        return
    for entry in port.upconverters.values():
        if isinstance(entry, dict):
            entry["frequency"] = float(lo_hz)
        else:
            entry.frequency = float(lo_hz)


def _restore_port_los(port, los: dict[Any, float]) -> None:
    if not port.upconverters:
        port.upconverter_frequency = float(los[None])
        return
    for key, lo_hz in los.items():
        entry = port.upconverters[key]
        if isinstance(entry, dict):
            entry["frequency"] = float(lo_hz)
        else:
            entry.frequency = float(lo_hz)


def set_or_follow(obj, attr: str, value: Any) -> None:
    """``setattr(obj, attr, value)``, unless ``attr`` is stored as a QuAM reference.

    QuAM refuses to overwrite a reference, e.g. an input port whose
    ``downconverter_frequency`` is ``#/ports/mw_outputs/.../upconverter_frequency``.
    Such a value follows its target, so once the target is set it already reads
    ``value``: check that instead of writing. Set the referenced value first.
    """
    raw = getattr(obj, "__dict__", {}).get(attr)
    if not (isinstance(raw, str) and raw.startswith("#")):
        setattr(obj, attr, value)
        return
    current = getattr(obj, attr)
    if isinstance(value, (int, float)) and isinstance(current, (int, float)):
        matches = abs(float(current) - float(value)) < 1e-3
    else:
        matches = current == value
    if not matches:
        raise ValueError(
            f"{attr} of {type(obj).__name__} is the reference {raw} (now {current}); "
            f"set what it points to to {value} first."
        )


@dataclass
class ReadoutPort:
    """An MW-FEM readout output port with a swept qubit, and what follows its LO."""

    out_port: Any
    in_ports: list[Any]
    resonators: list[Any]
    """Every resonator on the port, swept or not: they all share its LO."""
    swept_qubits: list[str]
    center_hz: float
    first_lo_hz: float

    @property
    def name(self) -> str:
        con, fem, port = _port_key(self.out_port)
        return f"{con}/fem{fem}/out{port}"


@dataclass
class WideSweepPlan:
    ifs_hz: np.ndarray
    """IF points of every segment (integer Hz), from ``lo_notch`` up to ``max_if``."""
    lo_step_hz: float
    n_segments: int
    ports: list[ReadoutPort]

    def segment_lo_hz(self, port: ReadoutPort, segment: int) -> float:
        return port.first_lo_hz + segment * self.lo_step_hz

    def port_of(self, qubit_name: str) -> ReadoutPort:
        for port in self.ports:
            if qubit_name in port.swept_qubits:
                return port
        raise KeyError(qubit_name)

    def rf_hz(self, qubit_name: str) -> np.ndarray:
        """Probed RF of every point of ``qubit_name``, segment by segment."""
        port = self.port_of(qubit_name)
        return np.concatenate(
            [self.segment_lo_hz(port, k) + self.ifs_hz for k in range(self.n_segments)]
        )


def _resonators_on_port(machine, port) -> list[Any]:
    key = _port_key(port)
    return [
        qubit.resonator
        for qubit in machine.qubits.values()
        if getattr(qubit, "resonator", None) is not None
        and getattr(qubit.resonator, "opx_output", None) is not None
        and _port_key(qubit.resonator.opx_output) == key
    ]


def plan_wide_sweep(
    machine,
    qubits,
    *,
    span_hz: float,
    step_hz: float,
    max_if_hz: float,
    lo_notch_hz: float,
) -> WideSweepPlan:
    """LO grid per readout port and the IF points shared by all segments."""
    step = int(round(step_hz))
    notch = int(round(lo_notch_hz))
    max_if = int(round(max_if_hz))
    if step <= 0:
        raise ValueError("frequency_step_in_mhz must be positive.")
    if max_if > MW_FEM_MAX_IF_HZ:
        raise ValueError(
            f"max_if_in_mhz = {max_if / 1e6:g} exceeds the MW-FEM IF limit of "
            f"{MW_FEM_MAX_IF_HZ / 1e6:g} MHz."
        )
    if not 0 <= notch < max_if:
        raise ValueError("lo_notch_in_mhz must be >= 0 and below max_if_in_mhz.")

    n_if = (max_if - notch) // step
    if n_if < 1:
        raise ValueError("frequency_step_in_mhz is larger than the IF window of a segment.")
    ifs = notch + step * np.arange(n_if, dtype=np.int64)
    lo_step = float(n_if * step)
    n_segments = max(1, int(np.ceil(span_hz / lo_step)))

    ports: dict[tuple, ReadoutPort] = {}
    for qubit in qubits:
        rr = qubit.resonator
        key = _port_key(rr.opx_output)
        if key not in ports:
            resonators = _resonators_on_port(machine, rr.opx_output)
            in_ports, seen = [], set()
            for sibling in resonators:
                in_key = _port_key(sibling.opx_input)
                if in_key not in seen:
                    seen.add(in_key)
                    in_ports.append(sibling.opx_input)
            ports[key] = ReadoutPort(
                out_port=rr.opx_output,
                in_ports=in_ports,
                resonators=resonators,
                swept_qubits=[],
                center_hz=0.0,
                first_lo_hz=0.0,
            )
        ports[key].swept_qubits.append(qubit.name)

    for port in ports.values():
        rfs = [float(machine.qubits[name].resonator.RF_frequency) for name in port.swept_qubits]
        port.center_hz = float(np.mean(rfs))
        covered = n_segments * lo_step
        # First point of the sweep = center - covered/2 = first LO + notch.
        port.first_lo_hz = port.center_hz - covered / 2 - notch
        for k in range(n_segments):
            select_mw_band(port.first_lo_hz + k * lo_step, port.out_port.band)  # fail early

    return WideSweepPlan(ifs_hz=ifs, lo_step_hz=lo_step, n_segments=n_segments, ports=list(ports.values()))


@contextmanager
def readout_ports_at_segment(plan: WideSweepPlan, segment: int) -> Iterator[None]:
    """Retune every planned readout port to its LO of ``segment``; restore on exit."""
    snapshots = []
    for port in plan.ports:
        los = _get_port_los(port.out_port)
        snapshots.append(
            {
                "port": port,
                "out_band": port.out_port.band,
                "los": los,
                "in": [(p.band, p.downconverter_frequency) for p in port.in_ports],
                "rf": [float(rr.RF_frequency) for rr in port.resonators],
                "lo_of_rr": [float(rr.LO_frequency) for rr in port.resonators],
            }
        )
    try:
        for snap in snapshots:
            port: ReadoutPort = snap["port"]
            new_lo = plan.segment_lo_hz(port, segment)
            band = select_mw_band(new_lo, snap["out_band"])
            port.out_port.band = band
            _set_port_los(port.out_port, new_lo)
            # Input ports may reference the output LO / band; those follow already.
            for in_port in port.in_ports:
                set_or_follow(in_port, "band", band)
                set_or_follow(in_port, "downconverter_frequency", float(new_lo))
            for rr, rf, lo in zip(port.resonators, snap["rf"], snap["lo_of_rr"]):
                rr.RF_frequency = float(rf + (new_lo - lo))
        yield
    finally:
        for snap in snapshots:
            port = snap["port"]
            port.out_port.band = snap["out_band"]
            _restore_port_los(port.out_port, snap["los"])
            for in_port, (band, downconverter) in zip(port.in_ports, snap["in"]):
                set_or_follow(in_port, "band", band)
                set_or_follow(in_port, "downconverter_frequency", downconverter)
            for rr, rf in zip(port.resonators, snap["rf"]):
                rr.RF_frequency = rf
