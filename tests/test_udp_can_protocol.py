import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))

from udp_can_protocol import CanFrame, PACKET_SIZE, decode, encode  # noqa: E402


class UdpCanProtocolTest(unittest.TestCase):
    def test_classic_standard_frame_round_trip(self):
        frame = CanFrame(0x321, 3, 0, bytes((0x12, 0x34, 0x56)))
        packet = encode(frame)

        self.assertEqual(len(packet), PACKET_SIZE)
        self.assertEqual(decode(packet), frame)

    def test_extended_frame_flags_are_preserved(self):
        frame = CanFrame(0x1ABCDE, 8, 1, bytes(range(8)))
        self.assertEqual(decode(encode(frame)), frame)

    def test_rejects_non_fixed_packet_size(self):
        with self.assertRaises(ValueError):
            decode(bytes(PACKET_SIZE - 1))

    def test_rejects_can_fd_dlc(self):
        with self.assertRaises(ValueError):
            encode(CanFrame(0x123, 9, 0, bytes(9)))

    def test_rejects_data_length_mismatch(self):
        with self.assertRaises(ValueError):
            encode(CanFrame(0x123, 2, 0, b"\x01"))


if __name__ == "__main__":
    unittest.main()
