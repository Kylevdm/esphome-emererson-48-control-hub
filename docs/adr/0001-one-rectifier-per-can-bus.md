# 0001. One rectifier per CAN bus, up to 4 per ESP

Status: accepted. Revisit trigger: #5 / #14. Source: #2, #4, #12, #13.

## Context

The R48 has no user-settable CAN address. In every public capture, all commands are obeyed by every rectifier on the bus, and all rectifiers answer on the same IDs, so their replies collide (R, "Addressing"; #2). The 29-bit ID has a decoded `DSTADDR` field and the Vertiv manuals describe an "Address Code" and an identify state. No source has a tested assignment handshake (A, Verdict; #13). Hardware capture with two rectifiers on one bus (#14) is the only thing that would settle this.

#12 first chose "strings": one bus per string, with 1..N parallel rectifiers sharing one setpoint and reporting aggregate telemetry. #4 then collapsed that to one rectifier per bus.

## Decision

- The domain primitive is the **rectifier**. One CAN bus (one MCP2515) holds exactly one rectifier and one contactor. At most 4 per ESP.
- To control more rectifiers, add another ESP. Never put two rectifiers on a bus.
- Rectifier identity comes from configuration (`bus: N`). Nothing is discovered, so there is no slot pool and no discovery subsystem.
- Per-rectifier setpoints and telemetry are direct, in amps and volts. Identify (flash LED) works per rectifier, because blinking the bus blinks the one rectifier.

## Rejected alternatives

- **Shared-bus gang (#12 option b / string model).** Needs member count, ×N current scaling, aggregate-only telemetry and load-share handling. Same-ID replies from several rectifiers collide (unverified, hardware-verify). It cannot identify one rectifier.
- **Auto-discovery of N rectifiers on one bus (#11's original wording).** Not achievable without the unreversed addressing handshake.
- **Build on the OEM addressing now.** Only the ID layout is decoded. The handshake is untested in public sources, and the only attempt (masterq's code) has not been tried on more than one physical rectifier (A §1).

## Consequences

- #4 stands only because the handshake is unreversed. If #14 shows per-unit addressing works, multi-unit-per-bus reopens and this ADR is revisited. #5 closes as "no addressing subsystem" if it does not (#1, #5).
- The invariant slices (clamp, interlock, liveness, telemetry, transport, pins) survive either outcome (#10).
- The 4-per-ESP ceiling is reachable only on MCP2515 builds on WROOM or S3 (ADR-0002).
