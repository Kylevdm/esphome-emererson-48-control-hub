# 0005. Contactor interlock: fail-open, CAN leads and the contactor follows, overvoltage is the only trip

Status: accepted. Source: #7. Depends on ADR-0004 and ADR-0006.

## Context

Closing a contactor between a battery and a rectifier at mismatched voltage causes a battery over-current fault. The owner's manual procedure is to bring the rectifier to the matched voltage first and close the breaker last. Opening or closing under load must not damage hardware. The contactor is a TE Kilovac LEV200A4ANA: normally-open, energize-to-close, rated to make and break under load, with no auxiliary contact (#7).

The purpose is a galvanic backstop to an untrusted CAN-off, a remote service disconnect, and anti-backfeed for parallel rectifiers.

## Decision

- **Fail-open.** The contactor rests open. A GPIO low or an ESP that is off means open (ADR-0009).
- **CAN leads, contactor follows.**
  - Connect: CAN on with walk-in enabled, ramp the voltage to `connect_voltage` (54.4 V), then close the contactor last.
  - Disconnect: CAN off, wait a short fixed settle (about 200 ms–1 s), then open. The settle is a courtesy for contact life, not a gate. The disconnect does not read telemetry.
- **Overvoltage is the sole emergency-open trigger.** Output voltage above `battery_over_voltage` (about 57 V, below the 58.4 V ceiling) opens the contactor at once with no settle and latches `FAULT_LATCHED`. **Only a human or Home Assistant re-arm clears it. The hub never reconnects by itself** into the condition that caused it.
- **Open-loop actuation.** The coil is commanded, and the effect is checked through telemetry within a timeout. A mismatch between command and effect is an interlock fault.
- Other faults (the undervoltage/overload bit and the rest of the alarm bitmap) are not trip conditions until a bench capture reveals them (#7, #14).

## Rejected alternatives

- **A "verify current under 1 A" gate before opening.** Stale telemetry could strand the contactor closed.
- **Opening on CAN loss** (ADR-0006).
- **A normally-closed contactor or a NO/NC config knob.** The part is fixed normally-open. The GPIO is enough.
- **Tripping on overcurrent.** The DC current-limit setpoint already bounds it.
- **Tripping on the undocumented fault flags.** Their meaning is not reverse-engineered, and the spec does not invent trip conditions.
- **Hot-closing a mismatched source.** The failure the manual procedure exists to avoid.

## Consequences

- An ESP reset while `CONNECTED` opens the contactor, because the relay pin goes low. This follows from fail-open (ADR-0009). The hub restarts in `ISOLATED` and reconnects only under ADR-0007.
- The contactor's position is not sensed. If the rectifier's telemetry cannot show whether the contactor closed at matched voltage, the closure check is weak (spec Q-6).
- The transitions and guards are in `docs/spec.md` §8. Several (state, event) pairs are not specified by #7 and are listed there as open (spec Q-4 to Q-6).
- The contactor and walk-in behaviour are unverified until slice 6's bench (#10).
