"""Pure codecs for spec §5. No bus access and no setpoint policy."""

from dataclasses import dataclass
from enum import IntEnum
from struct import pack, unpack

from .profile import ByteOrder, DEFAULT, Profile, REPLY_IDS

SET_ID = 0x0607FF83
CONTROL_ID = 0x06080783
QUERY_ID = 0x06000783
STATUS_ID = 0x0707F803
SYNC_IDS = (0x0707FF83, 0x0717FF83)
STATUS_TYPES = (0x01, 0x02, 0x03, 0x04, 0x11, 0x12)
UNDERVOLTAGE_OR_OVERLOAD = 0x10


@dataclass(frozen=True)
class Frame:
    id: int
    data: bytes

    def __post_init__(self) -> None:
        if type(self.id) is not int or not 0 <= self.id < 1 << 29:
            raise ValueError("CAN ID must be an unsigned 29-bit integer")
        if type(self.data) is not bytes or len(self.data) > 8:
            raise ValueError("CAN payload must be bytes of length 0 through 8")


class Register(IntEnum):
    LIVE_VOLTAGE = 0x21
    LIVE_CURRENT = 0x22
    AC_LIMIT = 0x1A
    FAILSAFE_VOLTAGE = 0x24
    FAILSAFE_CURRENT = 0x19


class Pid(IntEnum):
    VOLTAGE = 1
    CURRENT = 2
    CURRENT_LIMIT = 3  # raw fraction: multiply by 100 for percent
    TEMPERATURE = 4
    AC_VOLTAGE = 5


@dataclass(frozen=True)
class Setpoint:
    register: Register
    value: float  # wire quantity, not amperes for DC current limit


@dataclass(frozen=True)
class Control:
    dc_off: bool = False
    fan_full: bool = False
    identify: bool = False
    ac_off: bool = False


@dataclass(frozen=True)
class Query:
    pid: Pid


@dataclass(frozen=True)
class WalkIn:
    enabled: bool  # the documented optional duration does not fit in 8 bytes


@dataclass(frozen=True)
class RestartAfterOvervoltage:
    state: int


@dataclass(frozen=True)
class Sync:
    id: int
    payload: bytes  # opaque: no layout is specified in §5.2


@dataclass(frozen=True)
class Reply:
    pid: Pid
    value: float


@dataclass(frozen=True)
class Status:
    message_type: int
    voltage: float
    current: float  # A
    flags: int = 0
    opaque_word: int = 0x19DC

    @property
    def undervoltage_or_overload(self) -> bool:
        return bool(self.flags & UNDERVOLTAGE_OR_OVERLOAD)


type Command = Setpoint | Control | Query | WalkIn | RestartAfterOvervoltage | Sync
type Telemetry = Reply | Status


def encode_float(value: float, order: ByteOrder) -> bytes:
    return pack("<f" if order == "little" else ">f", value)


def decode_float(data: bytes, order: ByteOrder) -> float:
    return unpack("<f" if order == "little" else ">f", data)[0]


def wire_current(amps: float) -> float:
    return amps / 62.5 * 1.21


def current_amps(fraction: float) -> float:
    # Use the same binary32 rated endpoint as the wire bounds.
    return fraction / decode_float(encode_float(1.21, "big"), "big") * 62.5


def encode_command(command: Command, profile: Profile = DEFAULT) -> Frame:
    prefix = b"\x03\xf0\x00"
    match command:
        case Setpoint(register, value):
            return Frame(SET_ID, prefix + bytes((Register(register),))
                         + encode_float(value, profile.command_byte_order))
        case Control(dc_off, fan_full, identify, ac_off):
            flags = dc_off << 7 | fan_full << 4 | identify << 3 | ac_off << 2 | 1
            return Frame(CONTROL_ID, bytes((0, 0xF0, flags, 0x80, 0, 0, 0, 0)))
        case Query(pid):
            return Frame(QUERY_ID, bytes((1, 0xF0, 0, Pid(pid))) + bytes(4))
        case WalkIn(enabled):
            return Frame(SET_ID, prefix + bytes((0x32, 0, enabled, 0, 0)))
        case RestartAfterOvervoltage(state):
            return Frame(SET_ID, prefix + bytes((0x39, 0, state, 0, 0)))
        case Sync(can_id, payload) if can_id in SYNC_IDS:
            return Frame(can_id, payload)
    raise ValueError("unknown command")


