"""Scripted inputs and synthetic timed transcripts; no hub logic."""

from dataclasses import fields
from typing import Callable

from .codec import (
    Command, Control, Frame, Pid, Query, Register, Setpoint, WalkIn, encode_command, wire_current,
)
from .electrical import Battery, Load, OpenLoad, ResistiveLoad
from .profile import PROFILES, Profile
from .rectifier import Clock, Rectifier


class Script:
    def __init__(self, profile: Profile, load: Load = OpenLoad(), *, delay: int = 0) -> None:
        self.profile = profile
        self.rectifier = Rectifier(Clock(), profile, load, appearance_delay_ms=delay)
        self.rows: list[str] = []
        match load:
            case OpenLoad():
                self.event("load open")
            case ResistiveLoad(ohms):
                self.event(f"load resistive {ohms}")
            case Battery(voltage, ohms):
                self.event(f"load battery {voltage} {ohms}")
        if delay:
            self.event(f"appearance_delay {delay}")

    @property
    def now(self) -> int:
        return self.rectifier.clock.now_ms

    def _frame(self, ms: int, direction: str, frame: Frame) -> None:
        self.rows.append(f"{ms} {direction} {frame.id:08X} {frame.data.hex().upper() or '-'}")

    def at(self, ms: int) -> None:
        for timed in self.rectifier.advance(ms - self.now):
            self._frame(timed.ms, "rx", timed.frame)

    def event(self, text: str) -> None:
        self.rows.append(f"{self.now} event {text}")

    def send(self, command: Command) -> None:
        frame = encode_command(command, self.profile)
        self._frame(self.now, "tx", frame)
        for reply in self.rectifier.receive(frame):
            self._frame(self.now, "rx", reply)

    def voltage(self, value: float, register: Register = Register.LIVE_VOLTAGE) -> None:
        self.send(Setpoint(register, value))

    def ac(self, present: bool) -> None:
        self.event(f"ac {'on' if present else 'off'}")
        self.rectifier.set_ac(present)

    def close_contactor(self) -> None:
        self.event("contactor closed")
        self.rectifier.contactor_closed = True


def steady(profile: Profile) -> Script:
    s = Script(profile, ResistiveLoad(12.0))
    s.at(3000)
    for pid in Pid:
        s.send(Query(pid))
    s.at(9000)
    return s


def _refresh(profile: Profile, *, stop: bool) -> Script:
    s = Script(profile)
    for ms in (0, 15000, 30000):
        s.at(ms)
        s.voltage(52.0)
    if not stop:
        s.at(45000)
        s.voltage(52.0)
    for ms in (59999, 60000, 60001):
        s.at(ms)
        s.send(Query(Pid.VOLTAGE))
    return s


def refresh(profile: Profile) -> Script:
    return _refresh(profile, stop=False)


def reversion(profile: Profile) -> Script:
    return _refresh(profile, stop=True)


def commit_failsafe(profile: Profile) -> Script:
    s = Script(profile)
    s.voltage(53.0, Register.FAILSAFE_VOLTAGE)
    s.send(Setpoint(Register.FAILSAFE_CURRENT, wire_current(25.0)))
    s.voltage(55.0)
    s.send(Setpoint(Register.LIVE_CURRENT, wire_current(30.0)))
    s.send(Setpoint(Register.AC_LIMIT, 4.0))
    s.send(Control(dc_off=True, identify=True))
    s.at(1000)
    s.ac(False)
    s.at(2000)
    s.ac(True)
    s.send(Query(Pid.VOLTAGE))
    s.send(Query(Pid.CURRENT_LIMIT))
    s.at(5000)
    return s


def ac_loss(profile: Profile) -> Script:
    s = Script(profile)
    s.at(3000)
    s.send(Query(Pid.VOLTAGE))  # anchor even when path B is quiet
    s.ac(False)
    for age in (19999, 20000, 20001, 24999, 25000, 25001):
        s.at(3000 + age)
        s.event("sample")
    s.at(30000)
    s.ac(True)
    s.at(33000)
    s.send(Query(Pid.VOLTAGE))
    return s


def connect_walk_in(profile: Profile) -> Script:
    s = Script(profile, Battery(53.0, 0.2))
    s.send(Control(dc_off=True))
    s.voltage(54.4)
    s.send(WalkIn(True))
    s.send(Control())
    # The script chooses the time; it does not inspect telemetry to decide.
    duration = profile.walk_in_ms
    s.at(duration // 2)
    s.send(Query(Pid.VOLTAGE))
    s.at(duration)
    s.send(Query(Pid.VOLTAGE))
    s.close_contactor()
    s.send(Query(Pid.CURRENT))
    s.at(duration + profile.broadcast_period_ms)
    return s


def overvoltage(profile: Profile) -> Script:
    s = Script(profile, Battery(53.0, 0.2))
    s.close_contactor()
    s.at(3000)
    s.event("force_voltage 58.0")
    s.rectifier.force_output_voltage(58.0)
    s.send(Query(Pid.VOLTAGE))
    s.at(6000)
    return s


def late_appearance(profile: Profile) -> Script:
    s = Script(profile, delay=11000)
    s.at(10000)
    s.send(Query(Pid.VOLTAGE))
    s.at(11000)
    s.send(Query(Pid.VOLTAGE))
    s.at(11000 + profile.broadcast_period_ms)
    return s


SCENARIOS: dict[str, Callable[[Profile], Script]] = {
    "steady": steady,
    "refresh": refresh,
    "reversion": reversion,
    "commit-failsafe": commit_failsafe,
    "ac-loss": ac_loss,
    "connect-walk-in": connect_walk_in,
    "overvoltage": overvoltage,
    "late-appearance": late_appearance,
}


def render(name: str, profile_name: str = "default") -> str:
    profile = PROFILES[profile_name]
    script = SCENARIOS[name](profile)
    settings = " ".join(f"{field.name}={getattr(profile, field.name)}" for field in fields(profile))
    return "\n".join([f"# synthetic r48-sim v1 scenario={name} profile={profile_name} {settings}",
                      *script.rows, f"{script.now} event end", ""])


def vector_cases() -> dict[str, tuple[str, str]]:
    cases = {f"{name}.txt": (name, "default") for name in SCENARIOS}
    for profile in ("voltage-1022", "current-double", "command-big", "reply-little",
                    "query-only", "reply-8007"):
        scenario = "refresh" if profile == "command-big" else "steady"
        cases[f"{scenario}--{profile}.txt"] = (scenario, profile)
    return cases
