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


def build_org(src, tmp, defs=()):
    """A lab program that carries its own .org (the drive-side ones): (bytes, start, labels). defs: ca65
    symbols to define (-D)."""
    import re
    obj, bin_, lbl = (os.path.join(tmp, "y." + e) for e in ("o", "bin", "lbl"))
    cfg = os.path.join(tmp, "y.cfg")
    with open(cfg, "w") as f:
        f.write("MEMORY { M: start=$0000, size=$10000, file=%O; }\nSEGMENTS { CODE: load=M, type=ro; }\n")
    gen_tabs.write_rd(os.path.join(tmp, "rdtabs.inc"))
    gen_tabs.write_rdgen(os.path.join(tmp, "rdgen.inc"))
    subprocess.run(["ca65", "-g", "-I", tmp] + ["-D" + d for d in defs] + [src, "-o", obj], check=True)
    subprocess.run(["ld65", "-C", cfg, obj, "-o", bin_, "-Ln", lbl], check=True)
    labels = {}
    with open(lbl) as f:
        for ln in f:
            m = re.match(r"al ([0-9A-F]{6}) \.(\S+)", ln)
            if m:
                labels[m.group(2)] = int(m.group(1), 16)
    with open(bin_, "rb") as f:
        return f.read(), labels["start"], labels


class Drive:
    """A crude 1541 read/write head for py65: a byte-ready every cpb cycles sets V; the read stream is
    a sync, the header and then $55s, repeating each revolution (no byte-ready during a sync); in write mode (DDRA $FF) each byte-ready moves the
    latch (the last value stored at $1C01) into the shifter, which is what goes to the disk. Accesses
    are timed at the end of their instruction (the last cycle, where 6502 abs reads and writes are)."""
    def __init__(self, hdr, cpb, phase=7):
        self.stream = [(0xff, True)] * 5 + [(b, False) for b in hdr] + [(0x55, False)] * 385
        self.cpb, self.phase = cpb, phase
        self.latch, self.ddra, self.disk, self.stores = 0xff, 0, [], []

    def index(self, t):
        return (t + self.phase) // self.cpb

    def cur(self, t):
        return self.stream[self.index(t) % len(self.stream)]     # one "revolution", repeating


@unittest.skipUnless(MPU and shutil.which("ca65") and shutil.which("ld65"), "needs py65 and cc65")
class Writer(unittest.TestCase):
    """wr2.s against the model drive: the bytes that reach the disk, and where each store lands
    between two byte-readies (the margin the open-loop body keeps), in every zone."""
    def test_wr2_every_zone(self):
        import random
        from py65.memory import ObservableMemory
        with tempfile.TemporaryDirectory() as tmp:
            code, org, lbl = build_org(os.path.join(LAB, "wr2.s"), tmp)
        data = bytes(random.Random(3).randrange(256) for _ in range(256))
        for track in (1, 17, 18, 24, 25, 30, 31, 35, 36, 40, 41):
            cpb = gcr.cycles_per_byte(track)
            hdr = gcr.header(track, gcr.sectors(track) - 1, 0x30, 0x41)
            spread = []
            for phase in range(cpb):
                d = Drive(hdr, cpb, phase)
                mem = ObservableMemory()
                m = MPU(memory=mem)
                now = [0]

                def rd(a):
                    t = now[0]
                    if a == 0x1c00:
                        return 0x04 | (0 if d.cur(t)[1] else 0x80)
                    if a == 0x1c01:
                        return d.cur(t)[0]
                    return m.memory[a] if False else 0

                def wr(a, v):
                    if a == 0x1c01:
                        d.latch = v
                        d.stores.append(now[0])
                    elif a == 0x1c03:
                        d.ddra = v
                mem.subscribe_to_read([0x1c00, 0x1c01, 0x1c03, 0x1c0c], rd)
                mem.subscribe_to_write([0x1c00, 0x1c01, 0x1c03, 0x1c0c], wr)
                for i, b in enumerate(code):
                    mem[org + i] = b
                for a, bs in gen_tabs.wr2_image(data, hdr, cpb, lbl).items():
                    for i, b in enumerate(bs):
                        mem[a + i] = b
                m.pc = org
                last = d.index(0)
                while mem[lbl["done"]] == 0 and m.processorCycles < 200_000:
                    t0 = m.processorCycles
                    now[0] = t0 + 4
                    m.step()
                    for i in range(last + 1, d.index(m.processorCycles) + 1):
                        if d.ddra == 0xff or not d.stream[i % len(d.stream)][1]:
                            m.p |= 0x40          # byte-ready: V (none while a sync passes the head)
                        if d.ddra == 0xff:
                            d.disk.append(d.latch)
                    last = d.index(m.processorCycles)
                self.assertTrue(mem[lbl["done"]], "track %d phase %d: wr2 did not finish" % (track, phase))
                disk = bytes(d.disk)
                blk = gcr.datablock(data)
                at = disk.find(blk)
                self.assertGreaterEqual(at, 5, "track %d phase %d: block not on disk: %s" % (track, phase, disk.hex()))
                self.assertEqual(disk[:at], b"\xff" * at)
                self.assertTrue(disk[at + 325:].startswith(b"\x55"), disk[at + 325:].hex())
                offs = [(t + d.phase) % cpb for t in d.stores]
                spread += offs[at:]
            print("wr2 track %2d (%d cycles/byte): every phase lands, store offsets %d..%d after byte-ready" %
                  (track, cpb, min(spread), max(spread)), file=sys.stderr)
        print("wr2: %d code bytes" % len(code), file=sys.stderr)


