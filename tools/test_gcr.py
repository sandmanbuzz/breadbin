import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gcr


class Gcr(unittest.TestCase):
    def test_known_header(self):
        # the first sector of track 18 on a disk with ID "A0" as the DOS writes it
        self.assertEqual(gcr.decode(gcr.header(18, 0, 0x41, 0x30)), bytes([8, 0x12 ^ 0x41 ^ 0x30, 0, 18, 0x30, 0x41, 15, 15]))

    def test_known_vector(self):
        # four zero bytes: nibble 0 is code 01010, so ten of them: 0101001010... = 52 94 A5 29 4A
        self.assertEqual(gcr.encode(bytes(4)), bytes([0x52, 0x94, 0xA5, 0x29, 0x4A]))

    def test_roundtrip(self):
        d = bytes(range(256))
        self.assertEqual(gcr.decode(gcr.encode(d)), d)

    def test_sizes(self):
        self.assertEqual(len(gcr.header(1, 0, 0, 0)), 10)
        blk = gcr.datablock(bytes(256))
        self.assertEqual(len(blk), 325)
        self.assertEqual(gcr.read_datablock(blk), (bytes(256), True))

    def test_bad_code(self):
        with self.assertRaises(ValueError):
            gcr.decode(b"\x00" * 5)

    def test_track_fits(self):
        for t in (1, 18, 25, 31):
            n = gcr.sectors(t)
            g = gcr.track_gcr(t, [bytes([s]) * 256 for s in range(n)], 0x41, 0x30)
            self.assertLessEqual(len(g), {26: 7692, 28: 7142, 30: 6666, 32: 6250}[gcr.cycles_per_byte(t)])


if __name__ == "__main__":
    unittest.main()
