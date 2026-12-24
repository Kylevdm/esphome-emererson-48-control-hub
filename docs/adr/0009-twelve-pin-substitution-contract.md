# 0009. Pin plan: a 12-pin substitution contract, MCP2515 INT unwired, dedicated contactor GPIOs

Status: accepted. Source: #9 (with #3 constraints). Open details in spec Q-10 and Q-11.

## Context

The hub targets WROOM (NodeMCU-32S with MCP2515) now, S3 next and C3 as a small target. The custom PCB is out of scope (#1). The contactor is the one failsafe path (ADR-0005).

## Decision

- A **12-GPIO substitution contract** sits at the top of `r48-hub.yaml`. The deployer fills in the values. The repo invents no pin numbers for any target:
  - 3 shared SPI: `spi_sck_pin`, `spi_miso_pin`, `spi_mosi_pin`
  - 4 MCP2515 chip-selects: `can0_cs_pin` … `can3_cs_pin`
  - 4 contactor outputs: `relay0_pin` … `relay3_pin`
  - 1 status LED: `status_led_pin`
- **MCP2515 INT lines are left unwired.** ESPHome's `mcp2515` takes only `cs_pin` and polls over SPI, with no interrupt pin in its schema. This frees 4 GPIO compared with #3's count of 11 CAN pins.
- **Four dedicated relay GPIOs, no I2C expander.** One GPIO per rectifier drives a MOSFET gate and then the contactor coil. GPIO low or an ESP that is off means every gate is low and every contactor open. The MOSFET stage is hardware outside the ESP.
- **One YAML and one substitutions header.** The deployer sets the board and the 12 pin variables, and everything below is target-agnostic. A deployer with fewer rectifiers instantiates fewer rectifier blocks. The unused variables stay unreferenced.
- WROOM gets a commented reference example. S3 with 4 buses needs MCP2515. C3 gets a reduced slot count with the same contract shape.

## Rejected alternatives

- **Wiring INT for interrupt-driven receive.** It would need a custom RX component, which ADR-0002 ruled out.
- **A GPIO expander for the contactors.** An expander adds a hang failure mode on the safety path, and GPIO headroom is ample.
- **Concrete pin maps per target.** Honours the out-of-scope PCB boundary. Extra per-target templates are generated later as boards arrive.
- **`packages/` or `includes/` before a second real board forces it.**

## Consequences

- The budget is 12 GPIO, comfortably under WROOM's capacity.
- The contract covers the MCP2515 profile only. The native-TWAI profile needs TX/RX pins that the contract does not name (spec Q-11).
- The #9 WROOM example puts the LED on GPIO 2, which #3 and #9 list as a boot-strapping pin to avoid. The #4 example `relay: GPIO12` is also a strapping pin (spec Q-10).
- The status LED pin is reserved but its behaviour is parked until fault codes are captured (#14).
