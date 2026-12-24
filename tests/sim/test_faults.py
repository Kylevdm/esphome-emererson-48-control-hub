from unittest import TestCase

from tools.r48_sim import Clock, Frame, Profile, Rectifier, TimedFrame
from tools.r48_sim.codec import Pid, Query, Register, Setpoint, Status, decode_telemetry, encode_command
from tools.r48_sim.electrical import Battery

QUERY = encode_command(Query(Pid.VOLTAGE))


class FaultTest(TestCase):
    def test_silent_bus_still_applies_writes_and_expires(self) -> None:
        r = Rectifier(Clock())
        r.silent_bus = True
        r.receive(encode_command(Setpoint(Register.LIVE_VOLTAGE, 52.0)))
        self.assertEqual(r.output.voltage, 52.0)
        self.assertEqual(r.receive(QUERY), [])
        self.assertEqual(r.advance(30000), [])
        self.assertEqual(r.output.voltage, 54.0)
        r.silent_bus = False
        self.assertEqual([x.ms for x in r.advance(3000)], [33000])

    def test_hub_frames_lost_does_not_silence_telemetry(self) -> None:
        r = Rectifier(Clock())
        r.hub_frames_lost = True
        r.receive(encode_command(Setpoint(Register.FAILSAFE_VOLTAGE, 52.0)))
        self.assertEqual(r.receive(QUERY), [])
        self.assertEqual(r.output.voltage, 54.0)
        self.assertEqual(r.permanent_writes, 0)
        self.assertEqual([entry.reason for entry in r.ignored], ["hub frame lost"] * 2)
        self.assertEqual([x.ms for x in r.advance(3000)], [3000])
        r.hub_frames_lost = False
        self.assertEqual(len(r.receive(QUERY)), 1)

    def test_late_appearance_and_first_broadcast(self) -> None:
        r = Rectifier(Clock(), appearance_delay_ms=11000)
        self.assertEqual(r.advance(10000), [])
        self.assertEqual(r.receive(QUERY), [])
        self.assertEqual(r.ignored[-1].reason, "rectifier unpowered or not yet present")
        self.assertEqual(r.advance(1000), [])
        self.assertEqual(len(r.receive(QUERY)), 1)
        self.assertEqual([x.ms for x in r.advance(3000)], [14000])

    def test_voltage_fault_and_path_b_warning_only_when_injected(self) -> None:
        r = Rectifier(Clock(), load=Battery(54.0, 0.25))
        r.contactor_closed = True
        r.force_output_voltage(58.0)
        r.path_b_warning = True
        frames = r.advance(3000)
        self.assertEqual(frames, [
            TimedFrame(3000, Frame(0x0707F803, bytes.fromhex("12 E8 00 10 19 DC 00 00"))),
        ])
        status = decode_telemetry(frames[0].frame)
        assert isinstance(status, Status)
        self.assertTrue(status.undervoltage_or_overload)
        self.assertEqual(r.receive(QUERY), [Frame(0x060F8003, bytes.fromhex("01 F0 00 01 42 68 00 00"))])
        self.assertTrue(r.contactor_closed)  # no interlock decision
        r.path_b_warning = False
        r.force_output_voltage(None)
        self.assertEqual(r.advance(3000)[0].frame.data, bytes.fromhex("12 D8 00 00 19 DC 00 00"))

    def test_corruption_affects_one_delivered_frame(self) -> None:
        r = Rectifier(Clock())
        r.corrupt_next_frame()
        r.silent_bus = True
        self.assertEqual(r.advance(3000), [])
        self.assertEqual(r.receive(QUERY), [])
        r.silent_bus = False
        frames = r.advance(6000)
        self.assertEqual([len(x.frame.data) for x in frames], [7, 8])
        with self.assertRaisesRegex(ValueError, "wrong telemetry length"):
            decode_telemetry(frames[0].frame)
        r.corrupt_next_frame()
        self.assertEqual([len(r.receive(QUERY)[0].data) for _ in range(2)], [7, 8])

    def test_query_only_profile_no_path_b_even_after_query(self) -> None:
        r = Rectifier(Clock(), Profile(broadcast_unprompted=False, reply_id=0x060F8007))
        self.assertEqual(r.advance(60000), [])
        self.assertEqual(r.receive(QUERY), [Frame(0x060F8007, bytes.fromhex("01F0000142580000"))])
        self.assertEqual(r.advance(60000), [])
