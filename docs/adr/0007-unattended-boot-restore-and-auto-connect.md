# 0007. Unattended boot: gated setpoint restore and default auto-connect

Status: accepted. Source: #6 (boot gate), #7 (auto-connect), #15 (presence gate). Open details in spec Q-3 and Q-8.

## Context

After a grid blip or an ESP restart, the owner wants charging to resume without anyone present. The hub starts `ISOLATED` (contactor open). It must not close onto a battery on a dead bus or at an aggressive voltage.

## Decision

- On boot the interlock starts `ISOLATED`.
- If `auto_connect_on_boot` (**default true**) is set **and** the boot gate passes (output voltage below 54.4 V) **and** the rectifier has gone `ONLINE` within `boot_presence_timeout_s`, the hub runs the normal Connect sequence.
- The Connect sequence is the soft sequence of ADR-0005, so there is no inrush.
- The last live setpoint is restored only below the boot gate, as in ADR-0004.
- If the rectifier is not found, the interlock stays `ISOLATED`.

## Rejected alternatives

- **Wait for a human on every boot.** The sources chose unattended recovery for grid blips (#7).
- **Auto-connect with no gate.** A restored aggressive setpoint would be connected without a human.

## Consequences

- Default true is a safety-relevant default. A deployer who does not want unattended closing sets it false.
- What happens when a rectifier appears after `boot_presence_timeout_s` is not specified (spec Q-8).
- Whether "gate passes" means the restored setpoint or the telemetry voltage is not consistent between #6 and #7 (spec Q-3).
- `connect_voltage` equals the gate, 54.4 V. Whether the connect ramp may write a voltage at or above the gate is not specified (spec Q-3).
