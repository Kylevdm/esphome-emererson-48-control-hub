# 0004. Two-tier setpoint safety: volatile live setpoint, permanent failsafe, reject out of range

Status: accepted. Source: #6; protocol facts from `docs/research/r48-can-protocol.md`.

## Context

The rectifier accepts volatile writes (`0x21` voltage, `0x22` current limit) that expire after about 30 s, and permanent writes (`0x24`, `0x19`) that persist across power cycles. Permanent flash has an unknown write-cycle limit (R, Writable commands). The main hazard is overvoltage into the battery.

## Decision

- **Normal operation writes only volatile values**, re-sent about every 15 s. This causes zero flash wear.
- **The permanent registers are written only by an explicit "commit failsafe" action.** The failsafe is a conservative value (the example is about 54 V), well below the ceiling. When comms or the ESP die, the rectifier reverts to it. That reversion is the failsafe mechanism: nothing the ESP does at runtime provides it.
- The effective limit is the intersection of the per-rectifier config window and the **hard ceiling in code: 58.4 V and 62.5 A**. The window must lie inside the ceiling.
- **An out-of-range write is rejected, not clamped.** The setpoint stays as it was, nothing goes to the rectifier, and the rejection is surfaced as a log line and a status entity. This holds for the live path and the commit path alike.
- **Boot restore.** The hub keeps the last live setpoint in its own flash. After boot or reconnect it restores that setpoint (by a volatile write) only if the voltage is below the boot gate (about 54.4 V). At or above the gate it writes nothing and waits for a human.
- The calibration values stay in YAML: `current_cal`, the telemetry divisors, the gate and the re-send interval.

## Rejected alternatives

- **Silent clamping.** A clamped value the operator did not ask for hides a mistake.
- **Writing permanent registers on every change.** Wears the rectifier's flash.
- **The ceiling as the failsafe.** Defeats the purpose of falling back to safety.
- **Unconditional boot restore.** Anything aggressive must be human-gated.

## Consequences

- Commit failsafe is the only code path that touches permanent storage. It needs the same reject check as the live path.
- The AC input limit (`0x1A`) has no permanent path and no hard ceiling in #6. `ac_input_max` is optional (spec Q-9).
- The boot gate compares against the restored setpoint in #6 and against the telemetry output voltage in #7. See spec Q-3.
- The `0x24` / `0x19` write behaviour is unverified until slice 5's bench (#10).
