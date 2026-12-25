"""Ideal DC circuit for the synthetic rectifier; no transients or battery dynamics."""

from dataclasses import dataclass
from math import isfinite

MAX_FLOAT32 = float.fromhex("0x1.fffffep127")


def check_voltage(voltage: float) -> None:
    if not 0 <= voltage <= MAX_FLOAT32:
        raise ValueError("voltage must be nonnegative and fit in a path A float")


@dataclass(frozen=True)
class OpenLoad:
    pass


@dataclass(frozen=True)
class ResistiveLoad:
    ohms: float

    def __post_init__(self) -> None:
        if not isfinite(self.ohms) or self.ohms <= 0:
            raise ValueError("resistance must be positive and finite")


@dataclass(frozen=True)
class Battery:
    open_circuit_voltage: float
    ohms: float

    def __post_init__(self) -> None:
        check_voltage(self.open_circuit_voltage)
        if not isfinite(self.ohms) or self.ohms <= 0:
            raise ValueError("battery resistance must be positive and finite")


type Load = OpenLoad | ResistiveLoad | Battery


@dataclass(frozen=True)
class Output:
    voltage: float
    current: float


def operating_point(load: Load, contactor_closed: bool, dc_on: bool,
                    target: float, limit: float) -> Output:
    if isinstance(load, Battery) and contactor_closed:
        baseline, resistance = load.open_circuit_voltage, load.ohms
    elif isinstance(load, ResistiveLoad):
        baseline, resistance = 0.0, load.ohms
    else:
        return Output(target if dc_on else 0.0, 0.0)
    if not dc_on or target <= baseline:
        return Output(baseline, 0.0)
    demand = (target - baseline) / resistance
    if demand <= limit:
        return Output(target, demand)
    return Output(baseline + limit * resistance, limit)
