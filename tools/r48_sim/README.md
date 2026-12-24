# Offline R48-3000e3 simulator

One **rectifier** per **bus**, in memory. The simulator gives hub tests a deterministic
source of frames and lets them exercise conflicting protocol readings. It cannot open
CAN, serial, or network interfaces. Passing against it is **not a bench check**;
all source claims below are **unverified** on this project's hardware. The vectors
are synthetic and cannot establish protocol facts or close spec questions.

## Run

Python 3.12; standard library only at runtime. From the repository root:

```sh
python3 -m tools.r48_sim list
python3 -m tools.r48_sim run connect-walk-in
python3 -m tools.r48_sim run steady --profile voltage-1022
python3 -m pytest -q  # pytest 9
```

`--profile` accepts `default`, `voltage-1022`, `current-double`, `command-big`,
`reply-little`, `query-only`, `reply-8007`, `ac-limit-holds`, and `current-percent`.
In Python, construct a `Profile` to mix settings and pass it to `Rectifier(Clock(), ...)`.
The rectifier owns time advancement: `advance(ms)` moves the injected clock by a
nonnegative integer, returning all delivered `TimedFrame`s through the destination
(inclusive); use `receive(frame)` for a hub frame and its immediate replies at that
same clock time. `ignored` lists timestamp, frame and reason; `permanent_writes`
counts each accepted register write. `set_ac`, `silent_bus`, `hub_frames_lost`,
`appearance_delay_ms` (at construction), `force_output_voltage`, `path_b_warning`
and `corrupt_next_frame` inject faults. Drive `contactor_closed` from the test.

## Vector format (v1)

`tests/vectors/*.txt` and CLI `run` output are ASCII with LF line endings. First
line: `# synthetic r48-sim v1 scenario=<name> profile=<preset> <key>=<value> ...`.
The header enumerates every profile field (decimal integers; `True`/`False` for
booleans). Data lines are whitespace-separated, sorted by decimal milliseconds;
retain file order for equal timestamps. A plain C++ `std::getline` and
`std::istringstream` suffice (read the ID and each payload pair in base 16).

- `<ms> tx <8 hex ID digits> <hex payload>`: a hub frame input.
- `<ms> rx <8 hex ID digits> <hex payload>`: a delivered rectifier frame.
- Payload is one token, two digits per byte, no `0x`; `-` denotes zero bytes.
- `<ms> event <key> [args...]`: fixture input or sample point, never a CAN frame.
  Keys: `load open`, `load resistive <ohms>`, `load battery <V> <ohms>`,
  `appearance_delay <ms>` (initial configuration), `ac on|off`,
  `contactor closed`, `force_voltage <V>`, `sample` (no state change), and `end`
  (final observation timestamp, including when no frame is delivered there).

The AC loss samples straddle 20 s and 25 s since the last frame; the script does not
classify **liveness**. The connect script explicitly closes the **contactor** at a
chosen timestamp, not in response to a decision about telemetry. The overvoltage
script emits the voltage but never performs an **emergency open**.
Regenerate a vector with `run` using its header's scenario and profile, redirecting
stdout to its file. The tests regenerate and compare every file byte for byte.

## Assumptions

`R` is `docs/research/r48-can-protocol.md`; `§` and `Q` refer to `docs/spec.md`.
“Invention” means a simulator convention, not a proposal for the hub or a protocol claim.

