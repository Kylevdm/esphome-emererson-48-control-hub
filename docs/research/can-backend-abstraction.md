# CAN backend abstraction & multi-target portability

Resolves wayfinder ticket **#3** (research, AFK). Input to **#9** (pin plan / hardware profiles).
Sources: ESPHome `canbus` component docs (esphome.io/components/canbus.html, read 2026-07-14),
Espressif ESP-IDF TWAI reference (ESP32-S3 = 1 controller), R48 protocol ref `r48-can-protocol.md` (#2).

## TL;DR (the decision)

1. **ESPHome's `canbus` component already *is* the backend abstraction — use it directly, no custom code.**
   The on-bus R48 logic binds to a `canbus` entity by `id:`, not to a platform. Swapping MCP2515 ↔ native
   TWAI is a pure-YAML change (`platform:` + pin/spi keys); the `on_frame` lambdas and `canbus.send` calls
   are byte-for-byte identical.
2. **Native TWAI is 1 controller per chip on all three targets (WROOM / S3 / C3).** Therefore the
   **4-bus / 4-rectifier-per-ESP profile is MCP2515-only — on every target, including S3.** Native TWAI
   (S3 + SN65HVD230) is a **1-rectifier profile**, not a 4-bus path. This is the direct answer to #9's
   flagged "how does the S3/native-TWAI target reconcile with 4 buses?" → **it doesn't; it can't.**

## Why the abstraction needs no custom code

The `canbus` core schema is platform-pluggable. Both platforms extend the **same base schema**:

```yaml
canbus:
  - platform: mcp2515        # ...or esp32_can
    id: r48_bus_1            # ← the logic binds to THIS, not the platform
    can_id: 0x1fff
    use_extended_id: true    # R48 is 29-bit extended (ref #2)
    bit_rate: 125kbps        # R48 is 125 kbit/s (ref #2); default, supported on all platforms
    on_frame:
      - can_id: 0x0707F803
        can_id_mask: 0x1FFFFF00   # match the R48 telemetry ID family (FF wildcard nibbles)
        use_extended_id: true
        then:
          - lambda: |-           # identical regardless of platform
              // decode R48 telemetry frame x (std::vector<uint8_t>)
              ...
```

- **Sending:** `canbus.send` action with `canbus_id: r48_bus_1` (required when >1 bus). Templateable `data`.
- **Receiving:** `on_frame` triggers expose `x` (`std::vector<uint8_t>`), `can_id` (`uint32_t`),
  `remote_transmission_request`. `can_id_mask` lets us match the R48 broadcast/wildcard ID family in one rule.
- **Multiple buses:** native — "you can configure multiple buses." N `canbus` list entries, each its own `id`.

So the R48 protocol layer (setpoint encode, telemetry decode, the #6 clamp/reject fn, the #7 5-state relay
machine) is **platform-agnostic by construction** — it only ever names a `canbus_id`.

## Platform comparison

|                        | `mcp2515`                          | `esp32_can` (native TWAI)             |
|------------------------|------------------------------------|---------------------------------------|
| Medium                 | SPI (external controller chip)     | ESP32 on-chip TWAI peripheral         |
| Needs external transceiver | yes (e.g. SN65HVD230 / TJA1050) | yes (3.3 V or 5 V transceiver)        |
| Instances per ESP      | **many** — limited only by CS+INT GPIO | **1** per chip (all three targets)   |
| Config keys            | `spi_id`, `cs_pin`, `clock`, `mode` | `tx_pin`, `rx_pin`                   |
| 125 kbit/s             | ✅ (8/12/16/20 MHz osc, mind clock/bitrate combo) | ✅ (supported on every variant) |
| 29-bit extended ID     | ✅                                 | ✅                                     |
| Multi-bus (4 rectifiers) | ✅ 4× on shared SPI              | ❌ capped at 1                        |

`clock` × `bit_rate` combos on MCP2515 aren't all valid and **aren't** caught at compile time — flagged for
the config, not an abstraction problem.

## Backend selection mechanism (substitutions + packages)

No code; pure YAML packages, chosen by one substitution:

```yaml
# substitutions in the device yaml
substitutions:
  can_backend: mcp2515          # or: esp32_can
  ...
packages:
  r48-bus: !include {file: packages/can-${can_backend}.yaml}
  r48-protocol: !include packages/r48-protocol.yaml   # identical for both backends
```

- `packages/can-mcp2515.yaml` — defines one shared `spi:` block + one `canbus` (`mcp2515`) per configured
  rectifier (≤4), each `id: r48_bus_N`, its own `cs_pin` + `cs_pin`/INT. **Multi-bus profile.**
- `packages/can-esp32_can.yaml` — defines a single `canbus` (`esp32_can`) with `tx_pin`/`rx_pin`.
  **Single-rectifier profile.**
- `packages/r48-protocol.yaml` — the platform-agnostic layer: per-rectifier entities + `on_frame` decoders
  + `canbus.send` encoders, keyed on the `r48_bus_N` ids.

Backend swap = change one substitution + pick the matching can package. The protocol package is untouched.

## Portability constraints the pin plan (#9) must honor

**TWAI count is the hard constraint.** One native controller per chip → native backend = one bus, full stop.
- **4-bus build → MCP2515 on all targets.** The S3+SN65HVD230 target is therefore either (a) a single-bus
  device, or (b) a 4-bus device that *also* uses MCP2515 (SN65HVD230 as the transceiver in front of the
  MCP2515 is fine, but then TWAI isn't in the signal path at all). Recommendation: treat "S3 + native TWAI"
  and "4-bus MCP2515" as **two separate profiles**, not one target that does both.

**MCP2515 GPIO cost** (shared SPI): 3 SPI (SCK/MISO/MOSI) + 2 per controller (CS + INT) =
- 4 controllers → 3 + 8 = **11 GPIO** for CAN, + 4 relay + 1 LED = **16 GPIO** minimum.

**Per-chip usable-GPIO reality vs. the 16-GPIO CAN+relay+LED floor:**
- **ESP32-WROOM (NodeMCU-32S):** fits. ~25 usable GPIO; avoid strapping (0/2/12/15) + input-only (34–39,
  no pull-ups, output-forbidden) for outputs. Keep MCP2515 INT on input-capable pins.
- **ESP32-S3-WROOM:** fits comfortably. GPIO-matrix routing, more pins; strapping 0/3/45/46.
- **ESP32-C3:** **does NOT fit 4 buses.** ~22 GPIO total minus strapping (2/8/9) and boot/jtag pins leaves
  too few for 4×(CS+INT)+SPI+4 relays+LED. **C3 is realistically a 1–2 bus target**, not a 4-bus host.

**Consequence for #4's "≤4 rectifiers per ESP" ceiling:** the ceiling is a *max*; it is only reachable on
WROOM or S3. C3's effective ceiling is lower (≈1–2). This is a per-target constraint captured by #9's
profiles — it does **not** reopen #4, but #9 should state each target's bus ceiling explicitly.

**TWAI pin routing:** on S3/C3 (and original ESP32) TWAI TX/RX route through the GPIO matrix — almost any
GPIO, subject to the input-only rules. MCP2515 SPI likewise any GPIO.

## Bitrate / frame-format compatibility with R48 (sanity check vs #2)

R48 = 125 kbit/s, 29-bit extended (`use_extended_id: true`). Both platforms support `125KBPS` and extended
IDs. The `on_frame` `can_id_mask` matches the R48 telemetry/command ID families in one rule each. ✅ No
backend gap vs. the protocol.

## Open / parked

- Exact MCP2515 oscillator clock per profile (8/12/16/20 MHz) and its valid `bit_rate` combo — config-time,
  for #9, not blocking.
- Whether the MCP2515 `INT` pin is wired and used (interrupt-driven RX) vs. polled — perf/latency detail,
  parked for the protocol slice (#10).
