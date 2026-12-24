# R48 control hub: design spec

This is the buildable spec for the ESPHome hub described in [`CONTEXT.md`](../CONTEXT.md). It records decisions already made in the map (#1). It does not make new ones. Where the sources conflict or leave a gap, the item is listed in §13 "Open questions" and the text points to it as `Q-n`. Decisions with trade-offs are in [`adr/`](adr/).

The hub controls live 48 V DC rectifiers and a contactor on a battery. Do not guess a number in this document. If a value is not here and not marked as a decision, find its source or raise it.

## 0. How to read this spec

**Source tags.**

- `#N` is an issue in `Kylevdm/esphome-emererson-48-control-hub`. Where an issue was superseded, only its final position is used.
- `R` is [`research/r48-can-protocol.md`](research/r48-can-protocol.md).
- `B` is [`research/can-backend-abstraction.md`](research/can-backend-abstraction.md).
- `A` is [`research/r48-per-unit-addressing.md`](research/r48-per-unit-addressing.md).

**Precedence.** The sources that win are, in order:

- #16 over #3 for where the logic lives.
- #4 over #12 for topology.
- #15 over #7 for liveness.
- #7 over #6 for walk-in and restart-after-overvoltage.
- #9 over #3 for pins.
- #10 over #6 and #7 for the slice breakdown.

**Verification status.** Nothing in this project has been bench-verified in the repo's records except what an issue says explicitly. In the constants table (§11):

- **No (sources agree)**: every source agrees, no bench.
- **No (disputed)**: sources disagree.
- **No**: a single source, or a guess.
- **Decision**: a design value chosen in an issue. The bench may still tune it.

**Facts that must be labelled unverified wherever they appear:**

- Telemetry scaling divisors.
- Current scaling (`pct = A/62.5×121` and the telemetry current divisor).
- Failsafe (permanent) write behaviour.
- The alarm bits, apart from one third-party-captured bit.
- The addressing handshake.
- Command and response byte order.
- Walk-in and restart-after-overvoltage frame semantics.
- Whether the rectifier broadcasts path-B frames unprompted on this firmware.

## 1. Scope

See `CONTEXT.md` for the destination and the out-of-scope list. In one line: one rectifier per CAN bus, up to 4 per ESP, per-rectifier setpoints, telemetry, controls and a contactor interlock. Native API and MQTT both compiled in (#1, #4).

## 2. Architecture

### 2.1 Layers (#16, #3)

```
  Home Assistant / MQTT broker          api: + mqtt: (both compiled, §9)
              │
  ESPHome entities (sensor/number/switch/button/…)      defined once
              │
  components/r48 adapter (thin)         holds entity pointers, moves frames
              │ delegates every decision
  r48_logic.h/.cpp  (PURE)              clamp/reject · interlock · liveness · codec
              │
  ESPHome canbus (id: per bus)          mcp2515 | esp32_can
              │
  CAN transceiver → one rectifier
```

- Domain logic has no `esphome/` include. The adapter has no decisions (ADR-0003).
- The R48 code binds to a `canbus` by `id:`, never to a platform (ADR-0002).
- One `canbus` per rectifier. `bus: N` selects which. How a frame reaches the adapter is open (Q-12).

### 2.2 Repository layout (#16)

```
components/r48/
  __init__.py            config schema + codegen
  sensor.py number.py switch.py button.py
  r48_logic.h/.cpp       PURE: no esphome includes; free fns over plain structs
  r48_component.h/.cpp   thin adapter: esphome::Component → r48_logic
tests/
  test_r48_logic.cpp     g++ + assert; no framework, no hardware, no ESPHome
r48-hub.yaml             12-pin substitution header + rectifier blocks (#9)
secrets.example.yaml     committed template (#8)
```

### 2.3 Test harness and CI guard (#16)

```
g++ -std=gnu++20 -I components/r48 tests/test_r48_logic.cpp -o /tmp/t && /tmp/t
! grep -rq "esphome/" components/r48/r48_logic.h components/r48/r48_logic.cpp
```

Every slice's CI also runs `esphome compile` (#10). The first command compiles only the test file, so it needs adjusting if `r48_logic.cpp` is a separate unit (Q-21).

### 2.4 Domain-logic modules (#16, #6, #7, #15, #4)

| Module | Signature (shape, not final code) | Source |
|---|---|---|
| Clamp/reject | `(request, config_window, hard_ceiling) → applied \| rejected` | #6 |
| Interlock | `(state, inputs) → (state', actions)`, covering all 5 states | #7, #16 |
| Liveness | `(last_frame_age, thresholds) → ONLINE \| AC_ASSUMED_OFF \| OFFLINE` | #15 |
| Boot gate | `(restored_setpoint_or_voltage, gate) → restore \| hold` | #6 (Q-3) |
| Frame codec | CAN bytes ↔ physical units, including `pct = A/62.5×121` | #4, #16 |

## 3. Configuration schema

Two layers: a substitution header at the top of `r48-hub.yaml` (#9), and per-rectifier component blocks (#4, #16).

### 3.1 Substitution header: the pin contract (#9)

The deployer fills in all values. The repo invents no pin numbers for any target. See §10.

### 3.2 Per-rectifier block (#4, #6, #7, #15)

The exact YAML nesting is fixed in slice 0. The shape below is from #4's example, with the later knobs added. Keys marked † are named in the sources only as prose, so the key name is a placeholder (Q-18).

```yaml
rectifiers:             # 1..4 blocks; list-shaped from slice 0 (#10)
  - id: l1              # entity-ID prefix
    name: "Phase L1"
    bus: 0              # 0..3; selects the canbus / CS pin
    relay: ${relay0_pin}   # contactor output (#4 example showed a literal GPIO; see Q-10)
    # setpoint safety (#6)
    voltage_min: 48.0   # example values from #4, not defaults
    voltage_max: 54.0   # conflicts with connect_voltage 54.4 below; see Q-22
    current_max: 40.0
    current_cal: 1.0    # see Q-14: #4 says 1.0, #6 says 121/62.5
    ac_input_max:       # optional (#6); no hard ceiling exists (Q-9)
    boot_restore_gate:  # † ~54.4 V (#6)
    resend_interval:    # † ~15 s (#6)
    # interlock (#7)
    connect_voltage: 54.4
    auto_connect_on_boot: true
    battery_over_voltage: 57.0   # "~57 V" in #7; exact default open (§11)
    connect_timeout:    # † no default given (Q-5)
    disconnect_settle:  # † ~200 ms to 1 s (#7); no single default (Q-5)
    # liveness (#15)
    ac_off_after_s: 20
    reinit_after_s: 25
    boot_presence_timeout_s: 10   # "~10 s"
    poll_interval:      # off by default
    # telemetry calibration (#6): † names; defaults in §11
    # voltage_divisor, current_divisor
```

Constraints the component should validate at codegen (#6):

- The config window must lie inside the hard ceiling (58.4 V, 62.5 A).
- `bus` must be unique per rectifier.

Further cross-checks are suggested in Q-15.

### 3.3 Transport and secrets (#8)

`api:` and `mqtt:` blocks are both present. Credentials come from `secrets.yaml`: `api_encryption_key`, `mqtt_broker`, `mqtt_username`, `mqtt_password`, TLS flags if needed, wired via substitutions. `secrets.example.yaml` is committed. Real secrets are never committed.

## 4. Entities

Entities are defined once, transport-agnostic (#8). The ID prefix is the rectifier `id` (#4). Where #4 gives an ID, it is quoted. Others are unnamed in the sources (Q-18).

| Entity | Platform | Direction | Behaviour | Slice | Source |
|---|---|---|---|---|---|
| Voltage setpoint | number | write | V, through clamp/reject, then `0x21`. | 3 | #4, #6 |
| DC current-limit setpoint | number | write | Amps. Converted via `pct = A/62.5×121`, then `0x22`. Reject above `current_max` and above 62.5 A. | 3 | #4, #6 |
| AC input current-limit setpoint | number | write | Amps, `0x1A`, volatile only. | 3 | #4, #6 |
| Reject status | status entity and log | read | Surfaces every rejected write. | 3 | #6 |
| Voltage | sensor | read | V from telemetry. | 1 | #4 |
| Output current | sensor | read | A. | 1 | #4 |
| Output power | sensor | read | W, derived as V × I. Not a frame field. | 1 | #4, #10 |
| Temperature | sensor | read | °C. | 1 | #4 |
| `liveness_state` | enum | read | `ONLINE` / `AC_ASSUMED_OFF` / `OFFLINE`. | 2 | #15 |
| `can_comms_lost` | binary sensor | read | Derived: `liveness_state != ONLINE`. | 2 | #7, #15 |
| `rectifier_not_found` | condition | read | Raised after `boot_presence_timeout_s` if still `OFFLINE`. Entity type not stated. | 2 | #15 |
| `output` | switch | write | DC on/off, control bit 7. Its relation to the interlock is open (Q-7). | 4 | #4 |
| `ac_off` | switch | write | Control bit 2. | 4 | #4 |
| `fan_full` | switch | write | Control bit 4. | 4 | #4 |
| `identify` | button | write | Control bit 3 (flash LED). | 4 | #4 |
| Commit failsafe | button | write | The only writer of `0x24` / `0x19`. Reject check applies. | 5 | #6, #10 |
| Interlock request(s) and state | switch/sensor | write / read | Connect/disconnect request, 5-state output, re-arm. Entity names and types are unspecified. | 6, 7 | #7, #10 |
| Frame counter | diagnostic sensor | read | Proves bus → adapter → entity → API. | 0 | #10 |

Not implemented in v1 (parked until a capture, #14): online/fault/`status_raw` entities, the fault LED, AC-input read sensors (#4, #1).

Naming gaps: #4 shows `l1_voltage` as an example entity ID, but both the voltage setpoint and the voltage sensor would claim it (Q-18). #4 also listed a raw DC-isolation relay switch. #7 and #10 route the contactor through the interlock, so no raw relay switch is specified here (Q-7).

DC off → fan cool → AC off is a Home Assistant automation, not firmware. DC, AC and fan are independent controls (#4).

## 5. CAN protocol as used

All of this is from `R`. It is unverified on this project's hardware unless noted. Where sources disagree, the field is flagged and the disagreement is in Q-13.

### 5.1 Physical layer

125 kbit/s, 29-bit extended IDs, 120 Ω termination (R, Physical layer). `use_extended_id: true`. The MCP2515 oscillator clock and valid 125 kbit/s combination are not chosen (B, Open/parked).

### 5.2 Transmit frames

| Purpose | CAN ID | Payload | Notes |
|---|---|---|---|
| Setpoint write | `0x0607FF83` | `03 F0 00 <cmd> <4-byte float>` | Commands in the table below. Float byte order: little-endian per PurpleAlien, unverified (R, Endianness disagreement). |
| Control | `0x06080783` | `00 F0 <ctl> 80 00 00 00 00` | `ctl = (dcOff<<7) \| (fanFull<<4) \| (flashLed<<3) \| (acOff<<2) \| 1`. The byte carries all four flags, so every control frame must carry the current value of all of them. |
| Query (optional) | `0x06000783` | `01 F0 00 <pid> 00 00 00 00` | Used only for path A or if `poll_interval` is set. Reply float in bytes 4–7. |
| Sync/keepalive | `0x0707FF83`, `0x0717FF83` | not specified | anikrooz issues both at init. Whether the hub needs them is not decided (Q-2). |

Setpoint commands (all on `0x0607FF83`):

| Setpoint | Volatile | Permanent | Protocol range | Encoding |
|---|---|---|---|---|
| Output voltage | `0x21` | `0x24` | 41.0–58.5 V | float, volts |
| DC current limit | `0x22` | `0x19` | 10–121 % of rated; 5.5–62.5 A | float = pct/100. `pct = A/62.5×121`. |
| AC input current limit | `0x1A` | none | not stated | float, direct |
| Walk-in | `0x32` | none | n/a | `…00 <en> 00 00` + optional 4-byte float seconds |
| Restart after overvoltage | `0x39` | none | n/a | `…00 <state> 00 00` |

Volatile writes expire about 30 s unless re-sent. Re-send about every 15 s (R, #6). Permanent writes persist across power cycles and have an unknown flash-wear limit (R).

Do not use OE3KAR's setpoint IDs `0x108180FE` / `0x108040FE` or its "save" commands (`0x02`/`0x05`/`0x06`/`0xFF`). They failed or are guesses. The IDs are Huawei R4875G1 address space (R, OE3KAR addendum; A §3).

The float setpoint path on `0x0607FF83` is the one to build, but `R` still lists it to reconcile on hardware: whether the true setpoint is this float or an integer ×1024 on another ID is unresolved there. Slice 3's bench must confirm that a write changes the output voltage.

### 5.3 Receive frames

| Frame | CAN ID | Notes |
|---|---|---|
| Path B broadcast status | `0x0707F803` | Integer-packed. Layout below. Whether this firmware emits it unprompted is unverified (R, Open items 4). |
| Path A query reply | `0x060F8003` / `0x060F8007` | Float in bytes 4–7. pids: `0x01` Vout V, `0x02` Iout A, `0x03` current limit (×100 for %), `0x04` temperature °C, `0x05` input V AC. |
| Extended pids | `0x17`–`0x22` | Parked. Unverified pids and scaling. Not implemented. |

Path B byte layout on `0x0707F803` (OE3KAR capture, third-party, unverified here):

| Byte | Meaning |
|---|---|
| 0 | Message type: `0x01` status, `0x02` beacon, `0x03` extended, `0x04` alarm, `0x11` operational (under load), `0x12` broadcast/keepalive (about every 3 s). |
| 1–2 | Voltage = `(B1<<8 \| B2) / 1024`. |
| 3 | Status/warning flags. Bit 4 (`0x10`) = undervoltage/overload protection, seen once in a capture. The other bits are unknown. |
| 4–5 | Constant `0x19DC`, meaning unresolved. |
| 6–7 | Current. `mA ≈ value / 4` (OE3KAR) versus `value × 2` mA (anikrooz). Disputed. |

The voltage divisor was `/1022` in anikrooz and `/1024` in OE3KAR's clean captures (`0xC000`→48.0 V, `0xA800`→42.0 V, `0xE800`→58.0 V), which the protocol doc resolves to `/1024` (R, addendum). Both divisors are YAML-exposed (#6). Whether the hub uses path A, path B, or both is open (Q-13).

### 5.4 Address field (reference only)

The 29-bit ID decodes as `PROTNO(9) | PTP(1) | DSTADDR(8) | SRCADDR(8) | CNT/RES(3)` (A §1). Every known ID decodes consistently (rechecked). The hub does not use addressing. It is listed so a future capture (#14) can be read against it. The decode is from one forum source and is unverified.

## 6. Setpoint safety (ADR-0004, #6)

### 6.1 Limits

| Setpoint | Protocol range | Config clamp | Hard ceiling (code, immovable) | Live write | Permanent write |
|---|---|---|---|---|---|
| Voltage | 41.0–58.5 V | `voltage_min` / `voltage_max` | **58.4 V** | `0x21` | `0x24`, only on commit |
| DC current limit | 5.5–62.5 A | `current_max` | **62.5 A** | `0x22` | `0x19`, only on commit |
| AC input current limit | direct float | `ac_input_max` (optional) | none | `0x1A` | none |

The effective limit per write is the intersection of the config window and the hard ceiling. The window must lie inside the ceiling.

### 6.2 Rules

1. **Reject, never clamp.** A request outside the window: leave the setpoint unchanged, write nothing to the rectifier, surface the rejection (log and status entity). Applies to the live path and the commit path.
2. **Normal operation is volatile only.** Re-send about every 15 s. Zero flash wear.
3. **Commit failsafe** is the only permanent write. It writes the current setpoint to `0x24` / `0x19`, after the same reject check. The failsafe should be conservative (the #6 example is about 54 V), not the ceiling.
4. **Reversion is the failsafe.** On comms or ESP loss the rectifier reverts to its stored permanent values. The hub provides nothing at runtime for this.
5. **Boot restore.** The hub stores the last live setpoint in its own flash. After boot or reconnect, restore it by a volatile write only if the voltage is below the boot gate (about 54.4 V). At or above the gate, write nothing and wait for a human. The meaning of "voltage" here, and the scope of "reconnect", are in Q-3.
6. **Dangerous combination:** overvoltage into the battery. `voltage_max` is the guard and is set at commissioning to the battery's safe ceiling. The 58.4 V ceiling is defence in depth against a bad YAML value.
7. **Transport-agnostic.** Every write from either transport passes through this logic (ADR-0008).

### 6.3 Test ladder (#6, demoted by #10)

1. Pure clamp/reject function over in/out-of-window cases.
2. Volatile write plus re-send timer.
3. Failsafe commit, itself checked.
4. Boot-restore gate decision table.
5. Rejection surfacing.

Slice 3 covers the first two and the entity. Slice 5 covers items 3 and 4.

## 7. Liveness (ADR-0006, #15)

- **Signal:** age of the last received frame. Passive. No poll by default. Optional `poll_interval`, off.
- **States** (default thresholds, YAML):

| State | Condition | Meaning |
|---|---|---|
| `ONLINE` | last frame not older than `ac_off_after_s` (20 s) | rectifier talking |
| `AC_ASSUMED_OFF` | stale for more than `ac_off_after_s` (20 s) | normal state. The trigger for the Home Assistant Zigbee power-cycle automation. |
| `OFFLINE` | stale for more than `reinit_after_s` (25 s) | triggers bus re-init |

- `can_comms_lost` = `liveness_state != ONLINE`. Derived. The interlock reads it and has no second detector.
- **Boot:** starts `OFFLINE`. `CONNECTING` is gated on `ONLINE`. If still `OFFLINE` after `boot_presence_timeout_s` (about 10 s), raise `rectifier_not_found` and keep the interlock `ISOLATED`.
- **No persistence.**
- **Unresolved:** the 5 s width of `AC_ASSUMED_OFF` (Q-1), which frames count, and what re-init does (Q-2).

Test ladder: a decision table from timestamps to state (slice 2).

## 8. Interlock state machine (ADR-0005, ADR-0007, #7, #15)

The interlock is a pure function over plain structs. All five states ship in slice 6. Slice 7 adds protection and autonomy but no new states (#10).

States:

- `ISOLATED`: contactor open, the fail-safe rest state.
- `CONNECTING`
- `CONNECTED`
- `DISCONNECTING`
- `FAULT_LATCHED`

The contactor is normally open and energize-to-close, so "open" means the relay pin is low.

### 8.1 Transitions (each is stated in #7 or #15)

| # | From | Event / guard | To | Actions | Source |
|---|---|---|---|---|---|
| T0 | power-up | any reset | `ISOLATED` | relay pin low. The contactor is open on any reset. | #7, #9 |
| T1 | `ISOLATED` | connect request **and** `liveness_state == ONLINE` | `CONNECTING` | CAN on (`dcOff=0`) with walk-in enabled (`0x32`); set voltage to `connect_voltage` (through clamp/reject, by §6.2 rule 7; a rejection here is unspecified, Q-22); start the connect timer. The contactor stays open. | #7, #15; "first ONLINE" vs "currently ONLINE": Q-8 |
| T1b | `ISOLATED` | boot **and** `auto_connect_on_boot` **and** boot gate passes **and** `ONLINE` before `boot_presence_timeout_s` | `CONNECTING` | as T1 | #7, #15, #6; Q-3 |
| T1c | `ISOLATED` | boot and `OFFLINE` after `boot_presence_timeout_s` | `ISOLATED` | raise `rectifier_not_found` | #15 |
| T2 | `CONNECTING` | telemetry output V reaches `connect_voltage` | `CONNECTED` | close the contactor (relay pin high). Then confirm the effect by telemetry within a timeout. | #7; "reaches" has no tolerance (Q-5) |
| T3 | `CONNECTING` | connect timeout and V never appeared | interlock fault | no contactor closure on this reading. Target state unspecified. | #7 "If V never appears → interlock-fault"; Q-5, Q-6 |
| T4 | `CONNECTED` | disconnect request | `DISCONNECTING` | CAN off (`dcOff=1`); start the settle timer | #7 |
| T5 | `DISCONNECTING` | settle elapsed | `ISOLATED` | open the contactor. The settle is telemetry-independent. Then confirm the effect by telemetry (current → 0). | #7; settle default: Q-5 |
| T6 | `CONNECTED` | telemetry V > `battery_over_voltage` | `FAULT_LATCHED` | **emergency open**: open the contactor at once, skip the settle. Latch. | #7 |
| T7 | `FAULT_LATCHED` | explicit re-arm by human / HA | not stated | never an automatic reconnect. Target state is not stated (Q-4). | #7 |
| H1 | `CONNECTED` | `liveness_state != ONLINE` | `CONNECTED` | **hold**: keep the contactor closed; raise `can_comms_lost`. | #7, #15 |
| F1 | any state | command ≠ effect (welded-closed or failed-to-close) | interlock fault | target state and action unspecified | #7; Q-6 |

"Interlock fault" appears in #7 but is not mapped to a state. Q-6 gives both readings.

### 8.2 Guards that apply everywhere

- The overvoltage threshold `battery_over_voltage` is below the 58.4 V hard ceiling (#7).
- Actuation is open-loop. State is inferred from telemetry (#7).
- While telemetry is dark, the hub cannot see overvoltage. The rectifier's own failsafe is the backstop (#7, accepted).
- Normal disconnect uses the settle. Emergency open skips it (#7).
- The interlock never decides from a transport. A request from either transport is just a request (ADR-0008).

### 8.3 (State, event) pairs the sources do not specify

Each needs an owner ruling before slice 6 ships, because the table above is incomplete without them. Suggestions are marked and are not decisions.

| State | Event | Gap | Suggestion |
|---|---|---|---|
| `CONNECTING` | disconnect request | Cancel? Not stated. | Cancel to `ISOLATED` and send CAN off. |
| `CONNECTING` | `liveness_state != ONLINE` | Not stated. Only the `CONNECTED` hold is specified. | Let the connect timeout end it as T3. |
| `CONNECTING` | V > `battery_over_voltage` | Not stated. The contactor is open. | Abort, do not close. |
| `DISCONNECTING` | V > `battery_over_voltage` | Not stated. The contactor is still closed. | Emergency-open and latch as T6. |
| `DISCONNECTING` | connect request | Not stated. | Ignore until `ISOLATED`. |
| `CONNECTED` | connect request | Not stated. | No-op. |
| `FAULT_LATCHED` | connect request | Not stated. | Ignore. |
| any but `FAULT_LATCHED` | re-arm | Not stated. | Ignore. |
| `FAULT_LATCHED` | re-arm | Target not stated, and whether V must be below the threshold is not stated. | To `ISOLATED`. Require V ≤ threshold. |
| any | V > `battery_over_voltage` in `ISOLATED` | Contactor already open. | No action. |

### 8.4 Test ladder (#7, demoted by #10)

1. Pure transition table (slice 6: all five states exist).
2. Connect orchestration.
3. Disconnect orchestration.
4. Overvoltage trip, latch and re-arm (slice 7).
5. Boot auto-connect and the comms-loss hold (slice 7).

## 9. Transports (ADR-0008)

- `api:` and `mqtt:` both compiled. Entities are defined once.
- Both control surfaces can write the same entity. Last write wins. No priority.
- The domain logic is the only guard. No transport-specific safety code.
- Every slice builds and tests with either transport or both. Slice 9 adds the MQTT block and verifies discovery, LWT/availability and last-write-wins. It needs a broker only.

## 10. Pin contract (ADR-0009, #9)

Twelve substitution variables. The deployer fills in values.

| Group | Variables | Count |
|---|---|---|
| Shared SPI | `spi_sck_pin`, `spi_miso_pin`, `spi_mosi_pin` | 3 |
| MCP2515 chip-selects | `can0_cs_pin` … `can3_cs_pin` | 4 |
| Contactor outputs | `relay0_pin` … `relay3_pin` | 4 |
| Status LED | `status_led_pin` | 1 |

- **MCP2515 INT is unwired.** ESPHome `mcp2515` has only `cs_pin` and polls over SPI (#9).
- Relay pins are fail-open: GPIO low or an ESP that is off means contactors open, through a MOSFET stage outside the ESP (#9). No expander.
- A deployer with fewer rectifiers instantiates fewer blocks and leaves the other variables unreferenced.
- **Per-target ceilings** (#3, #9): WROOM 4; S3 4 with MCP2515; C3 about 1–2; native TWAI (any chip) 1.
- WROOM reference example from #9, non-normative: VSPI on GPIO 18/19/23, CS on 5/17/16/4, relays on 25/26/27/14, LED on 2. Strapping pins to avoid: 0/2/12/15; GPIO 6–11 are flash; 34–39 are input-only (#3, #9). #9's own example puts the LED on GPIO 2, which is on that list (Q-10).
- Strapping pins on the other targets (#3): S3 0/3/45/46; C3 2/8/9.
- The status LED pin is reserved. LED behaviour is parked (#14).
- The native-TWAI profile's TX/RX pins are not in the contract (Q-11).

## 11. Constants and thresholds

Fixed = compiled into code. YAML = a knob. "Verified" is "No" unless stated. Values with "~" in the source are approximate there; exact defaults are noted where the source gives none.

### 11.1 Protocol

| Constant | Value | Unit | Fixed / YAML | Verified | Source |
|---|---|---|---|---|---|
| Bit rate | 125 | kbit/s | fixed | No (sources agree) | R Physical layer; B |
| ID format | 29-bit extended | n/a | fixed | No (sources agree) | R |
| SET ID | `0x0607FF83` | n/a | fixed | No (sources agree) | R CAN identifiers |
| CTL ID | `0x06080783` | n/a | fixed | No (sources agree; separate from SET) | R |
| REQUEST ID | `0x06000783` | n/a | fixed | No | R |
| SYNC IDs | `0x0707FF83`, `0x0717FF83` | n/a | fixed (use undecided) | No | R |
| Path B telemetry ID | `0x0707F803` | n/a | fixed | No (third-party capture) | R addendum |
| Path A reply IDs | `0x060F8003`, `0x060F8007` | n/a | fixed | No | R |
| Set frame prefix | `03 F0 00 <cmd>` | n/a | fixed | No | R Writable commands |
| Control frame | `00 F0 <ctl> 80 00 00 00 00` | n/a | fixed | No | R Control byte |
| Query frame | `01 F0 00 <pid> 00 00 00 00` | n/a | fixed | No | R Telemetry |
| ctl bits | dcOff 7, fanFull 4, flashLed 3, acOff 2, enable 0 (always 1) | n/a | fixed | No | R |
| Voltage cmd, volatile / permanent | `0x21` / `0x24` | n/a | fixed | No | R |
| Current cmd, volatile / permanent | `0x22` / `0x19` | n/a | fixed | No | R |
| AC input limit cmd | `0x1A` | n/a | fixed | No | R |
| Walk-in cmd | `0x32` | n/a | fixed | No (semantics unverified) | R |
| Restart-after-OV cmd | `0x39` | n/a | fixed | No (semantics unverified) | R |
| Query pids | `0x01` V, `0x02` I, `0x03` limit %, `0x04` temp, `0x05` Vin | n/a | fixed | No | R |
| Voltage protocol range | 41.0–58.5 | V | fixed | No | R, #6 |
| Current protocol range | 5.5–62.5 A; 10–121 % | A, % | fixed | No (the two ends do not match exactly; Q-14) | R |
| Rated current / pct at rated | 62.5 / 121 | A / % | YAML (`current_cal`, "bench-trimmable") | No | #4, #6 |
| Volatile expiry | ~30 | s | fixed | No | R, #6 |
| Re-send interval | ~15 | s | YAML | No | R, #6 |
| Telemetry voltage divisor | 1024 (1022 disputed) | counts per V | YAML | No (disputed) | R addendum, #6 |
| Telemetry current divisor | `/4` mA (OE3KAR) vs `×2` mA (anikrooz) | mA | YAML | No (disputed) | R addendum, #6 |
| Broadcast cadence (type `0x12`) | ~3 | s | fixed (observation only) | No | R addendum |
| Known alarm bit | byte 3 bit 4 (`0x10`) = undervoltage/overload | n/a | fixed, **not a trip** | No (one third-party capture) | R addendum, #7 |
| Extended pids | `0x17`–`0x22` | n/a | not implemented | No | R, #4 |

### 11.2 Safety and setpoints

| Constant | Value | Unit | Fixed / YAML | Verified | Source |
|---|---|---|---|---|---|
| Hard ceiling, voltage | 58.4 | V | fixed | Decision | #6 |
| Hard ceiling, current | 62.5 | A | fixed | Decision | #6 |
| `voltage_min`, `voltage_max`, `current_max` | per rectifier; inside the ceiling | V, A | YAML | Decision (#4 example 48.0 / 54.0 / 40.0, not defaults) | #4, #6 |
| `ac_input_max` | optional | A | YAML | Decision | #6 |
| Boot gate | ~54.4 | V | YAML | Decision | #6 |
| Failsafe value (example) | ~54 | V | operator-chosen at commit | Decision | #6 |
| `connect_voltage` | 54.4 | V | YAML | Decision | #7 |
| `battery_over_voltage` | ~57 (default; exact open) | V | YAML | Decision | #7 |
| `auto_connect_on_boot` | true | bool | YAML | Decision | #7 |
| Connect timeout | no value given | s | YAML | open | #7 (Q-5) |
| Disconnect settle | ~200 ms to 1 s, "short fixed" | ms | YAML | Decision (no single default; Q-5) | #7 |
| Walk-in duration | optional 4-byte float seconds; not set by any decision | s | unspecified | No | R |

### 11.3 Liveness

| Constant | Value | Unit | Fixed / YAML | Verified | Source |
|---|---|---|---|---|---|
| `ac_off_after_s` | 20 | s | YAML | No (anikrooz heuristic) | #15, R |
| `reinit_after_s` | 25 | s | YAML | No (anikrooz heuristic) | #15, R |
| `boot_presence_timeout_s` | ~10 | s | YAML | Decision | #15 |
| `poll_interval` | off | n/a | YAML | Decision (need deferred to #14) | #15 |

### 11.4 Structure

| Constant | Value | Unit | Fixed / YAML | Verified | Source |
|---|---|---|---|---|---|
| Rectifiers per bus | 1 | count | fixed | Decision | #4 |
| Rectifiers per ESP | ≤ 4 | count | fixed (profile-limited) | Decision | #4, B |
| Pin contract | 12 | GPIO | substitutions | Decision | #9 |
| TWAI controllers per chip (ESP32, S3, C3) | 1 | count | hardware | No (Espressif reference, per B) | B |

## 12. Build order: vertical slices (ADR-0010, #10)

All slices follow TDD: a red `g++` + `assert` test, a green pure function, then the adapter. Every slice's definition of done includes host tests green, `esphome compile`, flash, and entities visible. "Compile/flash everywhere" is not enumerated in #10 (Q-19). **Bench** marks where the slice needs real hardware. **Model** is the routing from #10.

| # | Slice | Delivers | Red/green core | Bench | Model |
|---|---|---|---|---|---|
| 0 | Walking skeleton | `components/r48/`, list-shaped config (1 block live), 12-pin header, `secrets.example.yaml`, harness and CI (g++ asserts, `esphome compile`, the purity guard), frame-counter sensor | trivial assert seeds the harness; counter increments end-to-end | none | sonnet |
| 1 | Telemetry | V, A, °C sensors from telemetry frames; W derived; calibratable divisors | codec: bytes → struct, golden vectors | **required** (divisors unverified) | sonnet |
| 2 | Liveness | `liveness_state`, YAML thresholds, OFFLINE → bus re-init, `boot_presence_timeout` → `rectifier_not_found`, derived `can_comms_lost` | timestamps → state decision table | none | sonnet |
| 3 | Live setpoints | voltage, DC-current (A) and AC-limit numbers → clamp/reject → `0x21`/`0x22`, re-send, reject entity | in/out-of-window cases; `pct = A/62.5×121` codec | **required** (current scaling unverified) | sonnet |
| 4 | Controls | DC-off, AC-off, fan-full, identify → control frames | control-frame codec | light (frames obeyed) | haiku |
| 5 | Failsafe tier | commit-failsafe button → `0x24`/`0x19`; last-live flash persist; gated boot-restore | gate decision table | **required** (permanent-write behaviour) | sonnet |
| 6 | Interlock 7a | connect/disconnect switch → full 5-state interlock (happy paths), CAN leads / contactor follows, connect timeout, mismatch → interlock fault | transition table (all 5 states) | **required** (contactor and walk-in) | **opus** |
| 7 | Interlock 7b | overvoltage → `FAULT_LATCHED` plus manual re-arm; boot auto-connect gated on first `ONLINE`; comms-loss hold | trip and edge transitions on synthetic telemetry | light | sonnet |
| 8 | Scale-out ×4 | 2nd to 4th rectifier blocks; cross-instance isolation verified | per-instance struct isolation asserts | required (needs a 2nd unit) | haiku |
| 9 | Dual transport | `mqtt:` block, secrets, MQTT discovery/LWT and last-write-wins verified | none new (verification slice) | none (broker only) | haiku |

Dependencies (#10):

- Slice 2 needs 0's frame age.
- Slice 3 needs 1 to observe.
- Slice 6 needs 2, 3 and 4.
- Slice 7 needs 6. It also uses slice 5's boot gate, which #10 does not list (Q-17).
- Slice 8 is placed after 4 but needs a second physical rectifier.
- Slice 9 can run any time after 0.

Definition of done per slice, derived from #10 (the red/green core above is the unit-test criterion):

- 0: harness runs in CI. The counter rises with frames on the bus.
- 1: golden-vector tests pass. A bench confirms or corrects the divisors (they stay YAML).
- 2: the decision table passes. Silencing the bus walks `ONLINE` → `AC_ASSUMED_OFF` → `OFFLINE` and triggers re-init.
- 3: window tests pass. A bench confirms the current scaling.
- 4: the codec passes. The rectifier obeys the frames.
- 5: the gate table passes. A bench confirms permanent-write behaviour.
- 6: the transition table passes. A bench confirms the connect and disconnect sequences and walk-in.
- 7: the trip, latch and boot transitions pass on synthetic telemetry.
- 8: the isolation asserts pass. Four blocks run with no shared state.
- 9: discovery, LWT and last-write-wins verified against a broker.

Stays parked (#14): fault LED, alarm/fault entities, Zigbee power-cycle automation (its trigger ships in slice 2). #5 is a revisit trigger, not a slice.

## 13. Open questions

Sources are named for each item. "Suggestion" is not a decision. Items marked **blocks slice N** need an owner ruling or a bench before that slice.

**Q-1. The `AC_ASSUMED_OFF` window (#15).**
- Reading A, as written: `AC_ASSUMED_OFF` after 20 s stale, `OFFLINE` after 25 s stale. A rectifier with AC removed for minutes is `OFFLINE`, and `AC_ASSUMED_OFF` lasts 5 s. The Zigbee trigger would be a 5 s pulse.
- Reading B, implied by calling `AC_ASSUMED_OFF` a "normal operating state": it persists while AC is off, and `OFFLINE` means something else (for example, the bus has no frames and re-init failed).
- Suggestion: A is what the source says. Confirm whether the Zigbee trigger should be level or edge. **Blocks slice 2.**

**Q-2. Which frames count as alive, and what "re-init" does (#15, R).** Not defined. The anikrooz heuristic says "re-init" at 25 s. Whether SYNC frames (`0x0707FF83`, `0x0717FF83`) are sent at init or on re-init is not stated. Whether the hub's own transmitted frames could count is not stated. Suggestion: only frames matching the R48 receive IDs count; re-init resets the canbus driver and re-sends SYNC. **Blocks slice 2.**

**Q-3. Boot gate (#6 vs #7).**
- #6: restore the last live setpoint only if "its voltage" is below about 54.4 V.
- #7: auto-connect only if the "#6 boot gate passes (output V < 54.4 V)", which reads as the telemetry voltage.
- `connect_voltage` is 54.4 V, equal to the gate and not below it. The scope of "reconnect" in #6 ("boot/reconnect") is also unclear: is it OFFLINE → ONLINE?
- Suggestion: gate on the restored setpoint for restore, and on telemetry for auto-connect. Connect sets `connect_voltage` through clamp/reject, independent of the restore gate. Treat reconnect as `OFFLINE → ONLINE`. **Blocks slices 5 and 7.**

**Q-4. Unspecified interlock pairs (#7).** §8.3 lists them, with suggestions. They include the re-arm target state. **Blocks slice 6.**

**Q-5. Connect-sequence timing (#7).**
- #7 says "wait until telemetry output V reaches it (or connect-timeout) → close contactor", and also "If V never appears → interlock-fault".
- Reading A: timeout leads to a fault and no closure. Reading B: timeout leads to closure anyway.
- No tolerance for "reaches". No default for the connect timeout. The settle is a range, "about 200 ms–1 s".
- Suggestion: A, because B closes a contactor onto a mismatched source, the failure the sequence exists to avoid. The owner picks the defaults. **Blocks slice 6.**

**Q-6. Interlock fault and closure confirmation (#7).**
- "Interlock-fault" is not mapped to a state.
- Contactor closure must be confirmed by telemetry ("V/I appear on close"). At matched voltage and near-zero current, the rectifier-side telemetry may not change when the contactor closes, and the contactor has no auxiliary contact.
- The actions for a welded-closed contactor (open command, current still flowing) are not stated.
- Suggestion: map an interlock fault to `FAULT_LATCHED` with a distinct reason. Define the confirmation criterion at the slice-6 bench. **Blocks slice 6.**

**Q-7. `output` entity versus the interlock (#4 vs #7, #10).**
- #4 defines `output` as DC on/off (bit 7) "relay interlock → #7" and a separate raw relay switch.
- #7 and #10 have a connect/disconnect request driving the interlock.
- If `output` turns DC off while `CONNECTED`, the contactor stays closed with DC off, bypassing "CAN off, then open".
- Reading A: `output` is the interlock request (on = connect, off = disconnect), and no raw relay switch exists. Reading B: `output` is raw, with a separate interlock request.
- Suggestion: A, rewired in slice 6. Before slice 6, slice 4's `output` writes bit 7 directly with no contactor in the loop, so it is only safe on a bench. **Blocks slice 6.**

**Q-8. Late-appearing rectifier and "first ONLINE" (#15, #7).** If `ONLINE` occurs after `boot_presence_timeout_s`, does boot auto-connect still fire? And do later connects need "first" `ONLINE` or current `ONLINE`? Suggestion: boot auto-connect is one-shot at boot, and connects need current `ONLINE`.

**Q-9. AC input current limit (#6).** It has no hard ceiling and `ac_input_max` is optional. Whether `0x1A` expires like the other volatile writes is not stated. Suggestion: require `ac_input_max` or refuse to write the AC limit.

**Q-10. Pin examples conflict with the strapping warning (#4, #9, #3).** The #9 WROOM example puts the LED on GPIO 2, and #4's example uses `relay: GPIO12`. Both are on the list (0/2/12/15) that #3 and #9 say to avoid. The #9 example also puts a chip-select on GPIO 5, which Espressif's ESP32 documentation lists as a fifth strapping pin and #3 and #9 omit (added in review). The examples are non-normative here. Suggestion: change them before they ship in the template.

**Q-11. Native-TWAI pin contract (#9, #3).** `esp32_can` needs `tx_pin` and `rx_pin`. The 12-pin contract is MCP2515-only, and the 1-rectifier native profile has no defined variables. Suggestion: add `can_tx_pin` and `can_rx_pin` when that profile is built. Not needed for slices 0–9 on WROOM.

**Q-12. Backend selection and frame plumbing (#3 vs #9 vs #16).**
- #3: a `can_backend` substitution selects `packages/can-*.yaml`.
- #9: "one YAML, no packages until a second real board forces it".
- #16: the per-rectifier block moves into component config.
- How `bus: N` maps to a `canbus` id, and how frames reach the adapter, is not stated.
- Suggestion: an ESPHome `canbus` entry per bus in the YAML, with `on_frame` delegating to the component. Settle in slice 0.

**Q-13. Telemetry path and divisors (#2, #4, #6, #10).**
- Which path the hub reads is not decided (R: "Decide which the ESP relies on"). #6 and #10 describe path B (divisors).
- #4 says voltage and current are "bench-confirmed accurate", while #6 and #10 say the divisors are unverified and need a bench.
- Voltage divisor 1024 vs 1022. Current `/4` vs `×2` mA.
- Float and command byte order is unverified (R).
- Suggestion: slice 1 reads path B, and the bench settles the divisors. **Blocks slice 1's bench.**

**Q-14. Current scaling (#4 vs #6; R).** #4's block shows `current_cal: 1.0` as a multiplier. #6 says `current_cal` defaults to `121/62.5`. The doc's range, 5.5 A to 62.5 A, does not match the percentage range exactly (a 10 % limit is about 5.2 A). Suggestion: `current_cal` is a multiplier with default 1.0 on the `121/62.5` ratio. The bench settles the rest. **Blocks slice 3's bench.**

**Q-15. Validation and floors (#6, #7).** Not stated: whether there is a hard floor (the protocol floor is 41.0 V), and whether `voltage_max` must not exceed `battery_over_voltage` or `connect_voltage` must lie inside the window. Suggestion: validate all three at codegen.

**Q-16. Rectifier-side flags (#6, #7, R).**
- Whether the hub writes `0x39` for "restart-after-OV latch", and with which state byte, is not stated.
- Whether walk-in is disabled again after connect, and its duration, are not stated.
- The initial control byte at boot, and whether control state must be re-sent, are not stated.
- All semantics are unverified. **Bench in slice 6.**

**Q-17. Slice 7 dependencies (#10).** Slice 7 lists only slice 6. Boot auto-connect uses slice 5's gate. Suggestion: add 5 as a dependency of 7.

**Q-18. Entity names (#4).** `l1_voltage` serves both the setpoint and the sensor. Names for the interlock request, interlock state, reject status and knobs † are not given.

**Q-19. "Compile/flash everywhere" (#10).** Targets are not enumerated. Suggestion: WROOM first, S3 and C3 as compile checks.

**Q-20. Contactor pin state during ESP boot (#9).** Fail-open rests on GPIO low or ESP off. The sources do not say what the pin does between reset and ESPHome initialising it. Suggestion: a gate pull-down in the out-of-ESP stage, and `restore_mode` off for any pin switch. Before choosing contactor pins, measure each one through a reset, including GPIO 14 from #9's example: a pin that pulses high could close a contactor (added in review).

**Q-21. Test command (#16).** The command compiles only the test file. If `r48_logic.cpp` is separate, add it to the command or keep the logic header-only.

**Q-22. `connect_voltage` against the config window and the live setpoint (#4, #6, #7).** Added in review.
- #4's example has `voltage_max: 54.0`, and #7's `connect_voltage` defaults to 54.4 V. With both, clamp/reject refuses the connect voltage, so the hub can never connect. What a rejected connect voltage does to the interlock is not stated.
- No source says which voltage applies once `CONNECTED`: whether `connect_voltage` stays in force or the operator's live setpoint is sent, or whether the connect write overwrites the stored live setpoint that boot restore reads.
- Suggestion: fail codegen when `connect_voltage` is outside the window. Treat the connect write as internal, never stored as the live setpoint, and send the live setpoint after `CONNECTED`. **Blocks slices 3 (example config) and 6.**

**Q-23. The comms-loss hold assumes a committed failsafe (#6, #7).** Added in review.
- Holding `CONNECTED` on comms loss is safe only if the rectifier's permanent voltage is a safe value. #7 assumes about 54 V. That value exists only after someone commits it, and no source says what a rectifier holds before that.
- The hub has no way in the sources to read the permanent value back.
- Suggestion: make committing and bench-checking the failsafe a commissioning step before the contactor is first wired, and have the hub remember that a commit was made and refuse to connect until then. **Blocks slice 6.**

**Blocked and undecided, with no ruling needed now:**

- **#5 (addressing, discovery).** Blocked on #14. If #14 shows per-unit addressing works, multi-unit-per-bus and ADR-0001 reopen. If not, #5 closes as "no addressing subsystem".
- **#14 (hardware capture).** Human task. It also decides whether a probe is needed beyond passive liveness (#15) and whether the broadcast frame is unprompted. The capture checklist is `A` §6.
- **Alarm bitmap, fault entities, fault LED, Zigbee automation.** Parked on #14.
