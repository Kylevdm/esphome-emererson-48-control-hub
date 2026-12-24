# 0010. Ten vertical slices, ordered by risk to hardware; bench only where facts are unverified

Status: accepted (signed off 2026-07-15). Source: #10.

## Context

The spec must decompose into small slices that each compile and flash alone, following TDD. Several protocol facts are unverified, and #14's capture is a human task that must not stall the build.

## Decision

- **True vertical slices** (entity, adapter, pure function, CAN frame), not a pure-logic-first ladder. One carve-out: slice 0, a walking skeleton. Inside each slice the order is red `g++` + `assert` test, then green function, then adapter.
- **Order by risk to hardware, ascending**: read-only telemetry first, the contactor late. Each slice's verification tooling is built by earlier slices.
- **Definition of done**: host tests green, plus `esphome compile`, flash and entity visibility, for every slice. **Bench verification is required only where a protocol fact is unverified**, flagged per slice.
- **Unverified constants are quarantined behind YAML calibration knobs.** The map does not pause for #14.
- **Config is list-shaped from slice 0**: the schema accepts 1 to 4 rectifier blocks, with one instantiated until the scale-out slice.
- Output power (W) is derived as V × I, not read from a frame.
- #6's and #7's "5 slices" are demoted to per-slice test ladders. The interlock splits into 7a (happy paths, with the full 5-state enum) and 7b (overvoltage latch, boot auto-connect, comms-loss hold).
- The API alone is used until a late dual-transport slice.
- Each slice has a model assignment: haiku, sonnet, or opus for interlock 7a only. "Premium only where code meets the physical world with irreversible consequences."

## Rejected alternatives

- **Pause the map for #14.** The invariant slices survive the capture's outcome.
- **A horizontal build** (all pure functions, then all adapters). Defers integration risk.
- **Rebuilding discovery slices.** The old "claim a discovered rectifier into a slot" slice no longer exists (#10).

## Consequences

- #5 is a revisit trigger, not a blocker.
- The slice table, its dependencies and its gaps are in `docs/spec.md` §12. The sources omit one dependency: slice 7b uses the boot gate from slice 5 (spec Q-17).
