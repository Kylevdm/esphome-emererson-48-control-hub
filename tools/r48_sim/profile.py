"""Switchable, unverified readings for the synthetic rectifier."""

from dataclasses import dataclass
from typing import Literal

REPLY_IDS = (0x060F8003, 0x060F8007)
ByteOrder = Literal["little", "big"]


def check_ms(value: int, *, positive: bool = False) -> None:
    if type(value) is not int or value < int(positive):
        raise ValueError("expected integer milliseconds in range")


@dataclass(frozen=True)
class Profile:
    voltage_divisor: int = 1024  # Q-13; R, Addendum
    current_scale: Literal["quarter", "double"] = "quarter"  # Q-13; R, addendum
    command_byte_order: ByteOrder = "little"  # Q-13; R, Endianness disagreement
    reply_byte_order: ByteOrder = "big"  # Q-13; R, Endianness disagreement
    broadcast_unprompted: bool = True  # R, Open items 4
    broadcast_period_ms: int = 3000  # R, Addendum
    volatile_expiry_ms: int = 30000  # R, Writable commands
    reply_id: int = REPLY_IDS[0]  # §5.3; R, CAN identifiers
    ac_limit_expires: bool = True  # Q-9
    current_range: Literal["amps", "percent"] = "amps"  # Q-14, differing low ends
    walk_in_ms: int = 6000  # Q-16; simulator ramp duration; no wire form is known to fit

    def __post_init__(self) -> None:
        if type(self.voltage_divisor) is not int or self.voltage_divisor not in (1024, 1022):
            raise ValueError("voltage_divisor must be 1024 or 1022")
        if self.current_scale not in ("quarter", "double"):
            raise ValueError("current_scale must be quarter or double")
        if any(order not in ("little", "big") for order in
               (self.command_byte_order, self.reply_byte_order)):
            raise ValueError("byte order must be little or big")
        if type(self.reply_id) is not int or self.reply_id not in REPLY_IDS:
            raise ValueError("unknown path A reply ID")
        if type(self.broadcast_unprompted) is not bool or type(self.ac_limit_expires) is not bool:
            raise ValueError("expected bool profile switches")
        if self.current_range not in ("amps", "percent"):
            raise ValueError("current_range must be amps or percent")
        for duration in (self.broadcast_period_ms, self.volatile_expiry_ms, self.walk_in_ms):
            check_ms(duration, positive=True)


DEFAULT = Profile()
PROFILES = {
    "default": DEFAULT,
    "voltage-1022": Profile(voltage_divisor=1022),
    "current-double": Profile(current_scale="double"),
    "command-big": Profile(command_byte_order="big"),
    "reply-little": Profile(reply_byte_order="little"),
    "query-only": Profile(broadcast_unprompted=False),
    "reply-8007": Profile(reply_id=REPLY_IDS[1]),
    "ac-limit-holds": Profile(ac_limit_expires=False),
    "current-percent": Profile(current_range="percent"),
}
