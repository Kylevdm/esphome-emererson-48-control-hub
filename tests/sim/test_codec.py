from dataclasses import FrozenInstanceError, replace
from unittest import TestCase

from tools.r48_sim.codec import (
    Control, Frame, Pid, Query, Register, Reply, RestartAfterOvervoltage, Setpoint,
    Status, Sync, WalkIn, decode_command, decode_telemetry, encode_command, encode_telemetry,
)
from tools.r48_sim.profile import DEFAULT, Profile


class CodecTest(TestCase):
    def test_frame_validation_and_immutability(self) -> None:
        frame = Frame(0x1FFFFFFF, b"")
        self.assertEqual(frame.data, b"")
        with self.assertRaises(FrozenInstanceError):
            setattr(frame, "id", 0)
        for can_id, data in [(-1, b""), (1 << 29, b""), (True, b""),
                             (0, bytes(9)), (0, bytearray(3))]:
            with self.subTest(can_id=can_id, data=data), self.assertRaises(ValueError):
                Frame(can_id, data)

    def test_literal_voltage_commands_both_byte_orders(self) -> None:
        command = Setpoint(Register.LIVE_VOLTAGE, 54.0)
        for order, payload in [("little", "03 F0 00 21 00 00 58 42"),
                               ("big", "03 F0 00 21 42 58 00 00")]:
            profile = Profile(command_byte_order=order)
            frame = Frame(0x0607FF83, bytes.fromhex(payload))
            with self.subTest(order=order):
                self.assertEqual(encode_command(command, profile), frame)
                self.assertEqual(decode_command(frame, profile), command)

    def test_all_other_registers(self) -> None:
        for code, register, value, suffix in [
            (0x24, Register.FAILSAFE_VOLTAGE, 48.0, "00 00 40 42"),
            (0x22, Register.LIVE_CURRENT, 0.5, "00 00 00 3F"),
            (0x19, Register.FAILSAFE_CURRENT, 1.0, "00 00 80 3F"),
            (0x1A, Register.AC_LIMIT, 5.0, "00 00 A0 40"),
        ]:
            with self.subTest(code=code):
                frame = Frame(0x0607FF83, bytes.fromhex(f"03 F0 00 {code:02X} {suffix}"))
                command = Setpoint(register, value)
                self.assertEqual(encode_command(command), frame)
                self.assertEqual(decode_command(frame), command)

    def test_each_control_bit(self) -> None:
        for flags, control in [
            (0x01, Control()), (0x81, Control(dc_off=True)), (0x11, Control(fan_full=True)),
            (0x09, Control(identify=True)), (0x05, Control(ac_off=True)),
            (0x9D, Control(True, True, True, True)),
        ]:
            with self.subTest(flags=flags):
                frame = Frame(0x06080783, bytes((0, 0xF0, flags, 0x80, 0, 0, 0, 0)))
                self.assertEqual(encode_command(control), frame)
                self.assertEqual(decode_command(frame), control)

    def test_all_query_pids(self) -> None:
        for raw, pid in enumerate((Pid.VOLTAGE, Pid.CURRENT, Pid.CURRENT_LIMIT,
                                   Pid.TEMPERATURE, Pid.AC_VOLTAGE), 1):
            with self.subTest(pid=pid):
                frame = Frame(0x06000783, bytes.fromhex(f"01 F0 00 {raw:02X} 00 00 00 00"))
                self.assertEqual(encode_command(Query(pid)), frame)
                self.assertEqual(decode_command(frame), Query(pid))

    def test_reply_ids_and_float_byte_orders(self) -> None:
        for reply_id in (0x060F8003, 0x060F8007):
            for order, suffix in [("big", "42 40 00 00"), ("little", "00 00 40 42")]:
                with self.subTest(reply_id=reply_id, order=order):
                    profile = Profile(reply_id=reply_id, reply_byte_order=order)
                    frame = Frame(reply_id, bytes.fromhex(f"01 F0 00 01 {suffix}"))
                    reply = Reply(Pid.VOLTAGE, 48.0)
                    self.assertEqual(encode_telemetry(reply, profile), frame)
                    self.assertEqual(decode_telemetry(frame, profile), reply)

    def test_literal_path_b_voltages_and_scales(self) -> None:
        for raw, volts in [("C0 00", 48.0), ("A8 00", 42.0), ("E8 00", 58.0)]:
            with self.subTest(raw=raw):
                frame = Frame(0x0707F803, bytes.fromhex(f"12 {raw} 10 19 DC 01 00"))
                self.assertEqual(decode_telemetry(frame), Status(0x12, volts, 0.064, 0x10))
                alternate = Profile(voltage_divisor=1022, current_scale="double")
                self.assertEqual(decode_telemetry(frame, alternate),
                                 Status(0x12, volts * 1024 / 1022, 0.512, 0x10))
        self.assertEqual(encode_telemetry(Status(0x12, 48.0, 4.0)).data.hex(), "12c0000019dc3e80")
        self.assertEqual(encode_telemetry(Status(0x12, 48.0, 4.0), alternate).data.hex(),
                         "12bfa00019dc07d0")

    def test_path_b_all_known_types_and_opaque_fields(self) -> None:
        for kind in (0x01, 0x02, 0x03, 0x04, 0x11, 0x12):
            with self.subTest(kind=kind):
                status = Status(kind, 48.0, 0.0, 0x91, 0x0102)
                frame = Frame(0x0707F803, bytes((kind, 0xC0, 0, 0x91, 1, 2, 0, 0)))
                self.assertEqual(decode_telemetry(frame), status)
                self.assertEqual(encode_telemetry(status), frame)

    def test_walk_in_restart_and_opaque_sync(self) -> None:
        for command, payload in [
            (WalkIn(False), "03 F0 00 32 00 00 00 00"),
            (WalkIn(True), "03 F0 00 32 00 01 00 00"),
            (RestartAfterOvervoltage(0xA5), "03 F0 00 39 00 A5 00 00"),
        ]:
            with self.subTest(command=command):
                frame = Frame(0x0607FF83, bytes.fromhex(payload))
                self.assertEqual(encode_command(command), frame)
                self.assertEqual(decode_command(frame), command)
        for can_id in (0x0707FF83, 0x0717FF83):
            sync = Sync(can_id, b"\x05")
            self.assertEqual(encode_command(sync), Frame(can_id, b"\x05"))
            self.assertEqual(decode_command(Frame(can_id, b"\x05")), sync)

    def test_profile_validation_and_immutability(self) -> None:
        with self.assertRaises(FrozenInstanceError):
            setattr(DEFAULT, "reply_id", 0)
        for field, value in [
            ("voltage_divisor", 0), ("voltage_divisor", 1024.0), ("current_scale", "bad"),
            ("command_byte_order", "native"), ("reply_byte_order", "native"),
            ("broadcast_unprompted", 1), ("broadcast_period_ms", -1),
            ("volatile_expiry_ms", 0), ("reply_id", 0), ("ac_limit_expires", None),
            ("current_range", "bad"), ("walk_in_ms", 2.5),
        ]:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                replace(DEFAULT, **{field: value})
