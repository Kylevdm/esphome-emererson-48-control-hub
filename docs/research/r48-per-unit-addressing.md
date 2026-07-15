# R48-series per-unit CAN addressing — reverse-engineering status

Resolves wayfinder ticket **#13**. Builds on `r48-can-protocol.md` (#2), which established the broadcast-only
verdict this doc revisits. Read that file first — this one only covers the addressing question.

## Verdict

**Partially reverse-engineered — structure is known, the assignment handshake is not.** As of today (2026-07-15):

1. The **29-bit CAN ID's field layout is now decoded** (protocol number / point-to-point flag / destination
   address / source address / counter), from a single forum source, and it is **arithmetically consistent with
   every CAN ID already in `r48-can-protocol.md`** — the community's "broadcast `FF` byte" is literally the
   `DSTADDR` field set to the broadcast value. This is new information not in the existing protocol doc.
2. **Official Vertiv manuals confirm a real addressing/identification mechanism exists** in the OEM system —
   an "Address Code" the rectifier reports to the controller, a dedicated "addresses contradictory" fault, and
   a controller-driven "identification" state (flashing LED) — across three independent manual revisions
   (R48-3000e3, R48-2000e3, eSure). This corroborates that per-unit addressing is a designed OEM feature, not
   folklore.
3. **Nobody has published a working handshake.** No source — forum, GitHub, patent, or Chinese-language —
   shows a captured, confirmed sequence of frames that assigns a non-broadcast destination address to a real
   rectifier and then unicasts to it successfully. The closest attempt (a Dec 2025 endless-sphere post with
   full addressed-unicast C code) is **untested against more than one physical unit** as of the most recent
   thread activity (Feb 2026) and its own comment says the multi-device support "should" work, not "does."
4. A parallel finding **explains a known dead end**: OE3KAR's failed setpoint IDs (`0x108180FE` / `0x108040FE`,
   flagged as junk in `r48-can-protocol.md`) sit in the address space of a **different manufacturer's**
   protocol (Huawei R4875G1), not Emerson/Vertiv's `0x060`-proto space — OE3KAR most likely copied a Huawei
   guess into an Emerson test and it correctly failed.

