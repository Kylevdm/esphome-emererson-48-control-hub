# CONTEXT

Domain language for the R48 control hub. The buildable detail is in [`docs/spec.md`](docs/spec.md). Decisions that are hard to reverse are in [`docs/adr/`](docs/adr/). This file defines words and scope. Source tags like `#6` are issues in `Kylevdm/esphome-emererson-48-control-hub`. `R`, `B` and `A` are the three research docs, named in the spec.

## Destination

An ESPHome device (the **hub**) that controls Emerson/Vertiv **R48-3000e3** rectifiers over CAN. There is **one rectifier per CAN bus** and **up to 4 per ESP**. To control more rectifiers, add another ESP. Two or more rectifiers never share a bus (#1, #4, ADR-0001).

For each rectifier the hub provides:

- Writable setpoints: output voltage (V), DC output current limit (A), AC input current limit (A).
- Telemetry: output voltage, output current, derived output power, temperature.
- Controls: DC off, AC off, fan full, identify.
- One **contactor** that isolates the rectifier's DC output from the battery. An **interlock** state machine sequences the contactor with CAN on/off.

The hub also provides:

- Both the native ESPHome API and MQTT, compiled together (ADR-0008).
- Per-rectifier **liveness** (ADR-0006).
- Portability across ESP32 (WROOM), ESP32-S3 and ESP32-C3, and across MCP2515 and native-TWAI CAN backends, within the limits in ADR-0002.

The hub controls live 48 V DC rectifiers and a contactor on a battery. A wrong number or a dropped safety condition is a physical hazard. Where the sources do not settle a safety question, the spec lists it as open and does not guess.

The map in #1 produced decisions and documents only. The implementation is built later, test-first, from these documents, in the slices in `docs/spec.md` §12.

## Glossary

Each term has one meaning. "Avoid" lists words that used to mean something else in the issues or in prior art.

| Term | Meaning | Avoid |
|---|---|---|
| **Hub** | The ESPHome device built from this repo: one ESP plus up to 4 CAN controllers, contactor outputs and one status LED. | controller (the Vertiv *controller* is a different device), node |
| **Rectifier** | One R48-3000e3 module. The domain primitive. It owns one **bus**, one **contactor** and one set of entities. | unit, module, PSU, string, gang, slot, member |
| **Bus** | One CAN bus: one CAN controller with exactly one rectifier on it. Configured as `bus: N` (0–3). | channel, string |
| **Contactor** | The normally-open DC isolation contactor (TE Kilovac LEV200A4ANA) between the rectifier output and the battery. Energize-to-close. No auxiliary contact, so its position is not sensed. | breaker (the manual procedure in #7 says "breaker"; the part is the contactor), relay (as a name for the contactor) |
| **Relay pin** | The hub GPIO (`relayN_pin`, config key `relay`) that drives the contactor coil through an out-of-ESP MOSFET stage. | relay (alone) |
| **Interlock** | The 5-state machine that sequences CAN on/off with the contactor: `ISOLATED`, `CONNECTING`, `CONNECTED`, `DISCONNECTING`, `FAULT_LATCHED`. | relay logic, relay state machine |
| **Connect / Disconnect** | The interlock sequences in #7. Connect: CAN on with walk-in, ramp to `connect_voltage`, then close the contactor. Disconnect: CAN off, short settle, then open the contactor. | enable/disable (those are CAN control bits) |
| **Emergency open** | Opening the contactor at once, with no settle. Used only by the overvoltage trip. | trip (alone) |
| **Output** (the entity) | The per-rectifier switch for DC on/off (control-byte bit 7). Its relation to the interlock is open (spec Q-7). | DC switch, enable |
| **Live setpoint** | The value the operator last asked for, sent as a volatile write that the rectifier forgets after about 30 s unless it is re-sent. | online setpoint, current setpoint |
| **Failsafe** | The permanent setpoint stored inside the rectifier. The rectifier falls back to it when volatile writes stop. Written only by an explicit **commit failsafe** action. | permanent setpoint (as the entity name), default |
| **Commit failsafe** | The one user action that writes the permanent voltage and current registers (`0x24` / `0x19`). | save, persist |
| **Config window** | The per-rectifier `[min, max]` for a setpoint, set in YAML. It must lie inside the **hard ceiling**. | limits, range (alone) |
| **Hard ceiling** | The constants compiled into the code: 58.4 V and 62.5 A. No YAML value can exceed them. | max (alone), protocol range |
| **Reject** | The response to an out-of-window write: leave the setpoint unchanged, write nothing to the rectifier, and report it. The code never clamps silently. | clamp (as the behaviour), coerce |
| **Boot gate** | The voltage threshold (about 54.4 V) below which the hub restores the last live setpoint after boot. At or above it, the hub waits for a human. | boot clamp |
| **Liveness state** | `ONLINE`, `AC_ASSUMED_OFF` or `OFFLINE`, derived from the age of the last frame on the bus. | online flag, heartbeat, discovery |
| **Comms lost** | `can_comms_lost`, defined as `liveness_state != ONLINE`. A derived value with no detector of its own. | link down |
| **Telemetry path A / B** | A: query a pid and read an IEEE-754 float reply. B: decode the unsolicited broadcast status frame (integer-packed). | polling mode, broadcast mode |
| **Walk-in** | The rectifier's output-voltage ramp (command `0x32`). The interlock enables it for the connect ramp. | soft start |
| **Domain logic** | The dependency-free C++ in `r48_logic.h/.cpp`: clamp/reject, interlock, liveness, frame codec. It has no `esphome/` includes. | business logic, the lambda |
| **Adapter** | The thin ESPHome component class that holds entity pointers, moves frames and delegates every decision to the domain logic. | wrapper, driver |
| **Slice** | One vertical build increment, running from entity through adapter and pure function to CAN frame. It compiles and flashes alone. | phase, step |
| **Bench** | A check on real hardware. A fact is **unverified** until a bench has confirmed it. Third-party captures and forum posts do not count. | tested, confirmed (without a bench) |
| **Unverified** | The label for any value or behaviour that comes from sources and has no bench confirmation on this project's hardware. | assumed, probably |

### Retired terms

Earlier decisions used these words. They no longer describe the build. Use them only when explaining a rejected alternative.

- **String**, **gang**, **aggregate telemetry**: #12's model of several rectifiers per bus. Retired by #4 (ADR-0001).
- **Slot pool**, **auto-discovery**: #11's wording. The topology binds one rectifier to one configured bus, so nothing is discovered or claimed. Addressing is still open (#5, #14).

## Out of scope

- Custom PCB design. The code targets ESP32-S3-WROOM with SN65HVD230 but does not design the board (#1, #9).
- More than one rectifier on a bus, and any per-unit CAN addressing. Blocked on the hardware capture in #14. #5 stays open as a revisit trigger (#10).
- Alarm and fault entities, and the fault-code status LED scheme. Parked until #14 captures the alarm bitmap. The LED pin is reserved (#4, #9).
- The Zigbee AC power-cycle automation. It lives in Home Assistant. The hub only supplies the trigger signal, `liveness_state == AC_ASSUMED_OFF` (#1, #15).
- AC-input read sensors and the extended pids `0x17`–`0x22` (#4).
- OE3KAR's setpoint IDs, its "save" commands and its 2.3 A finding. They failed or are guesses (R, OE3KAR addendum; A §3).
- Targets that ESPHome does not support (STM32, Raspberry Pi Linux). Only the domain-logic header is portable (#16).
- Arbitration between the API and MQTT control surfaces (#8).
- Any code, firmware or hardware work in the map itself (#1).