V_WRITERS = {0x69, 0x65, 0x75, 0x6d, 0x7d, 0x79, 0x61, 0x71, 0xe9, 0xe5, 0xf5, 0xed, 0xfd, 0xf9, 0xe1, 0xf1,
             0xb8, 0x24, 0x2c, 0x28, 0x40}


def step(m, mem):
    """One instruction, with LAX abs ($AF) and SBX imm ($CB) added (py65 has no illegal opcodes)."""
    if mem[m.pc] == 0xcb:
        r = (m.a & m.x) - mem[m.pc + 1]
        m.x = r & 255
        m.p = (m.p & ~0x83) | (r & 0x80) | (0 if r & 255 else 0x02) | (0 if r < 0 else 0x01)
        m.pc += 2
        m.processorCycles += 2
    elif mem[m.pc] == 0xaf:
        a = mem[m.pc + 1] | mem[m.pc + 2] << 8
        v = mem[a]
        m.a = m.x = v
        m.p = (m.p & ~0x82) | (v & 0x80) | (0 if v else 0x02)
        m.pc += 3
        m.processorCycles += 4
    else:
        m.step()


@unittest.skipUnless(MPU and shutil.which("ca65") and shutil.which("ld65"), "needs py65 and cc65")
class Reader(unittest.TestCase):
    """rd.s against a model read head: a stream of syncs, headers and data blocks with a byte-ready
    every cpb * speed cycles (the disk's speed varies, the CPU's clock does not). A byte-ready that
    falls inside an instruction that writes V (ADC, CLV, BIT...) is counted as lost: the real CPU
    may lose it, so the reader must never be there when one comes."""
    def run_one(self, code, org, lbl, img, track, speed, phase, data):
        from py65.memory import ObservableMemory
        cpb = gcr.cycles_per_byte(track)
        hdr = gcr.header(track, 3, 0x30, 0x41)
        other = gcr.header(track, 2, 0x30, 0x41)
        junk = bytes((i * 7 + 1) & 255 for i in range(256))
        sync = [(0xff, True)] * 5
        stream = []
        for h, d in ((other, junk), (hdr, data)):
            stream += sync + [(b, False) for b in h] + [(0x55, False)] * 9
            stream += sync + [(b, False) for b in gcr.datablock(d)] + [(0x55, False)] * 12
        period = cpb * speed

        def index(t):
            return int((t + phase) // period)
        mem = ObservableMemory()
        m = MPU(memory=mem)
        now = [0]

        def rd(a):
            cur = stream[index(now[0]) % len(stream)]
            if a == 0x1c00:
                return 0x04 | (0 if cur[1] else 0x80)
            return cur[0]
        mem.subscribe_to_read([0x1c00, 0x1c01], rd)
        mem.subscribe_to_write([0x1c00, 0x1c01, 0x1c03, 0x1c0c], lambda a, v: None)
        for a, bs in img.items():
            for i, b in enumerate(bs):
                mem[a + i] = b
        for i, b in enumerate(code):
            mem[org + i] = b
        for i, b in enumerate(hdr[::-1]):
            mem[lbl["hdr"] + i] = b
        m.pc = org
        last, lost = index(0), 0
        while mem[lbl["done"]] == 0 and m.processorCycles < 400_000:
            pc, op = m.pc, mem[m.pc]
            now[0] = m.processorCycles + 4
            step(m, mem)
            cur = index(m.processorCycles)
            for i in range(last + 1, cur + 1):
                if not stream[i % len(stream)][1]:
                    if op in V_WRITERS and lbl["loop"] <= pc < lbl["hdr"]:
                        lost += 1
                        self.lost_at = getattr(self, "lost_at", []) + [pc]
                    else:
                        m.p |= 0x40
            last = cur
        where = "track %d speed %.2f phase %d" % (track, speed, phase)
        self.assertTrue(mem[lbl["done"]], where + ": rd did not finish")
        frame = ([7] + list(data))[:256]
        got = [mem[(0x100 - i) & 0xff | 0x100] for i in range(256)]
        self.assertEqual(got, [gen_tabs.rd_perm(b) for b in frame], where)
        cs = 0
        for b in data:
            cs ^= b
        self.assertEqual(mem[lbl["d255"]], gen_tabs.rd_perm(data[255]), where)
        self.assertEqual(mem[lbl["ck"]], gen_tabs.rd_perm(cs), where)
        return lost

    def test_rd_every_zone(self):
        import random
        with tempfile.TemporaryDirectory() as tmp:
            code, org, lbl = build_org(os.path.join(LAB, "rd.s"), tmp)
        img = gen_tabs.rd_image()
        self.assertLessEqual(org + len(code), min(img), "rd.s overlaps its tables")
        rnd = random.Random(5)
        data = bytes(rnd.randrange(256) for _ in range(256))
        for track in (1, 17, 18, 24, 25, 30, 31, 35, 36, 40, 41):
            cpb = gcr.cycles_per_byte(track)
            n = 0
            for speed in (0.97, 0.985, 1.0, 1.015, 1.03):
                for phase in range(0, cpb, 3):
                    lost = self.run_one(code, org, lbl, img, track, speed, phase, data)
                    self.assertEqual(lost, 0, "track %d speed %.3f phase %d: %d byte-ready lost to a V write"
                                     % (track, speed, phase, lost))
                    n += 1
            print("rd track %2d (%d cycles/byte): %d runs (speed 0.97..1.03, every 3rd phase) decode exactly"
                  % (track, cpb, n), file=sys.stderr)
        print("rd: %d code bytes, tables %d bytes at $%04x" % (len(code), len(next(iter(img.values()))), min(img)),
              file=sys.stderr)


@unittest.skipUnless(MPU and shutil.which("ca65") and shutil.which("ld65"), "needs py65 and cc65")
class TableGen(unittest.TestCase):
    """gen.s builds wr2's tables on the drive: what a decode/encode switch costs."""
    def test_gen_matches_host_tables(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, org, lbl = build_org(os.path.join(LAB, "gen.s"), tmp)
        m = MPU()
        for i, b in enumerate(code):
            m.memory[org + i] = b
        self.assertEqual(bytes(code[lbl["GTH"] - org:lbl["upload"] - org]), bytes(gcr.NIB))
        code = code[:lbl["upload"] - org]       # what goes over the link
        m.pc = org
        while m.memory[0x0750] == 0 and m.processorCycles < 100_000:
            m.step()
        for a, t in gen_tabs.six_tables().items():
            self.assertEqual(bytes(m.memory[a:a + 256]), bytes(t), "table at $%04x" % a)
        print("gen: %d cycles, %d bytes uploaded (NIB included)" % (m.processorCycles, len(code)), file=sys.stderr)

    def test_gen_rd_matches_host_tables(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, org, lbl = build_org(os.path.join(LAB, "gen_rd.s"), tmp)
        jobs, hblk = gen_tabs.rd_gen()
        m = MPU()
        for a in range(0x10000):
            m.memory[a] = 0xa5                  # junk everywhere: holes must not matter, entries must
        for i, b in enumerate(code):
            m.memory[org + i] = b
        for i, b in enumerate(hblk):
            m.memory[gen_tabs.RD_GEN_H + i] = b
        for i, b in enumerate(jobs):
            m.memory[gen_tabs.RD_GEN_JOBS + i] = b
        m.pc = org
        while m.memory[lbl["gdone"]] == 0 and m.processorCycles < 200_000:
            m.step()
        self.assertEqual(m.pc, lbl["fin"] + 3, "gen_rd did not finish")
        mem, _ = gen_tabs.rd_layout()
        bad = [a for a, v in mem.items() if m.memory[a] != v]
        self.assertEqual(bad, [], "entries wrong")
        print("gen_rd: %d cycles, %d bytes uploaded (%d code, %d jobs, %d H) for %d table bytes"
              % (m.processorCycles, len(code) + len(jobs) + len(hblk), len(code), len(jobs), len(hblk), max(mem) - min(mem) + 1),
              file=sys.stderr)


if __name__ == "__main__":
    unittest.main()