| Assumption | Source / open question | Kind |
|---|---|---|
| Float SET ID/layout, CTL ID/layout and whole-byte flags, query ID/layout and pids 1–5, path A floats including fractional current limit | §5.2–5.3; R, Writable commands / Control byte / Telemetry | Sourced, unverified |
| Command floats little-endian, reply floats big-endian by default; each can be flipped independently | Q-13; R, Endianness disagreement | Sourced, unverified |
| Either path A reply ID; default `0x060F8003` | §5.3; R, CAN identifiers | IDs sourced, default selection invented |
| Reply generation copies `01 F0 00 <pid>` from query; decoder uses byte 3 for pid and ignores the other header bytes | §5.3 does not specify reply header | Invention |
| Path B status layout/types and opaque `0x19DC` word; bit 4 of byte 3 represents undervoltage/overload | §5.3; R, addendum | Sourced, unverified |
| Path B voltage /1024 or /1022; current /4 or ×2 mA; defaults 1024 and /4 | Q-13; R, Telemetry / addendum | Sourced, unverified; choosing /4 as the default is invented |
| Path B unprompted by default, approximately 3 s between type `0x12` frames | R, Open items 4 / addendum | Sourced, unverified for this firmware |
| Only type `0x12` is generated; first frame one full period after appearance or AC restore; no path B if unprompted broadcast is off; no SYNC stimulus/behavior (known IDs have opaque payloads) | Q-2; R, Open items 4 / addendum | Invention |
| Path B quantizes to nearest count (ties to even). `advance` raises `ValueError` if a value does not fit its field: with /4 mA, anything above about 16.38 A. The frames already collected in that call are lost, so discard the simulator after a raise. A dropped frame would look like comms loss, so use `current-double` or path A for larger currents. The /4 reading cannot express the rated 62.5 A in two unsigned bytes | §5.3 field widths; no overflow rule stated | Invention; the width limit is arithmetic |
| Voltage accepts 41.0–58.5 V; current encoding uses 62.5 A at 121%; either the 5.5 A floor (default) or 10% floor, with a tolerance of 1e-6 on the wire fraction for binary32 rounding in the sender, and the binary32 rated endpoint used for the inverse | §5.2, §6, Q-14; R, Writable commands | Range/ratio sourced, switch/default, tolerance and rounding convention invented |
| Voltage and DC current live setpoints expire after about 30 s; permanent registers survive an AC cycle | §5.2; R, Writable commands; ADR-0004 | Sourced, unverified |
| Exact independent deadlines (`now >= deadline`), live values mask updated failsafe values until expiry, every accepted permanent write counts, and no write acknowledgments | §5.2; R, Writable commands leaves these details unspecified | Invention |
| AC input limit accepts nonnegative finite amperes, affects no electrical calculation, expires by default (switchable), and falls back to unset on expiry or physical AC loss | §5.2, Q-9; no range or fallback stated | Invention (direct float encoding is sourced) |
| Initial failsafe 54 V / 62.5 A, all control flags clear, walk-in disabled, restart state unset; physical AC loss clears volatile and flag state but not fixture settings; AC off via CTL leaves the bus responsive and suppresses DC | §6.2 example, Q-16, Q-23 | Invention |
| Walk-in/control-state tail `00 <byte> 00 00`; walk-in byte 0 or 1, any restart byte recorded with no effect | §5.2; R, Writable commands; Q-16 | Tail sourced; validation and record-only semantics invented |
| Walk-in defaults to 6 s, starts on a walk-in write while DC is on or a DC-on edge when walk-in is enabled. It rises from zero as a linear fraction of the active setpoint; changing the setpoint can jump the target. DC-off cancels the ramp; disabling walk-in applies the target immediately | Q-16; §8 / §11.2; R, Writable commands | Invention |
| The documented optional walk-in duration is not implemented: the tail plus a 4-byte float would exceed 8 bytes. Set the ramp with `Profile.walk_in_ms` | §5.2; R, Writable commands | Omitted, source unclear |
| Open output has no load. A resistor is directly on the output; a battery is an ideal open-circuit voltage and series resistance behind the contactor. With active DC, use constant voltage until demand exceeds the DC current limit, then constant current; no reverse current. With DC off, a closed contactor shows battery voltage. No dynamics, losses or temperature model; path A reports 25 °C and 230 V AC (0 with CAN AC-off) | §8; no electrical plant specified | Invention |
| Silent bus drops outgoing only; hub frames lost drops incoming only; late appearance behaves like no power before its deadline; warning bit is manual; forced voltage overrides the active DC voltage observation only (current unchanged); corruption truncates one delivered outgoing frame and waits through drops | §7–8; §5.3 for warning bit | Invention (fault injection behavior) |
| Bad lengths/headers, non-finite/out-of-range writes, unknown commands/pids/IDs and unsupported SYNC are ignored and logged. Real rectifier behavior for these is unknown. No addressing, extended pids, or alternate setpoint IDs and speculative commands excluded by the spec | §5; ADR-0001 | Ignore/log behavior invented; scope from spec |
| Scenario controls, loads, fixture times, setpoint values and sample ordering are scripted, not hub policy. No interlock, liveness classification, config window or hard ceiling is implemented here | §6–8, §11 | Invention (fixtures); deliberate scope |
