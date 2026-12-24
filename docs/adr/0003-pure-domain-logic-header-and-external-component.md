# 0003. Domain logic is a dependency-free header; entities are an external component

Status: accepted. Amends ADR-0002. Source: #16.

## Context

#6 and #7 promise red-first tests of a pure clamp function and a pure interlock state machine. #3 put R48 logic in `on_frame` lambdas, and a lambda in YAML has no seam to test. The map's standing constraint is test-first (#1). The prior art has 0 test files, and its domain constants sit commented out at the bottom of a header (#16).

## Decision

- All domain logic lives in `components/r48/r48_logic.h/.cpp`: free functions over plain structs with **zero `esphome/` includes**. That covers clamp/reject (#6), the interlock (#7), liveness (#15), and the frame codec including `pct = A/62.5×121` (#4).
- Entities register through an external component, `components/r48/`: `__init__.py` schema and codegen plus per-platform `sensor.py`, `number.py`, `switch.py`, `button.py`. The component class is a **thin adapter**: it holds entity pointers, moves frames, and delegates every decision.
- Tests are plain `g++` plus `assert`, with no framework and no hardware: `g++ -std=gnu++20 -I components/r48 tests/test_r48_logic.cpp -o /tmp/t && /tmp/t`.
- CI keeps the layer pure: `! grep -rq "esphome/" components/r48/r48_logic.h components/r48/r48_logic.cpp`.

## Rejected alternatives

- **googletest via ESPHome's `[env:native]` harness.** It is monorepo-bound, and external components do not inherit it (esphome/esphome#13112, #12987). It stays the upgrade path if the component is ever upstreamed.
- **YAML `packages:` with lambdas.** Untestable. #16 judged the external component the official steer and the better fit for about 15 entities × 4 rectifiers.
- **`includes:` of a header.** Not deprecated, and it works with the pure header. Kept as a fallback if component codegen proves too costly.
- **Logic inside adapter classes** (the prior art's shape). It houses the mess and does not prevent it.

## Consequences

- Every slice has a test seam. Slice 1's red test needs no hardware, so #14 does not block the build.
- The `on_frame` lambda becomes a one-line delegation.
- The header is the only portable asset. No code layout moves the project to STM32 or a Raspberry Pi, because ESPHome does not target them.
- The test command above compiles only the test file. If `r48_logic.cpp` is a separate translation unit it must be added to the command (spec Q-21).
