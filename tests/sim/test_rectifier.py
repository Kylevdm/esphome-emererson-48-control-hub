from unittest import TestCase

from tools.r48_sim import Clock, Frame, Profile, Rectifier, TimedFrame
from tools.r48_sim.codec import (
    Command, Control, Pid, Query, Register, Reply, RestartAfterOvervoltage, Setpoint,
    WalkIn, current_amps, decode_telemetry, encode_command, wire_current,
)
from tools.r48_sim.electrical import Battery, Output, ResistiveLoad


def send(rectifier: Rectifier, command: Command) -> list[Frame]:
    return rectifier.receive(encode_command(command, rectifier.profile))


class RectifierTest(TestCase):
    def test_independent_expiry_at_three_deadlines(self) -> None:
        r = Rectifier(Clock())
        send(r, Setpoint(Register.LIVE_VOLTAGE, 52.0))
        r.advance(1000)
        send(r, Setpoint(Register.LIVE_CURRENT, wire_current(30.0)))
        r.advance(1000)
        send(r, Setpoint(Register.AC_LIMIT, 5.0))
        now = 2000
        for ms in (29999, 30000, 30001, 30999, 31000, 31001, 31999, 32000, 32001):
            with self.subTest(ms=ms):
                r.advance(ms - now)
                now = ms
                self.assertEqual(r.output.voltage, 52.0 if ms < 30000 else 54.0)
                self.assertAlmostEqual(current_amps(r.current_limit_fraction),
                                       30.0 if ms < 31000 else 62.5, places=5)
                self.assertEqual(r.ac_input_limit, 5.0 if ms < 32000 else None)
        self.assertEqual(r.permanent_writes, 0)

    def test_refresh_only_replaces_its_own_timer(self) -> None:
        r = Rectifier(Clock())
        send(r, Setpoint(Register.LIVE_VOLTAGE, 52.0))
        send(r, Setpoint(Register.LIVE_CURRENT, wire_current(30.0)))
        send(r, Setpoint(Register.AC_LIMIT, 5.0))
        r.advance(15000)
        send(r, Setpoint(Register.LIVE_VOLTAGE, 55.0))
        r.advance(15000)
        self.assertEqual(r.voltage_setpoint, 55.0)
        self.assertEqual(current_amps(r.current_limit_fraction), 62.5)
        self.assertIsNone(r.ac_input_limit)
        r.advance(15000)
        self.assertEqual(r.voltage_setpoint, 54.0)
        self.assertEqual(r.permanent_writes, 0)

    def test_nonexpiry_ac_choice_still_resets_on_ac_cycle(self) -> None:
        r = Rectifier(Clock(), Profile(ac_limit_expires=False))
        send(r, Setpoint(Register.AC_LIMIT, 5.0))
        r.advance(60000)
        self.assertEqual(r.ac_input_limit, 5.0)
        r.set_ac(False)
        r.set_ac(True)
        self.assertIsNone(r.ac_input_limit)

    def test_failsafe_writes_survive_physical_ac_cycle(self) -> None:
        r = Rectifier(Clock())
        send(r, Setpoint(Register.LIVE_VOLTAGE, 56.0))
        send(r, Setpoint(Register.FAILSAFE_VOLTAGE, 53.0))
        send(r, Setpoint(Register.FAILSAFE_CURRENT, wire_current(25.0)))
        send(r, Setpoint(Register.LIVE_CURRENT, wire_current(30.0)))
        send(r, Setpoint(Register.AC_LIMIT, 5.0))
        send(r, WalkIn(True))
        send(r, RestartAfterOvervoltage(0x9A))
        send(r, Control(True, True, True, True))
        self.assertEqual(r.voltage_setpoint, 56.0)
        self.assertEqual(r.restart_state, 0x9A)
        r.set_ac(False)
        self.assertFalse(r.powered)
        self.assertEqual(r.output, Output(0.0, 0.0))
        self.assertEqual(r.advance(26000), [])
        self.assertEqual(send(r, Query(Pid.VOLTAGE)), [])
        r.set_ac(True)
        self.assertEqual(r.control, Control())
        self.assertEqual(r.walk_in, WalkIn(False))
        self.assertIsNone(r.restart_state)
        self.assertIsNone(r.ac_input_limit)
        self.assertEqual(r.output.voltage, 53.0)
        self.assertAlmostEqual(current_amps(r.current_limit_fraction), 25.0, places=5)
        self.assertEqual(r.permanent_writes, 2)
        self.assertEqual(r.advance(2999), [])
        self.assertEqual([x.ms for x in r.advance(1)], [29000])

    def test_complete_control_flags_and_can_ac_off(self) -> None:
        r = Rectifier(Clock())
        send(r, Control(True, True, True, True))
        self.assertEqual(r.control, Control(True, True, True, True))
        self.assertEqual(r.output.voltage, 0.0)
        self.assertEqual(send(r, Query(Pid.AC_VOLTAGE)), [Frame(0x060F8003, bytes.fromhex("01F0000500000000"))])
        send(r, Control(identify=True))
        self.assertEqual(r.control, Control(identify=True))
        self.assertEqual(r.output.voltage, 54.0)

    def test_walk_in_linear_ramp_and_restart_byte_only(self) -> None:
        r = Rectifier(Clock(), Profile(walk_in_ms=4000))
        send(r, Control(dc_off=True))
        send(r, WalkIn(True))
        send(r, Setpoint(Register.LIVE_VOLTAGE, 52.0))
        r.advance(1000)
        self.assertEqual(r.output.voltage, 0.0)
        send(r, Control())
        for value in (0.0, 13.0, 26.0, 39.0, 52.0, 52.0):
            self.assertEqual(r.output.voltage, value)
            r.advance(1000)
        send(r, RestartAfterOvervoltage(0xF1))
        self.assertEqual(r.restart_state, 0xF1)
        self.assertEqual(r.output.voltage, 52.0)
        send(r, WalkIn(True))
        self.assertEqual(r.output.voltage, 0.0)
        r.advance(2000)
        self.assertEqual(r.output.voltage, 26.0)
        send(r, WalkIn(False))
        self.assertEqual(r.output.voltage, 52.0)

    def test_invalid_requests_are_logged_not_applied_or_clamped(self) -> None:
        r = Rectifier(Clock(11))
        cases = [
            (Frame(0x0607FF83, b"\x03"), "wrong command length"),
            (Frame(0x06080783, bytes.fromhex("00 F0 00 80 00 00 00 00")), "invalid control payload"),
            (Frame(0x0707FF83, b""), "SYNC behavior unspecified"),
            (encode_command(Setpoint(Register.FAILSAFE_VOLTAGE, 58.6)), "voltage outside protocol range"),
            (encode_command(Setpoint(Register.LIVE_VOLTAGE, 40.9)), "voltage outside protocol range"),
            (encode_command(Setpoint(Register.FAILSAFE_CURRENT, 1.22)), "DC current limit outside protocol range"),
            (encode_command(Setpoint(Register.LIVE_CURRENT, 0.09)), "DC current limit outside protocol range"),
            (encode_command(Setpoint(Register.LIVE_VOLTAGE, float("nan"))), "non-finite setpoint"),
            (encode_command(Setpoint(Register.AC_LIMIT, -1.0)), "negative AC input current limit (simulator rule)"),
            (Frame(0x0607FF83, bytes.fromhex("03 F0 81 32 00 00 00 40")), "invalid set prefix"),
        ]
        for frame, reason in cases:
            with self.subTest(frame=frame):
                self.assertEqual(r.receive(frame), [])
                self.assertEqual((r.ignored[-1].ms, r.ignored[-1].frame, r.ignored[-1].reason),
                                 (11, frame, reason))
        self.assertEqual(len(r.ignored), len(cases))
        self.assertEqual(r.output.voltage, 54.0)
        self.assertEqual(r.permanent_writes, 0)
        self.assertEqual(r.walk_in, WalkIn(False))
        send(r, Setpoint(Register.LIVE_VOLTAGE, 58.5))
        self.assertEqual(r.voltage_setpoint, 58.5)  # protocol range, not hub hard ceiling
        send(r, Setpoint(Register.LIVE_VOLTAGE, 41.0))
        self.assertEqual(r.voltage_setpoint, 41.0)

    def test_excluded_ids_commands_and_extended_pids_are_ignored(self) -> None:
        r = Rectifier(Clock())
        for can_id in (0x108180FE, 0x108040FE):
            frame = Frame(can_id, bytes.fromhex("03 F0 00 24 00 00 40 42"))
            self.assertEqual(r.receive(frame), [])
            self.assertEqual(r.ignored[-1].reason, "unknown ID")
        for cmd in (0x02, 0x05, 0x06, 0xFF):
            frame = Frame(0x0607FF83, bytes((3, 0xF0, 0, cmd)) + bytes(4))
            self.assertEqual(r.receive(frame), [])
            self.assertEqual(r.ignored[-1].reason, f"unknown command 0x{cmd:02X}")
        for pid in range(0x17, 0x23):
            frame = Frame(0x06000783, bytes((1, 0xF0, 0, pid)) + bytes(4))
            self.assertEqual(r.receive(frame), [])
            self.assertEqual(r.ignored[-1].reason, f"unknown pid 0x{pid:02X}")
        self.assertEqual(r.permanent_writes, 0)

    def test_disputed_low_current_endpoint(self) -> None:
        amps = Rectifier(Clock())
        percent = Rectifier(Clock(), Profile(current_range="percent"))
        for r in (amps, percent):
            send(r, Setpoint(Register.LIVE_CURRENT, 0.10))
        self.assertEqual(len(amps.ignored), 1)
        self.assertEqual(len(percent.ignored), 0)
        self.assertAlmostEqual(percent.current_limit_fraction, 0.10)
        send(amps, Setpoint(Register.LIVE_CURRENT, wire_current(5.5)))
        self.assertEqual(len(amps.ignored), 1)
        self.assertAlmostEqual(current_amps(amps.current_limit_fraction), 5.5, places=5)

    def test_electrical_modes_and_path_b_field_overflow(self) -> None:
        r = Rectifier(Clock(), load=ResistiveLoad(1.0))
        self.assertEqual(r.output, Output(54.0, 54.0))
        with self.assertRaisesRegex(ValueError, "outside path B field width"):
            r.advance(3000)  # never silently dropped: that would imitate comms loss
        reply, = send(r, Query(Pid.CURRENT))
        self.assertEqual(decode_telemetry(reply), Reply(Pid.CURRENT, 54.0))
        send(r, Setpoint(Register.LIVE_CURRENT, wire_current(10.0)))
        self.assertAlmostEqual(r.output.current, 10.0, places=5)
        self.assertAlmostEqual(r.output.voltage, 10.0, places=5)
        self.assertEqual(len(r.advance(3000)), 1)
        double = Rectifier(Clock(), Profile(current_scale="double"), ResistiveLoad(1.0))
        self.assertEqual(len(double.advance(3000)), 1)
        r.load = ResistiveLoad(12.0)
        self.assertEqual(r.output, Output(54.0, 4.5))

    def test_battery_contactor_and_no_reverse_current(self) -> None:
        r = Rectifier(Clock(), load=Battery(50.0, 0.25))
        self.assertEqual(r.output, Output(54.0, 0.0))
        r.contactor_closed = True
        self.assertEqual(r.output, Output(54.0, 16.0))
        send(r, Setpoint(Register.LIVE_CURRENT, wire_current(10.0)))
        self.assertAlmostEqual(r.output.current, 10.0, places=5)
        self.assertAlmostEqual(r.output.voltage, 52.5, places=5)
        send(r, Setpoint(Register.LIVE_VOLTAGE, 48.0))
        self.assertEqual(r.output, Output(50.0, 0.0))
        send(r, Control(dc_off=True))
        self.assertEqual(r.output, Output(50.0, 0.0))
        r.set_ac(False)
        self.assertEqual(r.output, Output(50.0, 0.0))
        r.contactor_closed = False
        self.assertEqual(r.output, Output(0.0, 0.0))

    def test_injected_clock_cadence_and_expiry_order(self) -> None:
        profile = Profile(broadcast_period_ms=5, volatile_expiry_ms=10)
        r = Rectifier(Clock(80), profile)
        send(r, Setpoint(Register.LIVE_VOLTAGE, 48.0))
        self.assertEqual(r.advance(0), [])
        self.assertEqual(r.advance(15), [
            TimedFrame(85, Frame(0x0707F803, bytes.fromhex("12 C0 00 00 19 DC 00 00"))),
            TimedFrame(90, Frame(0x0707F803, bytes.fromhex("12 D8 00 00 19 DC 00 00"))),
            TimedFrame(95, Frame(0x0707F803, bytes.fromhex("12 D8 00 00 19 DC 00 00"))),
        ])
        self.assertEqual(r.clock.now_ms, 95)
        with self.assertRaises(ValueError):
            r.advance(-1)
        self.assertEqual(r.clock.now_ms, 95)
