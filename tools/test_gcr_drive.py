"""Host test of the drive-side GCR code (experiments/gcr/*.s) under py65, against tools/gcr.py.
Skips without cc65 or py65. Prints the cycle counts (the lab's budget numbers)."""
import os, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
LAB = os.path.join(os.path.dirname(HERE), "experiments", "gcr")
sys.path.insert(0, LAB)
import gcr
import gen_tabs
try:
    from py65.devices.mpu6502 import MPU
except ImportError:
    MPU = None


def build(src, tmp):
    gen_tabs.write(os.path.join(tmp, "tabs.inc"))
    gen_tabs.write2(os.path.join(tmp, "tabs2.inc"))
    gen_tabs.write3(os.path.join(tmp, "tabs3.inc"))
    obj, bin_ = os.path.join(tmp, "x.o"), os.path.join(tmp, "x.bin")
    cfg = os.path.join(tmp, "x.cfg")
    with open(cfg, "w") as f:
        f.write("MEMORY { M: start=$0a00, size=$2000, file=%O; }\nSEGMENTS { CODE: load=M, type=ro, align=$100; }\n")
    subprocess.run(["ca65", "-I", tmp, src, "-o", obj], check=True)
    subprocess.run(["ld65", "-C", cfg, obj, "-o", bin_], check=True)
    with open(bin_, "rb") as f:
        return f.read()


def run(code, mem, entry=0x0a00, limit=2_000_000):
    m = MPU()
    for i, b in enumerate(code):
        m.memory[0xa00 + i] = b
    for a, b in mem.items():
        m.memory[a] = b
    m.memory[0x1ff] = 0x00           # return to $0100: RTS pops here
    m.memory[0x1fe] = 0xff
    m.sp = 0xfd
    m.pc = entry
    m.processorCycles = 0
    while m.pc != 0x0100 and m.processorCycles < limit:
        m.step()
    return m


@unittest.skipUnless(MPU and shutil.which("ca65") and shutil.which("ld65"), "needs py65 and cc65")
class Encoder(unittest.TestCase):
    def test_encode_matches_oracle(self):
        import random
        rnd = random.Random(1)
        with tempfile.TemporaryDirectory() as tmp:
            code = build(os.path.join(LAB, "enc.s"), tmp)
        for data in (bytes(256), bytes(range(256)), bytes(rnd.randrange(256) for _ in range(256))):
            cs = 0
            for b in data:
                cs ^= b
            frame = bytes([7]) + data + bytes([cs, 0, 0])
            m = run(code, {0x300 + i: b for i, b in enumerate(frame)})
            got = bytes(m.memory[0x600:0x600 + 325])
            self.assertEqual(got, gcr.datablock(data))
        print("encode: %d cycles, %d code bytes" % (m.processorCycles, len(code)), file=sys.stderr)

    def test_encode2_matches_oracle(self):
        self.stream("enc2.s")

    def test_encode3_matches_oracle(self):
        self.stream("enc3.s")

    def stream(self, name):
        import random
        rnd = random.Random(2)
        with tempfile.TemporaryDirectory() as tmp:
            code = build(os.path.join(LAB, name), tmp)
        for data in (bytes(256), bytes(range(256)), bytes(rnd.randrange(256) for _ in range(256))):
            cs = 0
            for b in data:
                cs ^= b
            frame = bytes([7]) + data + bytes([cs, 0, 0])
            m = run(code, {0x300 + i: b for i, b in enumerate(frame)})
            mem = m.memory
            out = bytearray()
            for g in range(65):
                y = 4 * g
                out += bytes(mem[0x600 + y:0x600 + y + 4]) + bytes([mem[0x800 + y]])
            self.assertEqual(bytes(out), gcr.datablock(data))
        print("%s: %d cycles, %d bytes with tables" % (name, m.processorCycles, len(code)), file=sys.stderr)


if __name__ == "__main__":
    unittest.main()