def _pid(raw: int) -> Pid:
    try:
        return Pid(raw)
    except ValueError:
        raise ValueError(f"unknown pid 0x{raw:02X}") from None


def decode_command(frame: Frame, profile: Profile = DEFAULT) -> Command:
    can_id, data = frame.id, frame.data
    if can_id in SYNC_IDS:
        return Sync(can_id, data)
    if can_id not in (SET_ID, CONTROL_ID, QUERY_ID):
        raise ValueError("unknown ID")
    if len(data) != 8:
        raise ValueError("wrong command length")
    if can_id == CONTROL_ID:
        flags = data[2]
        if data[:2] != b"\x00\xf0" or data[3:] != b"\x80" + bytes(4) or flags & 0x63 != 1:
            raise ValueError("invalid control payload")
        return Control(*(bool(flags & bit) for bit in (0x80, 0x10, 0x08, 0x04)))
    if can_id == QUERY_ID:
        if data[:3] != b"\x01\xf0\x00" or data[4:] != bytes(4):
            raise ValueError("invalid query payload")
        return Query(_pid(data[3]))
    command = data[3]
    if data[:2] != b"\x03\xf0":
        raise ValueError("invalid set prefix")
    if data[2] != 0:
        raise ValueError("invalid set prefix")
    if command in (0x32, 0x39):
        if data[4] != 0 or data[6:] != bytes(2) or (command == 0x32 and data[5] > 1):
            raise ValueError("invalid state payload")
        return WalkIn(bool(data[5])) if command == 0x32 else RestartAfterOvervoltage(data[5])
    try:
        register = Register(command)
    except ValueError:
        raise ValueError(f"unknown command 0x{command:02X}") from None
    return Setpoint(register, decode_float(data[4:], profile.command_byte_order))


def encode_telemetry(telemetry: Telemetry, profile: Profile = DEFAULT) -> Frame:
    match telemetry:
        case Reply(pid, value):
            return Frame(profile.reply_id, bytes((1, 0xF0, 0, Pid(pid)))
                         + encode_float(value, profile.reply_byte_order))
        case Status(kind, voltage, current, flags, word):
            if kind not in STATUS_TYPES:
                raise ValueError("unknown status type")
            voltage_raw = round(voltage * profile.voltage_divisor)
            current_raw = round(current * (4000 if profile.current_scale == "quarter" else 500))
            if not (0 <= voltage_raw <= 0xFFFF and 0 <= current_raw <= 0xFFFF):
                raise ValueError("telemetry outside path B field width")
            return Frame(STATUS_ID, bytes((kind,)) + voltage_raw.to_bytes(2, "big")
                         + bytes((flags,)) + word.to_bytes(2, "big") + current_raw.to_bytes(2, "big"))
    raise ValueError("unknown telemetry")


def decode_telemetry(frame: Frame, profile: Profile = DEFAULT) -> Telemetry:
    can_id, data = frame.id, frame.data
    if can_id not in (*REPLY_IDS, STATUS_ID):
        raise ValueError("unknown telemetry ID")
    if len(data) != 8:
        raise ValueError("wrong telemetry length")
    if can_id in REPLY_IDS:
        # Only the PID position and float are modelled; other header bytes are opaque.
        return Reply(_pid(data[3]), decode_float(data[4:], profile.reply_byte_order))
    if data[0] not in STATUS_TYPES:
        raise ValueError("unknown status type")
    raw_current = int.from_bytes(data[6:], "big")
    return Status(data[0], int.from_bytes(data[1:3], "big") / profile.voltage_divisor,
                  raw_current / (4000 if profile.current_scale == "quarter" else 500),
                  data[3], int.from_bytes(data[4:6], "big"))
