# 0008. Compile both API and MQTT; last write wins; safety in the domain logic

Status: accepted. Source: #8.

## Context

The hub may sit on a network with Home Assistant (native API), a plain MQTT broker, or both. Entities must not be duplicated per transport, and either transport can write the same setpoints.

## Decision

- **Both `api:` and `mqtt:` blocks are compiled into one binary.** Every entity is defined once and published to whichever transports are present.
- Both transports auto-discover natively: the ESPHome integration for the API; MQTT discovery topics plus LWT/availability for MQTT.
- **Last write wins. There is no transport priority and no arbitration layer.** Every write from either transport goes through the same domain logic. The clamp/reject guard (ADR-0004) and the interlock (ADR-0005) are the transport-agnostic protection. A bad MQTT publisher cannot push an unsafe value any more than a native client can.
- Credentials use standard ESPHome `secrets.yaml`: `api_encryption_key`, `mqtt_broker`, `mqtt_username`, `mqtt_password`, TLS flags if needed. They are wired through substitutions. `secrets.example.yaml` is committed. Real secrets never are.
- Every slice compiles and tests with either transport or both, and assumes neither.

## Rejected alternatives

- **A build-time choice of one transport.** The sources chose to compile both.
- **A priority or lock between the two control surfaces.** More code on a safety path for no extra protection.
- **A custom key scheme.**

## Consequences

- An MQTT broker must be provisioned even for API-only deployments, and both connections stay live with double discovery (accepted in #8).
- Until slice 9, development is API-only. The transport-agnostic entity shape is the rework guard (#10).
- Because the guard is domain logic, a write cannot be made safe by being routed through a particular transport. Never add a transport-specific safety check.
