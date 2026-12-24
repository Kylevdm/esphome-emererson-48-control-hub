"""Deterministic rectifier on one in-memory bus. No hub decisions."""

from dataclasses import dataclass
from math import isfinite

from .codec import (
    Control, Frame, Pid, Query, Register, Reply, RestartAfterOvervoltage, Setpoint,
    Status, Sync, UNDERVOLTAGE_OR_OVERLOAD, WalkIn, current_amps, decode_command,
    decode_float, encode_float, encode_telemetry, wire_current,
)
from .electrical import Load, OpenLoad, Output, check_voltage, operating_point
from .profile import DEFAULT, Profile, check_ms


@dataclass
class Clock:
    """Integer simulated time; move it only through its rectifier's advance()."""

    now_ms: int = 0

    def __post_init__(self) -> None:
        check_ms(self.now_ms)


@dataclass(frozen=True)
class TimedFrame:
    ms: int
    frame: Frame


@dataclass(frozen=True)
class IgnoredFrame:
    ms: int
    frame: Frame
    reason: str


@dataclass(frozen=True)
class LiveWrite:
    value: float
    expires_ms: int | None


class Rectifier:
    def __init__(self, clock: Clock, profile: Profile = DEFAULT, load: Load = OpenLoad(),
                 *, appearance_delay_ms: int = 0) -> None:
        check_ms(appearance_delay_ms)
        self.clock = clock
        self.profile = profile
        self.load = load
        self.contactor_closed = False
        self.silent_bus = False  # rectifier-to-hub only
        self.hub_frames_lost = False
        self.path_b_warning = False
        self._forced_voltage: float | None = None
        self._corrupt_next = False
        self._ac_present = True
        self._appears_at = clock.now_ms + appearance_delay_ms
        self._next_broadcast = self._appears_at + profile.broadcast_period_ms
        self._failsafe_voltage = 54.0
        self._failsafe_current = self._float32(wire_current(62.5))
        self.permanent_writes = 0
        self.ignored: list[IgnoredFrame] = []
        self._live: dict[Register, LiveWrite] = {}
        self._reset_volatile()

    @staticmethod
    def _float32(value: float) -> float:
        return decode_float(encode_float(value, "big"), "big")

    @property
    def powered(self) -> bool:
        return self._ac_present and self.clock.now_ms >= self._appears_at

    @property
    def dc_on(self) -> bool:
        return self.powered and not (self.control.ac_off or self.control.dc_off)

    def _reset_volatile(self) -> None:
        self._live.clear()
        self.control = Control()
        self.restart_state: int | None = None
        self.walk_in = WalkIn(False)
        self._ramp_started: int | None = None

    def set_ac(self, present: bool) -> None:
        """Remove or restore physical AC; not the CAN AC-off flag."""
        if self._ac_present == present:
            return
        self._ac_present = present
        if not present:
            self._reset_volatile()
        else:
            start = max(self.clock.now_ms, self._appears_at)
            self._next_broadcast = start + self.profile.broadcast_period_ms

    def force_output_voltage(self, voltage: float | None) -> None:
        if voltage is not None:
            check_voltage(voltage)
        self._forced_voltage = voltage

    def corrupt_next_frame(self) -> None:
        self._corrupt_next = True

    def _deliver(self, frame: Frame) -> list[Frame]:
        if self.silent_bus:
            return []
        if self._corrupt_next:
            self._corrupt_next = False
            return [Frame(frame.id, frame.data[:-1])]
        return [frame]

    def advance(self, ms: int) -> list[TimedFrame]:
        """Advance by ms, including broadcasts at the destination timestamp."""
        check_ms(ms)
        end = self.clock.now_ms + ms
        frames: list[TimedFrame] = []
        if self._ac_present and self.profile.broadcast_unprompted:
            while self._next_broadcast <= end:
                self.clock.now_ms = self._next_broadcast
                self._next_broadcast += self.profile.broadcast_period_ms
                if self.silent_bus:
                    continue
                output = self.output
                status = Status(0x12, output.voltage, output.current,
                                UNDERVOLTAGE_OR_OVERLOAD if self.path_b_warning else 0)
                # Raises if the profile's scaling cannot carry the value (/4 mA above
                # ~16.38 A). Dropping the frame would look like comms loss to the hub.
                frame = encode_telemetry(status, self.profile)
                frames.extend(TimedFrame(self.clock.now_ms, f) for f in self._deliver(frame))
        self.clock.now_ms = end
        return frames

    def _value(self, register: Register, fallback: float | None) -> float | None:
        live = self._live.get(register)
        if live is not None and (live.expires_ms is None or self.clock.now_ms < live.expires_ms):
            return live.value
        return fallback

    @property
    def voltage_setpoint(self) -> float:
        value = self._value(Register.LIVE_VOLTAGE, self._failsafe_voltage)
        assert value is not None
        return value

    @property
    def current_limit_fraction(self) -> float:
        value = self._value(Register.LIVE_CURRENT, self._failsafe_current)
        assert value is not None
        return value

    @property
    def ac_input_limit(self) -> float | None:
        return self._value(Register.AC_LIMIT, None)

    @property
    def output(self) -> Output:
        target = self.voltage_setpoint
        if self.dc_on and self._ramp_started is not None:
            elapsed = self.clock.now_ms - self._ramp_started
            target *= min(1.0, elapsed / self.profile.walk_in_ms)
        point = operating_point(self.load, self.contactor_closed, self.dc_on, target,
                                current_amps(self.current_limit_fraction))
        if self.dc_on and self._forced_voltage is not None:
            # Inject a voltage observation; do not solve another electrical circuit.
            return Output(self._forced_voltage, point.current)
        return point

    def _write(self, write: Setpoint) -> None:
        register, value = write.register, write.value
        current_floor = (wire_current(5.5) if self.profile.current_range == "amps" else 0.10)
        if not isfinite(value):
            raise ValueError("non-finite setpoint")
        if register in (Register.LIVE_VOLTAGE, Register.FAILSAFE_VOLTAGE):
            if not 41.0 <= value <= 58.5:
                raise ValueError("voltage outside protocol range")
        elif register in (Register.LIVE_CURRENT, Register.FAILSAFE_CURRENT):
            # Tolerance: a hub rounding A/62.5*121/100 in binary32 lands a step off.
            if not current_floor - 1e-6 <= value <= 1.21 + 1e-6:
                raise ValueError("DC current limit outside protocol range")
        elif value < 0:
            raise ValueError("negative AC input current limit (simulator rule)")

        if register == Register.FAILSAFE_VOLTAGE:
            self._failsafe_voltage = value
            self.permanent_writes += 1
        elif register == Register.FAILSAFE_CURRENT:
            self._failsafe_current = value
            self.permanent_writes += 1
        else:
            expires = self.clock.now_ms + self.profile.volatile_expiry_ms
            if register == Register.AC_LIMIT and not self.profile.ac_limit_expires:
                self._live[register] = LiveWrite(value, None)
            else:
                self._live[register] = LiveWrite(value, expires)

    def _query(self, pid: Pid) -> list[Frame]:
        output = self.output
        value = {
            Pid.VOLTAGE: output.voltage,
            Pid.CURRENT: output.current,
            Pid.CURRENT_LIMIT: self.current_limit_fraction,
            Pid.TEMPERATURE: 25.0,
            Pid.AC_VOLTAGE: 230.0 if not self.control.ac_off else 0.0,
        }[pid]
        return self._deliver(encode_telemetry(Reply(pid, value), self.profile))

    def receive(self, frame: Frame) -> list[Frame]:
        """Deliver a hub frame at the current simulated time; return immediate replies."""
        # Real rectifier handling of malformed/out-of-range commands is unknown.
        try:
            if not self.powered:
                raise ValueError("rectifier unpowered or not yet present")
            if self.hub_frames_lost:
                raise ValueError("hub frame lost")
            command = decode_command(frame, self.profile)
            match command:
                case Setpoint():
                    self._write(command)
                case Control():
                    was_on = self.dc_on
                    self.control = command  # replace all four flags
                    if not self.dc_on:
                        self._ramp_started = None
                    elif not was_on and self.walk_in.enabled:
                        self._ramp_started = self.clock.now_ms
                case Query(pid):
                    return self._query(pid)
                case WalkIn(enabled):
                    self.walk_in = command
                    self._ramp_started = self.clock.now_ms if enabled and self.dc_on else None
                case RestartAfterOvervoltage(state):
                    self.restart_state = state
                case Sync():
                    raise ValueError("SYNC behavior unspecified")
        except ValueError as error:
            self.ignored.append(IgnoredFrame(self.clock.now_ms, frame, str(error)))
        return []
