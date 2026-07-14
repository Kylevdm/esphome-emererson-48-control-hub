# R48-3000e3 CAN protocol reference

Reconciled from PurpleAlien/R48_Rectifier, leodesigner + IxioJo (maintained) + Kylevdm ESPHome components, anikrooz/Emerson-Vertiv-R48, the Endless-Sphere reverse-engineering thread, and Vertiv datasheets. Resolves map ticket #2. **Disagreements between sources are flagged inline — treat those as "verify on hardware".**

## Physical layer

- **Bit rate: 125 kbit/s**, **29-bit extended** identifiers. Consistent across every source.
- Transceiver on the ESP side (MCP2515 now / SN65HVD230 later); 120Ω termination as usual.

## CAN identifiers (all known)

| ID | Role |
|---|---|
| `0x0607FF83` | **SET** — voltage & current setpoints (`03 F0 00 …`) |
| `0x06080783` | **CTL** — control byte (DC off / AC off / fan / LED) |
| `0x06000783` | **REQUEST** — query a single parameter (`01 F0 00 <pid> …`) |
| `0x0707FF83` / `0x0717FF83` | **SYNC / keepalive** (anikrooz issues both at init) |
| `0x060F8003`, `0x060F8007`, `0x0707F803` | **DATA** — telemetry the rectifier broadcasts/responds on |

> Source note: PurpleAlien lists the request ID as `0x06000783` and set as `0x0607FF83`, with an inline `# or 06080783 ?` uncertainty. IxioJo/anikrooz confirm `0x06080783` is a *separate* control-flag ID, not an alternate set ID.

## ⚠️ Addressing — the load-bearing finding

**The R48 has no user-settable CAN address, and no per-unit addressing on a shared bus.** Confirmed independently by the community wiki summary, the Endless-Sphere thread ("Each command is taken into account by all 3 power supplies"), and every code source (all assume one unit per bus).

Implications for this project:
- A command broadcast on the shared bus is obeyed **identically by every rectifier on it** — you cannot set unit #2 to a different voltage than unit #1.
- On query, **all units answer on the same IDs** → responses collide / are indistinguishable. You can't tell which rectifier reported what.
- Therefore **individual control + auto-discovery of N rectifiers on ONE bus is not achievable with the stock protocol.** Individual control requires **one CAN bus (one transceiver) per rectifier**, or accepting the units as a single gang (one setpoint, aggregated telemetry).

This contradicts map decisions #3 (dynamic auto-discovery) and #4 (full per-rectifier control) as currently written → see the new topology-decision ticket.

## Telemetry — two distinct data paths

Sources split on *how* telemetry arrives; the R48 supports **both**:

**A. Explicit query → IEEE-754 float response** (PurpleAlien, leodesigner, IxioJo)
Send `01 F0 00 <pid> 00 00 00 00` on REQUEST; unit replies with the value as a **float in bytes 4–7**.

| pid | Value | Unit | Notes |
|---|---|---|---|
| `0x01` | Output voltage | V | direct float |
| `0x02` | Output current | A | direct float |
| `0x03` | Output current limit | % of rated | ×100 to get % |
| `0x04` | Temperature | °C | direct float |
| `0x05` | Input (supply) voltage | V AC | direct float |
| `0x17`–`0x22` | input freq / input power / input temp / efficiency / input current / output power | — | **present in the protocol but commented-out/unverified in leodesigner** — confirm pids + scaling on hardware |

> **Endianness disagreement:** IxioJo's C++ decodes the float **big-endian** (MSB at byte 4); PurpleAlien encodes *commands* little-endian. Verify byte order empirically per direction — likely commands LE, responses need testing.

**B. Unsolicited broadcast status frame, integer-packed** (anikrooz)
The unit periodically broadcasts a status frame (anikrooz keys on internal msg id `0x11`):
- `voltage = (rxBuf[1]<<8 | rxBuf[2]) / 1022` V
- `current = (rxBuf[6]<<8 | rxBuf[7]) * 2` mA
- `rxBuf[2] == 0x10` flagged as a **fault/alarm** indicator (single observation, not a documented bitmap).

> This integer path uses **completely different scaling** from the float path. Both appear real (query vs broadcast). Decide which the ESP relies on; the broadcast path needs no polling but exposes fewer fields.

## Writable commands

All setpoints: `03 F0 00 <cmd> <float bytes>` on `0x0607FF83`.

| Setpoint | Online/volatile | Offline/permanent | Range | Encoding |
|---|---|---|---|---|
| Output voltage | `0x21` | `0x24` | 41.0–58.5 V | float (LE per PurpleAlien) |
| Output current limit (%) | `0x22` | `0x19` | 10–121 % (121 % = rated 62.5 A) | (pct/100) as float |
| Output current (A) | via `0x22` | — | 5.5–62.5 A | `pct = current/62.5*121` |
| AC input current limit | `0x1A` | — | — | direct float |
| Walk-in (ramp) | `0x32` | — | `…00 <en> 00 00` + optional 4-byte float seconds | enable byte |
| Restart-after-overvoltage | `0x39` | — | `…00 <state> 00 00` | state byte |

