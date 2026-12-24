# 0002. ESPHome `canbus` is the CAN backend abstraction

Status: accepted. Amended by ADR-0003 (logic leaves the lambdas). Source: #3, `docs/research/can-backend-abstraction.md`.

## Context

The hub must run on an MCP2515 (SPI) now and on native TWAI with an SN65HVD230 on a later board. The ESP32, S3 and C3 each have exactly one TWAI controller.

## Decision

- Write no custom CAN backend. The R48 code binds to an ESPHome `canbus` entity by `id:`, never to a platform. `on_frame` receive and `canbus.send` transmit are identical for `mcp2515` and `esp32_can` (B, TL;DR).
- The CAN frame format is 29-bit extended at 125 kbit/s on every backend (R, Physical layer).
- **Any build with more than one bus uses MCP2515**, on every target including S3. Native TWAI is a **1-rectifier profile**.
- The 4-bus and the S3-native-TWAI builds are two separate profiles, not one target that does both. SN65HVD230 can still be the transceiver in front of an MCP2515.
- Per-target bus ceilings: WROOM 4, S3 4 (MCP2515), C3 about 1–2 (not enough usable GPIO) (B, Portability).

## Rejected alternatives

- **A custom backend or a shared RX component.** The prior art's vendored `mcp2515` differs from the built-in one by 10 lines, all namespace style: a stale copy that rotted (#16). It buys nothing.
- **Native TWAI for 4 buses.** One controller per chip on every target.

## Consequences

- #3's phrase "needs no custom code" covers the CAN backend only. Domain logic does not live in YAML lambdas (ADR-0003).
- #3 proposed selecting the backend with a `can_backend` substitution and `packages/can-*.yaml`. #9 later said "one YAML, no packages until a second real board forces it". How the backend is chosen is open (spec Q-12).
- MCP2515 oscillator clock and a valid 125 kbit/s combination are config-time values, not compile-checked, and are not yet chosen (B, Open/parked).