**Net effect on the map decision this ticket feeds:** the "one CAN bus per rectifier" conclusion in
`r48-can-protocol.md` still stands as the *safe, buildable-today* position. But it is no longer accurate to
say the R48 protocol has *no* addressing concept — it has one, it's just unimplemented by the open-source
community. Hardware capture with 2+ real rectifiers on one bus (issue #14) is the one thing that would
resolve this either way; §5 below specifies exactly what to record.

## 1. The CAN ID bit-field layout (new — endless-sphere, Dec 2025)

Source: [endless-sphere thread, post #110](https://endless-sphere.com/sphere/threads/emerson-vertiv-r48-series-can-programming.114785/page-5),
user **masterq**, Dec 1 2025, posting an ESP-IDF (v5.5) C header for R48 CAN control. Quoted directly from the
post (verified by fetching the raw page HTML, not just search-summary — see caveat below on WebFetch
reliability):

```c
typedef struct r48_can_id_t
{
    //Adress is in this format:
    /*
    • Bits 28-20: Protokollnummer (PROTNO, 9 bits)
    • Bit 19: PTP (Point-to-Point Indikator)
    • Bits 18-11: Zieladresse (DSTADDR, 8 bits)
    • Bits 10-3: Quelladresse (SRCADDR, 8 bits)
    • Bits 2-0: CNT, RES1, RES2 (Zähler / Reserviert)
    */
    union {
        struct { uint32_t direct; } u32;
        struct {
            uint32_t res2:1;      // always 1
            uint32_t res1:1;      // always 1
            uint32_t cnt:1;       // 0 if last frame from this source, 1 if more frames coming
            uint32_t src_addr:8;  // Source Address: 0x00-0x7F from modules, 0xF0-0xF8 for master controllers
            uint32_t dst_addr:8;  // same range as src_addr
            uint32_t ptp:1;       // Point-to-point indicator; if broadcast, dst_addr is 0xFF
            uint32_t proto:9;     // always 0x060 for R48
        } bits;
    };
} r48_can_id_t;
```

**Confidence: high that the bit split is correct.** It decodes cleanly against every CAN ID already
catalogued in `r48-can-protocol.md`:

| ID | protno | ptp | dst_addr | src_addr | cnt | Role (from existing doc) |
|---|---|---|---|---|---|---|
| `0x0607FF83` | `0x060` | 0 | `0xFF` (broadcast) | `0xF0` (controller) | 3 | SET |
| `0x06080783` | `0x060` | 1 | `0x00` | `0xF0` | 3 | CTL |
| `0x06000783` | `0x060` | 0 | `0x00` | `0xF0` | 3 | REQUEST |
| `0x0707FF83` | `0x070` | 0 | `0xFF` | `0xF0` | 3 | SYNC/keepalive |
| `0x0717FF83` | `0x071` | 0 | `0xFF` | `0xF0` | 3 | SYNC/keepalive |
| `0x060F8003` | `0x060` | 1 | `0xF0` | `0x00` | 3 | DATA (response) |
| `0x060F8007` | `0x060` | 1 | `0xF0` | `0x00` | 7 | DATA (response) |
| `0x0707F803` | `0x070` | 0 | `0xFF` | `0x00` | 3 | DATA (broadcast telemetry) |

Every ID the community independently flagged as "broadcast" decodes to `dst_addr = 0xFF`. Every response ID
decodes to `dst_addr = 0xF0` — i.e. **addressed back to the controller** — with `src_addr = 0x00`, consistent
with a rectifier that has never been assigned (or defaults to) a non-zero unit address. `0x08` (dst=0x00, ptp=1)
is odd for a command every source says every unit obeys identically — the simplest explanation is that all
public captures to date are single-rectifier-per-bus benches, where `dst_addr = 0x00` is either a wildcard-ish
default or simply the only unit ever present to answer, so nobody has been in a position to notice a real
`dst_addr` mismatch. **This is speculation, not a verified claim — flagged for hardware capture.**

Also new from the same source: an extended **status bitmap** (bytes 4-7 of the telemetry frame) with named
bits including `module_identification` (byte 5) and `duplicate_module_id` (byte 6), plus an error-type
enum entry `R48_DATA_ERRTYPE_ADR_IDENT_RUNNING = 0xF4`. These **directly name an addressing/identification
process** in the wire protocol — "identification running" is a distinct error/status code, and "duplicate
module id" implies the controller can detect an address collision. This overlaps and should eventually be
reconciled with the byte-3/bit-4 fault flag already documented in `r48-can-protocol.md`'s OE3KAR addendum
(different byte, same fault-bitmap gap) — flagged as a hand-off to that doc, not resolved here.

**Confidence: low-medium that any of this is exercised as a working handshake.** masterq's own post says the
code "should support multiple devices" (aspirational phrasing) with `R48_MAX_DEVICE_COUNT` set to 2. The
implementation auto-registers a device the first time it observes a distinct `src_addr` in an unsolicited
status frame (`r48_route_message`: *"New device detected at address 0x%02X, allocating memory"*) — i.e. it
assumes rectifiers **already emit unique non-zero `src_addr` values on their own**, with no explicit
assignment step coded. Nobody in the thread reports testing this against two real, physically distinct
rectifiers on one bus; the thread (through page 6, its current end as of Feb 2026) moves on to unrelated
hardware-fault troubleshooting without anyone confirming or refuting it.

## 2. Official Vertiv manuals confirm addressing is a real OEM feature

Three independent manual PDFs, spanning two rectifier families and revision years, all describe the same
addressing concept — extracted directly from the PDFs' text streams (Vertiv's PDFs resist naive tools; text
was recovered by decompressing FlateDecode content streams and reassembling `Tj`/`TJ` runs):

- **R48-3000e3 NetSure Rectifier Module User Manual** (`UM1R483000e3`, Rev 1.1, 2018) — via
  [OE3KAR/R48-3000e3-voltage-control `whitepapers/Emerson_r483000e3.pdf`](https://github.com/OE3KAR/R48-3000e3-voltage-control/blob/master/whitepapers/Emerson_r483000e3.pdf)
  (this is the file `r48-can-protocol.md` flagged as "unread input for OEM addressing (#13)" — now read).
- **R48-2000e3 NetSure Rectifier Module User Manual** (`UM1R482000e3`, Rev K) —
  https://www.vertiv.com/4939dc/globalassets/products/critical-power/dc-power-systems/r48-2000e3-rectifier-user-manual.pdf
- **eSure Rectifier Module User Manual** (2023) —
  https://www.vertiv.com/48ed44/globalassets/products/critical-power/dc-power-systems/r48-2000e-user-manual.pdf

All three list, verbatim, under **"Information gathered by the Controller from the Rectifier"** (Table 5 /
1.13 depending on manual): `... Imbalance Output Current, Address Code, Date, Software Version, Hardware
Version`. **"Address Code" is reported to the controller as telemetry, in the same table row-group as
firmware/hardware version** — i.e. it behaves like just another queryable pid, consistent with the existing
query protocol (`01 F0 00 <pid> ...` → float response) rather than a special out-of-band mechanism.

All three also list an identical fault under the Alarm (Red) indicator: **"Rectifier addresses
contradictory"** — a dedicated fault condition for address collision, confirming the controller does
validate uniqueness of whatever "address" this is.

The eSure manual additionally documents the Power (Green) LED's alarm-state meaning: **"Flashing — The
rectifier is being identified by the controller."** This is a distinct, named, controller-driven
identification process with a physical indicator — the manual-level confirmation that closest matches the
user's hypothesized "inventory walk." All three manuals also warn: *"Certain functions (i.e. rectifier
current limit, rectifier addressing) may require adjustment when adding or replacing a rectifier module"* —
addressing is explicitly tied to physical module insertion/removal events, consistent with either a
per-slot assignment or a re-run identification pass on topology change.

**None of the three manuals give wire-level detail** (no CAN IDs, no frame formats, no byte layouts) — as
expected, since these are installer/end-user manuals, not the integrator protocol spec. No "serial number"
term appears in any of them (0 hits across all three extracted texts). **This is the ceiling of what public
official Vertiv documentation currently offers** — confirms the feature exists and is named, gives zero
protocol bytes.

## 3. The Huawei R4875G1 sibling-family precedent (different manufacturer — informative, not transferable)

**R4875G1 is a Huawei module, not Emerson/Vertiv** — confirmed via the GitHub repo description
([mjpalmowski/CAN-BUS-control-R4875G1-with-ESPHome-and-MQTT](https://github.com/mjpalmowski/CAN-BUS-control-R4875G1-with-ESPHome-and-MQTT):
*"Control one or more R4875G1 ... via ESP32... on HUAWAI R4875G Battery-Charger"*). It's easy to conflate
with Emerson's R48 naming, and evidence below suggests at least one Emerson investigator did.

[Discussion #4 of that repo](https://github.com/mjpalmowski/CAN-BUS-control-R4875G1-with-ESPHome-and-MQTT/discussions/4)
("How to distinguish if two R4875G1 are running on the same CAN bus") describes a **working, community-verified
per-unit addressing scheme for the Huawei module**:

- Units self-assign sequential CAN IDs on power-up: unit 1 on `0x1081407F` (commanded via `0x108180FE`), unit 2
  on `0x1082407F` (commanded via `0x108280FE`), incrementing per unit — persisting semi-permanently across
  power cycles, negotiation mechanism itself unclear.
- Sending all-zero data to `0x108150FE` (adjust second byte-pair per unit) triggers a **six-packet serial-number
  identification response** on `0x1081507F`/`0x1081507E`.
- Physical **backplane resistor networks** (pull-to-ground on pins 11-12) provide up to 32 addressable slot
  positions as an alternative/complementary addressing input — i.e. Huawei's scheme mixes software
  negotiation with hardware slot-strapping.

**Why this matters for the R48 (Emerson/Vertiv) investigation, despite being a different vendor:**

- It **directly explains a documented dead end.** `r48-can-protocol.md` flags OE3KAR's setpoint IDs
  `0x108180FE` / `0x108040FE` as failing on their own hardware ("COMMAND FAILED — wrong CAN ID"). Those IDs
  are *exactly* the Huawei R4875G1 address-space pattern above (`0x1081x0FE`, `0x1082x0FE`, ...). This is
  strong circumstantial evidence OE3KAR copied a Huawei-family ID guess onto an Emerson/Vertiv unit, and it
  correctly failed because Emerson's `0x060`-proto address space (§1) is unrelated. **Confidence: medium-high**
  this is the actual explanation — the ID pattern match is precise, but no direct statement from OE3KAR
  confirms they sourced it from a Huawei reference.
- It demonstrates that **in this exact market niche (used telecom rectifiers repurposed for DIY power), at
  least one manufacturer has a publicly reverse-engineered, working per-unit CAN addressing scheme** —
  raising confidence that Emerson/Vertiv's (as-yet-unreversed) equivalent is a similarly tractable, real
  mechanism rather than vaporware, and giving a template of what to look for: auto-negotiated sequential IDs,
  serial-number report frames, and/or physical backplane slot pins as inputs.
- A DIY Solar Forum "Chargenectifier" search summary separately mentions users experimenting with "resistor
  values between pin 12 and ground to simulate placement in a Huawei rack... slot positions 1-4" — **this
  most likely also describes the Huawei R4875G1 backplane technique**, not a confirmed Emerson mechanism; the
  chargenectifier thread covers multiple rectifier brands and the search-snippet tool conflates pages, so
  this is flagged low-confidence / needs direct thread verification, not relied upon in the verdict above.

## 4. Community consensus (unanimous): "no known way" — as of every source predating §1

Every other source consulted — the bulk of the endless-sphere thread, all forked ESPHome components
(leodesigner/IxioJo/Kylevdm), PurpleAlien/R48_Rectifier, anikrooz/Emerson-Vertiv-R48 — states or assumes there
is **no way to address individual R48/Vertiv rectifiers**, full stop:

- *"There is currently no way to change the address of R48 rectifiers... you either have to configure them
  once, or have them on separate CAN buses."* — paraphrased consensus across
  [endless-sphere](https://endless-sphere.com/sphere/threads/emerson-vertiv-r48-series-can-programming.114785/)
  and [diysolarforum "Chargenectifier"](https://diysolarforum.com/threads/diy-chargenectifier.56329/page-7).
- [anikrooz/housebatt README](https://github.com/anikrooz/housebatt/blob/main/README.md): *"I have 2 BMS CAN
  buses due to duplicated module numbers, ordinarily 2 would be enough, one for the Vertiv PSU at 125kbps"* —
  a real user hitting the exact "can't tell units apart" wall in practice, working around it with separate
  buses rather than solving addressing. This is the strongest piece of *negative* evidence: someone who owns
  multiple units and cares about the problem still didn't crack it.
- GitHub issue/PR search across `leodesigner/esphome-emerson-vertiv-r48` and `PurpleAlien/R48_Rectifier` for
  "address" / "multiple rectifier" / "serial" returned **zero results** — the addressing question has not
  even been opened as an issue in either repo as of this writing.

## 5. Dead ends (explicit)

- **Chinese-language sources**: `bbs.21dianyuan.com` (艾默生R48-2900模块CAN总线的通讯协议) blocks scripted
  fetches (HTTP 403 on both WebFetch and a spoofed-user-agent `curl`) — could not be read directly; search-engine
  snippets of it add nothing beyond the already-known broadcast IDs and float encoding. `kechuang.org`,
  `mydigit.cn` (Huawei R4850G2 CAN protocol writeup) and various Chinese parts-marketplace pages surfaced but
  none discuss addressing specifically in available snippets. **Not ruled out — just not accessible with the
  tools used here; worth a manual visit or an archive.org fetch if this becomes blocking.**
- **Patents**: a targeted search for Vertiv/Emerson Network Power rectifier auto-addressing patents returned
  only generic, unrelated backplane-slot-addressing patents (assorted assignees, none Vertiv/Emerson) — no
  hit tying a specific patent to this protocol.
- **NetSure NCU/SCC controller manuals** (`UM1M830BNA`, `1M520HNA`) were fetched but are large (8.5MB+),
  image/font-encoded PDFs that resisted both WebFetch's renderer and this session's zlib-stream-reassembly
  script (glyph IDs instead of literal text, likely a subsetted/custom font encoding) — **not text-searched,
  genuinely unread**, unlike the rectifier module manuals in §2 which did yield readable text. These are the
  most likely place to find the actual wire-level addressing handshake (they're the *controller* manuals, not
  the rectifier manuals) and are worth revisiting with a proper PDF text extractor (`poppler-utils`/`pdftotext`
  or `mutool`, neither available in this sandbox).
- **OE3KAR's own addressing attempt** (`0x108180FE`/`0x108040FE`) is a confirmed dead end on their hardware,
  and per §3 above is now understood as probably-wrong-manufacturer's-address-space, not just "wrong ID."

## 6. What a hardware capture (issue #14) needs to record to close the gap

Given §1-§3, the fastest path to a verified answer requires **two physically distinct rectifiers on one CAN
bus**, which the existing captures behind `r48-can-protocol.md` do not have. Specifically capture and check:

1. **Unsolicited status frames' `src_addr` field** (bits 10-3 of the ID, per §1) from both units — are they
   distinct and non-zero, or do both units show `src_addr = 0x00`? This single fact decides whether masterq's
   passive-discovery assumption (§1) is real or aspirational.
2. **Power-on sequence with both units live simultaneously** — watch for any frames in the first few seconds
   distinct from steady-state traffic (an identification/enumeration burst would appear here if it exists),
   and watch the green Power LED on each unit for the "flashing = being identified" state documented in §2 —
   correlate LED behavior to bus traffic timestamps.
3. **Try masterq's point-to-point send**: transmit a unicast frame (`ptp=1`, `dst_addr` = a small sequential
   value like `0x01`/`0x02`, `src_addr = 0xF0`) targeting the query pid (`0x01` Vout) and see which physical
   unit — if any — answers, and on what `src_addr`.
4. **Deliberately create an address collision** (if both units default to `src_addr = 0x00`, this is already
   the case) and watch for the "Rectifier addresses contradictory" fault (§2) to fire, and the `duplicate_module_id`
   bit (§1, byte 6 of the extended status bitmap) to set — this would confirm both the fault-bitmap layout and
   that "address" here means something the hardware actively arbitrates, not just a cosmetic label.
5. **Physical/backplane check**: inspect whether the R48-3000e3's backplane connector has any pins besides
   power/CAN-H/CAN-L that could carry a slot-strap signal (per the Huawei R4875G1 pin-11/12 precedent, §3) —
   if such pins exist and are read by the rectifier, that's a materially different (and probably easier to
   reverse) addressing mechanism than a CAN-level negotiation protocol.

## Sources

- https://endless-sphere.com/sphere/threads/emerson-vertiv-r48-series-can-programming.114785/page-5 — masterq's CAN ID struct + status bitmap (post #110, Dec 1 2025); thread continues to page-6 (Feb 2026) without follow-up testing
- https://github.com/OE3KAR/R48-3000e3-voltage-control/blob/master/whitepapers/Emerson_r483000e3.pdf — Vertiv R48-3000e3 NetSure Rectifier Module User Manual (UM1R483000e3, Rev 1.1) — "Address Code" / "addresses contradictory"
- https://www.vertiv.com/4939dc/globalassets/products/critical-power/dc-power-systems/r48-2000e3-rectifier-user-manual.pdf — R48-2000e3 manual (Rev K) — same addressing language, cross-model confirmation
- https://www.vertiv.com/48ed44/globalassets/products/critical-power/dc-power-systems/r48-2000e-user-manual.pdf — eSure Rectifier Module User Manual (2023) — "being identified by the controller" LED state
- https://github.com/mjpalmowski/CAN-BUS-control-R4875G1-with-ESPHome-and-MQTT/discussions/4 — Huawei R4875G1 (different manufacturer) working per-unit addressing precedent
- https://github.com/anikrooz/housebatt/blob/main/README.md — real-world "duplicated module numbers" pain point, unresolved
- https://diysolarforum.com/threads/diy-chargenectifier.56329/ (search-snippet only; pages 4-30 span multiple rectifier brands) — low-confidence backplane-resistor mention, unverified against direct fetch
- https://endless-sphere.com/sphere/threads/emerson-vertiv-r48-series-can-programming.114785/ (all pages) — community consensus that no addressing scheme is known/used
- r48-can-protocol.md (this repo, #2) — baseline broadcast-ID catalogue this doc cross-checks the bit-layout decode against
- Attempted and not usable: bbs.21dianyuan.com (403 blocked), Vertiv NetSure NCU/SCC controller manuals (UM1M830BNA, 1M520HNA — unreadable with available tooling), generic patent search (no Vertiv/Emerson-specific hit)
