from struct import pack
from unittest import TestCase

from tools.r48_sim import Clock, Frame, Profile, Rectifier
from tools.r48_sim.codec import Control, Register, Setpoint, WalkIn, decode_command, encode_command


class EdgeTest(TestCase):
    def test_current_endpoints_in_binary32_arithmetic(self) -> None:
        # 5.5 A -> 0x3DDA122F when A/62.5*121/100 is rounded to binary32 at each step
        for profile, raw, accepted in [
            (Profile(), 0x3DDA122F, True), (Profile(), 0x3DDA1230, True),
            (Profile(), 0x3F9AE148, True), (Profile(), 0x3DD00000, False),
            (Profile(), 0x3F9B2000, False),
            (Profile(current_range="percent"), 0x3DCCCCCC, True),
            (Profile(current_range="percent"), 0x3DCAC083, False),
        ]:
            with self.subTest(raw=hex(raw), profile=profile.current_range):
                r = Rectifier(Clock(), profile)
                r.receive(Frame(0x0607FF83, b"\x03\xf0\x00\x22" + pack("<I", raw)))
                self.assertEqual(len(r.ignored), 0 if accepted else 1)

    def test_each_bad_header_byte_is_refused(self) -> None:
        for can_id, payload in [
            (0x06080783, "01 F0 01 80 00 00 00 00"), (0x06080783, "00 F1 01 80 00 00 00 00"),
            (0x06080783, "00 F0 01 00 00 00 00 00"), (0x06080783, "00 F0 01 80 00 00 00 01"),
            (0x06080783, "00 F0 21 80 00 00 00 00"),
            (0x06000783, "03 F0 00 01 00 00 00 00"), (0x06000783, "01 F0 00 01 00 00 00 01"),
            (0x0607FF83, "01 F0 00 21 00 00 58 42"), (0x0607FF83, "03 F0 00 32 01 00 00 00"),
            (0x0607FF83, "03 F0 00 32 00 02 00 00"), (0x0607FF83, "03 F0 00 39 00 01 00 01"),
        ]:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                decode_command(Frame(can_id, bytes.fromhex(payload)))

    def test_ramp_edges_and_forced_voltage_need_dc_on(self) -> None:
        r = Rectifier(Clock())
        for command in (WalkIn(True), Control(identify=True)):
            r.receive(encode_command(command))
        r.advance(3000)
        self.assertEqual(r.output.voltage, 27.0)
        r.receive(encode_command(Control()))  # DC stays on: no restart
        self.assertEqual(r.output.voltage, 27.0)
        r.force_output_voltage(58.0)
        self.assertEqual(r.output.voltage, 58.0)
        r.receive(encode_command(Control(dc_off=True)))
        self.assertEqual(r.output.voltage, 0.0)
        r.set_ac(False)
        self.assertEqual(r.output.voltage, 0.0)

    def test_infinite_ac_limit_is_ignored(self) -> None:
        r = Rectifier(Clock())
        r.receive(encode_command(Setpoint(Register.AC_LIMIT, float("inf"))))
        self.assertIsNone(r.ac_input_limit)
        self.assertEqual(r.ignored[-1].reason, "non-finite setpoint")
