import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from net_pad_client import PadState, pack_packet


class NetPadClientTests(unittest.TestCase):
    def test_packet_matches_cpp_wire_layout(self):
        data = pack_packet(7, 0x0123456789ABCDEF, PadState(0x1000, 128, 0, -2))
        self.assertEqual(len(data), 32)
        self.assertEqual(data[:8], b"EDFP\x01\x01\x00\x00")
        self.assertEqual(struct.unpack_from("<I", data, 8)[0], 7)
        self.assertEqual(struct.unpack_from("<Q", data, 12)[0], 0x0123456789ABCDEF)
        self.assertEqual(struct.unpack_from("<HBBhhhh", data, 20),
                         (0x1000, 128, 0, -2, 0, 0, 0))


if __name__ == "__main__":
    unittest.main()
