# 0006. Passive tri-state liveness; comms loss holds `CONNECTED`

Status: accepted. Source: #15 (liveness), #7 (consumer). Open details in spec Q-1 and Q-2.

## Context

With one rectifier per bus, discovery reduces to one question: is the configured rectifier talking? The R48 broadcasts telemetry unsolicited (path B), but whether this firmware revision does so is on the list of open hardware items (R, Open items 4). The protocol reference gives heuristics from the anikrooz library: 20 s silent means AC assumed off, 25 s means re-init the bus (R, Fault/alarm reporting). When the CAN link drops, the rectifier reverts to its permanent failsafe, about 54 V (ADR-0004).

## Decision

- **Liveness is passive frame presence**: the age of the last received frame. There is no poll by default. An optional `poll_interval` knob stays off.
- **`liveness_state` is a tri-state enum**: `ONLINE`; `AC_ASSUMED_OFF` when stale for more than `ac_off_after_s` (20); `OFFLINE` when stale for more than `reinit_after_s` (25). `OFFLINE` triggers a bus re-init. Both thresholds are YAML knobs.
- **One source of truth.** `can_comms_lost` is `liveness_state != ONLINE`, derived. The interlock consumes it. No second detector exists.
- **Boot starts `OFFLINE`.** `CONNECTING` needs an `ONLINE` rectifier. If the state is still `OFFLINE` after `boot_presence_timeout_s` (about 10 s), the hub raises `rectifier_not_found` and the interlock stays `ISOLATED`.
- **Nothing is persisted.** Liveness is an observation, re-derived on boot. (Contrast the setpoint, which is a command.)
- **While `CONNECTED`, loss of comms keeps the contactor closed** and raises `can_comms_lost`. The rectifier falls back to its own failsafe, so staying connected keeps charging at a safe value. Opening would stop charging with no safety gain, and the hub could not send CAN-off first anyway.
- `AC_ASSUMED_OFF` is a normal operating state, not an alarm. It is the "power-cycle wanted" signal for the Home Assistant Zigbee automation.

## Rejected alternatives

- **An explicit keepalive or poll as the default.** Whether a probe is needed to separate "rectifier dead" from "bus dead" is a hardware question deferred to #14.
- **A separate `online` binary sensor next to `can_comms_lost`.** Two detectors drift.
- **Opening the contactor on comms loss.** See above.
- **Persisting liveness.** Stale by the time of the next boot.

## Consequences

- **Accepted limitation:** while telemetry is dark the hub cannot see overvoltage. The rectifier's hardware failsafe is the backstop (#7). That holds only if a safe failsafe has been committed (spec Q-23).
- The 20 s and 25 s thresholds make `AC_ASSUMED_OFF` last only 5 s before `OFFLINE` as the sources are written. A rectifier with AC removed for minutes would sit in `OFFLINE` and re-init. Spec Q-1 lists this and its two readings.
- The reaction to comms loss in states other than `CONNECTED` is not specified (spec Q-4).
- Frame cadence from the OE3KAR capture is about 3 s for the keepalive type `0x12` (unverified), well inside both thresholds (R, OE3KAR addendum).