**Volatile vs permanent:** online (`0x21`/`0x22`) values **expire ~30 s** unless re-sent (repeat every ~15 s). Offline (`0x24`/`0x19`) **persist across power cycles** — use sparingly (flash-wear/unknown write-cycle limit → feeds setpoint-safety ticket #6).

> anikrooz uses a different voltage encoding (`(vout-320)*0x40000/10`) and current-% (`ioutp/10*0x800000 + 0x3D000000`) — these are just integer reconstructions of the same IEEE-754 floats. Same wire result, verify.

## Control byte — `0x06080783`

Frame `00 F0 <ctl> 80 00 00 00 00`, where:

```
ctl = (dcOff << 7) | (fanFull << 4) | (flashLed << 3) | (acOff << 2) | 1
```

- bit7 DC off · bit4 fan full · bit3 flash LED (identify) · bit2 AC off · bit0 always 1 (enable)

`flashLed` is the built-in **identify** mechanism — useful for mapping a physical unit to a slot.

## Fault / alarm reporting — GAP

**No source has a verified alarm/status bit map.** Only signals found: the `0x10`-in-byte-2 fault flag (anikrooz, single observation) and comms-timeout heuristics (anikrooz: 20 s → assume AC off, 25 s → re-init). The Vertiv controller reads richer alarm flags over this bus but the bit layout isn't published in any open source. **→ fault-LED scheme + Zigbee power-cycle hook fog cannot fully graduate until fault frames are captured on real hardware.**

## Open items requiring hardware capture

1. Alarm/status frame layout and fault bit meanings.
2. Confirm the `0x17`–`0x22` extended telemetry pids + scaling.
3. Response endianness (query float path).
4. Whether the broadcast status frame (path B) is emitted unprompted by *this* firmware revision.

## Addendum — OE3KAR captured-log analysis (2025-12)

New source [OE3KAR/R48-3000e3-voltage-control](https://github.com/OE3KAR/R48-3000e3-voltage-control) adds real captured CAN logs (`LOGANALYSIS.md`, `logs/`). **Split verdict: telemetry findings are gold; its setpoint/permanent-save path is unverified junk — do not adopt it.**

### Confirms/extends the integer broadcast telemetry path (path B), on `0x0707F803`
Byte layout of the unsolicited status frame:

| Byte | Meaning |
|---|---|
| 0 | **message type** — `0x01` status · `0x02` beacon · `0x03` extended · `0x04` alarm · `0x11` operational(under load) · `0x12` broadcast/keepalive (~3 s) |
| 1–2 | **voltage** = `(B1<<8 \| B2) / 1024` |
| 3 | **status/warning flags** |
| 4–5 | constant `0x19DC` (6620) — unresolved (current-limit setting? model/cal id?) |
| 6–7 | **real-time current**, `mA ≈ value / 4` (needs calibration) |

- **Voltage /1024 (not /1022):** clean captures (`0xC000`→48.0, `0xA800`→42.0, `0xE800`→58.0) resolve the earlier /1022-vs-/1024 disagreement in favour of **/1024**.
- **Current scaling disagreement persists:** OE3KAR `/4` vs anikrooz `×2 mA`. Both need bench calibration.

### First hardware capture of a fault bit (partial progress on the alarm-bitmap GAP)
Captured live during a voltage collapse: **byte 3 bit 4 (`0x10`) = undervoltage/overload protection active.** This **relocates** the earlier single fault-flag observation (was reported as byte 2) to **byte 3**, and confirms its meaning. Only 1 of 8 bits known — the rest of the bitmap still needs capture. Message-type `0x04` is the dedicated alarm frame.

### ⚠️ Do NOT use OE3KAR's control path
- Its setpoint command ID `0x108180FE` / `0x108040FE` **failed in their own logs** ("COMMAND FAILED – no voltage change… wrong CAN ID") — different address space from the working telemetry. Keep the verified **float-on-`0x0607FF83`** setpoint path.
- `PERMANENT.md` EEPROM/save commands (`0x02`/`0x05`/`0x06`/`0xFF`) are explicitly *"commonly used in similar protocols"* **guesses**, untested. Keep the verified offline/permanent `0x24`/`0x19` path.
- Its "PSU fails at 2.3 A (3.7% of rating)" headline is almost certainly **because the current-limit command never landed** (walk-in/default state), not a real hardware limit. Ignore for `current_max` defaults.
- **Reconcile-on-hardware:** the ×1024 *voltage* encoding is arithmetically valid (`0xE800`=58 V) but was sent to the wrong ID — whether the true setpoint is float-on-`0x0607FF83` or int×1024-on-another-ID is unresolved.

### Unread input for OEM addressing (#13)
`whitepapers/Emerson_r483000e3.pdf` (937 KB) may be the actual OEM protocol doc — candidate primary source for the per-unit-addressing reverse-engineering ticket #13.

## Sources

- https://github.com/OE3KAR/R48-3000e3-voltage-control — `LOGANALYSIS.md`, `PERMANENT.md`, `logs/`, `whitepapers/` (captured-log analysis; telemetry gold, control path unverified)
- https://github.com/PurpleAlien/R48_Rectifier — `rectifier.py`
- https://github.com/leodesigner/esphome-emerson-vertiv-r48 · https://github.com/IxioJo/esphome-emerson-vertiv-r48 · https://github.com/Kylevdm/esphome-emerson-vertiv-r48 — `components/emerson_r48/*`
- https://github.com/anikrooz/Emerson-Vertiv-R48 — `src/VertivPsu.{h,cpp}`
- https://endless-sphere.com/sphere/threads/emerson-vertiv-r48-series-can-programming.114785/
- Vertiv R48-3000e3 datasheet/manual (vertiv.com)
