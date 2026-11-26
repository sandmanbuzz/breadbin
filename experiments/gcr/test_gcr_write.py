"""Drive-side GCR lab (experiments/gcr): our code runs in VICE's 1541 (selected in the monitor with
`device 8:`), results are read back from the drive's RAM and, for writes, from the image. Lab tests,
kept out of the regression suite (tests/, the shards): run a class with
tools/ci/run.sh test-only T="experiments.gcr.test_gcr_write.Srv2"."""
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from vicetest import Vice  # noqa: E402
import gcr  # noqa: E402

IMAGE = os.path.join(ROOT, "build", "breadbin.d64")
LAB = os.path.join(ROOT, "experiments", "gcr")
PROMPT = re.compile(r"\((?:C|8):\$[0-9a-f]{4}\) $")


def assemble(name):
    """ca65 + ld65 a lab program that carries its own .org; returns (bytes, labels)."""
    with tempfile.TemporaryDirectory() as tmp:
        cfg = os.path.join(tmp, "x.cfg")
        with open(cfg, "w") as f:
            f.write("MEMORY { M: start=$0300, size=$0500, file=%O; }\nSEGMENTS { CODE: load=M, type=ro; }\n")
        subprocess.run(["ca65", "-I", tmp, os.path.join(LAB, name), "-o", os.path.join(tmp, "x.o")], check=True)
        subprocess.run(["ld65", "-C", cfg, os.path.join(tmp, "x.o"), "-o", os.path.join(tmp, "x.bin"),
                        "-Ln", os.path.join(tmp, "x.lbl")], check=True)
        with open(os.path.join(tmp, "x.bin"), "rb") as f:
            code = f.read()
        lbl = {}
        with open(os.path.join(tmp, "x.lbl")) as f:
            for ln in f:
                m = re.match(r"al ([0-9A-F]{6}) \.(\S+)", ln)
                if m:
                    lbl[m.group(2)] = int(m.group(1), 16)
    return code, lbl


class Lab:
    """A booted VICE whose monitor is switched to the drive CPU."""
    def __init__(self, tag, tracks=35):
        """tracks=42 pads the image to VICE's 42-track D64 (tracks 36..42 empty, 17 sectors each)."""
        self.img = os.path.join(ROOT, "build", "lab_%s.d64" % tag)
        with open(IMAGE, "rb") as f, open(self.img, "wb") as g:
            g.write(f.read())
            g.write(bytes(256 * sum(gcr.sectors(t) for t in range(36, tracks + 1))))
        self.v = Vice(self.img, warp=True)
        self.v.wait_shell()
        self.v.run("ls /bin")             # touch the disk: head on a real track, drive initialised
        self.s = self.v.sock
        self.v._cmd("m 0 1")                    # enter the monitor
        self.mon("device 8:")

    def _read(self, timeout=30):
        """Read until a prompt has arrived and the stream has been quiet for a moment."""
        out, end = "", time.time() + timeout
        while time.time() < end:
            self.s.settimeout(max(0.05, end - time.time()) if not PROMPT.search(out) else 0.25)
            try:
                d = self.s.recv(65536)
            except socket.timeout:
                if PROMPT.search(out):
                    return out
                continue
            out += d.decode(errors="replace")
        raise TimeoutError(out[-300:])

    def mon(self, cmd, timeout=30):
        self.s.sendall((cmd + "\n").encode())
        return self._read(timeout)

    def poke(self, addr, data, dev="8"):
        for i in range(0, len(data), 16):
            self.mon("> %s:%04x %s" % (dev, addr + i, " ".join("%02x" % b for b in data[i:i + 16])))

    def peek(self, a, b, dev="8"):
        out = self.mon("m %s:%04x %s:%04x" % (dev, a, dev, b))
        mem = {}
        if os.environ.get('LABDBG'):
            print("peek", repr(out), file=sys.stderr)
        for m in re.finditer(r">%s:([0-9a-f]{4})\s+((?:[0-9a-f]{2} +){1,16})" % dev.upper(), out):
            for i, h in enumerate(m.group(2).split()):
                mem[int(m.group(1), 16) + i] = int(h, 16)
        return bytes(mem[x] for x in range(a, b + 1))

    def enter(self):
        """Stop the running emulator by sending a bare line, wait for the monitor's prompt."""
        self.s.sendall(b"\n")
        self._read()
        self.mon("device 8:")

    def run(self, pc, done, secs=60):
        """Point the drive CPU at pc, let it run, poll the done byte."""
        self.mon("> 8:%04x 00" % done)
        self.mon("r pc=%04x" % pc)
        end = time.time() + secs
        while time.time() < end:
            self.s.sendall(b"x\n")
            time.sleep(1.0)
            self.enter()
            if self.peek(done, done)[0]:
                return True
        print("drive regs:", self.mon("r"), self.mon("m 8:1c00 8:1c0f"), file=sys.stderr)
        return False

    def close(self):
        self.v.close()


class Capture(unittest.TestCase):
    def test_raw_capture(self):
        code, lbl = assemble("cap.s")
        lab = Lab("cap")
        try:
            lab.poke(0x300, code)
            self.assertTrue(lab.run(0x300, 0x03), "capture did not finish")
            raw = lab.peek(0x400, 0x6ff)
            print("RAW", raw.hex(), file=sys.stderr)
            with open("/tmp/cap.bin", "wb") as f:
                f.write(raw)
        finally:
            lab.close()


class Write(unittest.TestCase):
    def test_write_block(self):
        cap, _ = assemble("cap.s")
        wr, _ = assemble("wr.s")
        lab = Lab("wr")
        try:
            lab.poke(0x300, cap)
            self.assertTrue(lab.run(0x300, 0x03))
            raw = lab.peek(0x400, 0x4ff)
            hdr = raw[:10]
            blk = gcr.decode(hdr, strict=True) if False else None
            t, s_ = gcr_header_ts(hdr)
            print("target track %d sector %d" % (t, s_), file=sys.stderr)
            data = bytes(range(256))
            lab.poke(0x400, hdr)
            lab.poke(0x500, gcr.datablock(data))
            lab.poke(0x300, wr)
            self.assertTrue(lab.run(0x300, 0x03), "write did not finish")
            lab.poke(0x300, cap)                  # read it back raw
            self.assertTrue(lab.run(0x300, 0x03))
            rb = lab.peek(0x400, 0x6ff)
            print("READBACK", rb.hex(), file=sys.stderr)
            lab.mon("detach 8")
            time.sleep(1)
            lab.v._cmd("x")
        finally:
            lab.close()
        off = d64_offset(t, s_)
        with open(lab.img, "rb") as f:
            f.seek(off)
            got = f.read(256)
        print("image sector matches:", got == data, got[:8].hex(), file=sys.stderr)
        self.assertEqual(got, data)
        with open(IMAGE, "rb") as f, open(lab.img, "rb") as g:
            a, b = f.read(), g.read()
        diff = sorted({i // 256 for i in range(len(a)) if a[i] != b[i]})
        print("sectors that differ from the original image:", diff, "(target block %d)" % (off // 256), file=sys.stderr)
        self.assertEqual(diff, [off // 256])


class Write2(unittest.TestCase):
    """wr2.s, the on-the-fly encoder-writer, in every zone and on the extended tracks: one VICE, a
    42-track image; per track seek.s steps the head, cap.s finds a header (and leaves the drive at
    `jmp *` with interrupts off, so zero page and the stack page can be filled), gen.s builds the
    tables on the drive (seek and cap have clobbered them: a decode-to-encode switch), wr2 writes. rd.s reads
    the sector before (the GCR VICE made from the image, as the DOS writes it) and after the write,
    decoded on the fly, with tables gen_rd.s builds (the switch back) each time."""
    TRACKS = (17, 1, 18, 24, 25, 30, 31, 35, 36, 40, 41)

    def header_here(self, lab, cap):
        for _ in range(8):                    # cap starts at whatever sync comes: retry until a header
            lab.poke(0x300, cap)
            self.assertTrue(lab.run(0x300, 0x03))
            hdr = lab.peek(0x400, 0x409)
            try:
                d = gcr.decode(hdr)
            except Exception:
                continue
            if d[0] == 8:
                return hdr, d[3], d[2]
        self.fail("no header found")

    def test_write_every_zone(self):
        sys.path.insert(0, LAB)
        import gen_tabs
        from test_gcr_drive import build_org
        cap, _ = assemble("cap.s")
        seek, _ = assemble("seek.s")
        with tempfile.TemporaryDirectory() as tmp:
            wr2, org, lbl = build_org(os.path.join(LAB, "wr2.s"), tmp)
            gen, gorg, glbl = build_org(os.path.join(LAB, "gen.s"), tmp)
            rd, rorg, rlbl = build_org(os.path.join(LAB, "rd.s"), tmp)
            grd, grorg, grlbl = build_org(os.path.join(LAB, "gen_rd.s"), tmp)
        jobs, hblk = gen_tabs.rd_gen()
        gen = gen[:glbl["upload"] - gorg]
        lab = Lab("wr2", tracks=42)
        with open(lab.img, "rb") as f:
            orig = f.read()
        wrote = []

        def read(hdr, t, s_, data, what):
            """rd's tables built on the drive by gen_rd, then rd reads the sector at hdr."""
            lab.poke(grorg, grd)
            lab.poke(gen_tabs.RD_GEN_JOBS, jobs)
            lab.poke(gen_tabs.RD_GEN_H, hblk)
            self.assertTrue(lab.run(grorg, grlbl["gdone"]), "gen_rd did not finish")
            lab.poke(rorg, rd)
            lab.poke(rlbl["hdr"], bytes(hdr)[::-1])
            self.assertTrue(lab.run(rorg, rlbl["done"]), "rd did not finish on track %d" % t)
            page = lab.peek(0x100, 0x1ff)
            got = bytes(gen_tabs.rd_unperm(page[(0x100 - i) & 0xff]) for i in range(1, 256))
            got += bytes([gen_tabs.rd_unperm(lab.peek(rlbl["d255"], rlbl["d255"])[0])])
            ck = gen_tabs.rd_unperm(lab.peek(rlbl["ck"], rlbl["ck"])[0])
            x = 0
            for b in got:
                x ^= b
            print("read track %d sector %d %s: %s, checksum %s" % (t, s_, what, "matches" if got == data
                  else "DIFFERS", "ok" if ck == x else "BAD"), file=sys.stderr)
            self.assertEqual(got, data, "rd on track %d, %s" % (t, what))
            self.assertEqual(page[0], gen_tabs.rd_perm(7), "block id")
            self.assertEqual(ck, x, "checksum on track %d" % t)
        try:
            _, cur, _ = self.header_here(lab, cap)
            for tgt in self.TRACKS:
                cpb = gcr.cycles_per_byte(tgt)
                n = 2 * abs(tgt - cur)
                lab.poke(0x300, seek)
                lab.poke(0x04, bytes([n, 1 if tgt > cur else 0xff, {26: 3, 28: 2, 30: 1, 32: 0}[cpb] << 5]))
                self.assertTrue(lab.run(0x300, 0x03), "seek to %d" % tgt)
                hdr, t, s_ = self.header_here(lab, cap)
                self.assertEqual(t, tgt, "seek landed on track %d" % t)
                cur = t
                off = d64_offset(t, s_)
                read(hdr, t, s_, orig[off:off + 256], "as the image had it (DOS-format GCR)")
                data = bytes((i * 37 + t) & 255 for i in range(256))
                lab.poke(gorg, gen)               # the tables, built on the drive (seek and cap clobbered them)
                self.assertTrue(lab.run(gorg, 0x0750), "gen did not finish")
                lab.poke(org, wr2)                # code first: its .res bytes would wipe hdr, k and the slides
                for a, bs in sorted(gen_tabs.wr2_image(data, hdr, cpb, lbl, tables=False).items()):
                    lab.poke(a, bs)
                self.assertTrue(lab.run(org, lbl["done"]), "wr2 did not finish on track %d" % t)
                print("wrote track %d sector %d (%d cycles/byte)" % (t, s_, cpb), file=sys.stderr)
                read(hdr, t, s_, data, "written by wr2")
                wrote.append((t, s_, data))
            lab.mon("detach 8")
            time.sleep(1)
            lab.v._cmd("x")
        finally:
            lab.close()
        with open(IMAGE, "rb") as f, open(lab.img, "rb") as g:
            a, b = f.read(), g.read()
        a += bytes(len(b) - len(a))
        want = set()
        for t, s_, data in wrote:
            off = d64_offset(t, s_)
            want.add(off // 256)
            ok = b[off:off + 256] == data
            print("track %2d sector %2d: image sector %s" % (t, s_, "matches" if ok else "DIFFERS"), file=sys.stderr)
            self.assertEqual(b[off:off + 256], data, "track %d" % t)
        diff = {i // 256 for i in range(len(a)) if a[i] != b[i]}
        self.assertEqual(diff, want, "sectors changed beyond the targets: %s" % sorted(diff - want))


class Snd(unittest.TestCase):
    """snd.s: rd reads the sector under the head, snd sends it to the C64 in fast.km's byte protocol with
    the permutation undone in its port tables; rx64.s receives it in the kernel's jif_rx window and
    times the transfer on CIA 1 timer B."""

    def test_send_block(self):
        sys.path.insert(0, LAB)
        import gen_tabs
        from test_gcr_drive import build_org
        cap, _ = assemble("cap.s")
        with tempfile.TemporaryDirectory() as tmp:
            rd, rorg, rlbl = build_org(os.path.join(LAB, "rd.s"), tmp)
            grd, grorg, grlbl = build_org(os.path.join(LAB, "gen_rd.s"), tmp)
            gen_tabs.write_snd(os.path.join(tmp, "sndtab.inc"), rlbl["d255"], rlbl["ck"])
            snd, sorg, slbl = build_org(os.path.join(LAB, "snd.s"), tmp)
            gen_tabs.write_rx(os.path.join(tmp, "rxtab.inc"))
            rx, xorg, xlbl = build_org(os.path.join(LAB, "rx64.s"), tmp)
        jobs, hblk = gen_tabs.rd_gen()
        lab = Lab("snd")
        with open(lab.img, "rb") as f:
            orig = f.read()
        try:
            hdr, t, s_ = Write2.header_here(self, lab, cap)
            off = d64_offset(t, s_)
            data = orig[off:off + 256]
            lab.poke(grorg, grd)
            lab.poke(gen_tabs.RD_GEN_JOBS, jobs)
            lab.poke(gen_tabs.RD_GEN_H, hblk)
            self.assertTrue(lab.run(grorg, grlbl["gdone"]), "gen_rd did not finish")
            lab.poke(rorg, rd)
            lab.poke(rlbl["hdr"], bytes(hdr)[::-1])
            self.assertTrue(lab.run(rorg, rlbl["done"]), "rd did not finish")
            x = 0
            for b in data:
                x ^= b
            lab.poke(sorg, snd)
            lab.mon("device c:")
            lab.poke(xorg, rx, "c")
            for blank in (0, 0x80):                   # snd re-sends the same stack page: PLA leaves it
                lab.mon("device 8:")
                lab.mon("r pc=%04x" % sorg)
                lab.poke(slbl["sdone"], b"\0")
                lab.mon("device c:")
                lab.poke(xlbl["done"], b"\0", "c")
                lab.poke(xlbl["blank"], bytes([blank]), "c")
                lab.poke(xlbl["buf"], bytes(256), "c")
                lab.mon("r pc=%04x" % xorg)
                ok = False
                for _ in range(30):
                    lab.s.sendall(b"x\n")
                    time.sleep(1.0)
                    lab.s.sendall(b"\n")
                    lab._read()
                    lab.mon("device c:")
                    if lab.peek(xlbl["done"], xlbl["done"], "c")[0]:
                        ok = True
                        break
                if not ok:
                    c64 = lab.mon("r"), lab.peek(xlbl.get("prev", xlbl.get("base")), xlbl["done"], "c").hex(), \
                        lab.peek(0x1e0, 0x1ff, "c").hex(), lab.mon("d c:09e6 c:0a08"), \
                        "".join(chr(c + 64 if c < 32 else c) for c in lab.peek(0x400, 0x7e7, "c") if c != 32)
                    lab.mon("device 8:")
                    print("STUCK c64", c64, "drive", lab.mon("r"), lab.peek(0, 0x0f).hex(),
                          lab.mon("m 8:1800 8:180f"), file=sys.stderr)
                self.assertTrue(ok, "the C64 did not receive the block (blank %d)" % blank)
                got = lab.peek(xlbl["buf"], xlbl["buf"] + 255, "c")
                ck = lab.peek(xlbl["ck"], xlbl["ck"], "c")[0]
                tm = lab.peek(xlbl["tlo"], xlbl["thi"], "c")
                cyc = 0xFFFF - (tm[0] | tm[1] << 8)
                print("track %d sector %d, screen %s: %s, checksum %s; 257 bytes in %d C64 cycles (%.1f ms "
                      "PAL, %.1f a byte)" % (t, s_, "blanked" if blank else "on", "matches" if got == data
                                             else "DIFFERS", "ok" if ck == x else "BAD", cyc, cyc / 985.248,
                                             cyc / 257), file=sys.stderr)
                self.assertEqual(got, data)
                self.assertEqual(ck, x)
        finally:
            lab.close()


SRV_TRKP, SRV_NWANT, SRV_WANT = 0x0a, 0x0b, 0xe0      # srv.s: trkp, nwant, want


class Srv(unittest.TestCase):
    """srv.s, the lab drive server (fast2.md step 2): asked for every sector of a track, it reads them in
    the order the headers come round and sends each as it is decoded; rxs.s receives them on the C64
    and stamps each block's end. One track per zone, screen on and blanked. Every block is compared with
    the image. Track 19 for zone 2: most of 18's blocks are zeros, which would hide a mislabelled one."""
    TRACKS = (19, 1, 25, 31)
    DEFS, RX, KS = (), "rxs.s", "SND_K"
    MODES, MODEVAR = (0, 0x80), "blank"         # rxs/rxs2: bit 7 blanks; rxs3 adds bit 6, sprites

    def test_read_tracks(self):
        sys.path.insert(0, LAB)
        import gen_tabs
        from test_gcr_drive import build_org
        cap, _ = assemble("cap.s")
        seek, _ = assemble("seek.s")
        with tempfile.TemporaryDirectory() as tmp:
            grd, grorg, grlbl = build_org(os.path.join(LAB, "gen_rd.s"), tmp)
            srv, _, slbl = build_org(os.path.join(LAB, "srv.s"), tmp, self.DEFS)
            gen_tabs.write_rx(os.path.join(tmp, "rxtab.inc"), getattr(gen_tabs, self.KS))
            rx, xorg, xlbl = build_org(os.path.join(LAB, self.RX), tmp)
        nz, np_ = slbl["zend"] - slbl["zstart"], slbl["end"] - slbl["next"]
        srv_z, srv_p, srv_h = srv[:nz], srv[nz:nz + np_], srv[nz + np_:]
        self.assertEqual(len(srv), nz + np_ + (slbl["hiend"] - slbl["hi"] if "hi" in slbl else 0))
        jobs, hblk = gen_tabs.rd_gen()
        REC, DEST = 0x1800, 0x2000
        lab = Lab("srv")
        with open(lab.img, "rb") as f:
            orig = f.read()
        rates = []
        try:
            _, cur, _ = Write2.header_here(self, lab, cap)
            lab.mon("device c:")
            lab.poke(xorg, rx, "c")
            lab.mon("device 8:")
            for tgt in self.TRACKS:
                cpb = gcr.cycles_per_byte(tgt)
                lab.poke(0x300, seek)
                lab.poke(0x04, bytes([2 * abs(tgt - cur), 1 if tgt > cur else 0xff,
                                      {26: 3, 28: 2, 30: 1, 32: 0}[cpb] << 5]))
                self.assertTrue(lab.run(0x300, 0x03), "seek to %d" % tgt)
                _, t, _ = Write2.header_here(self, lab, cap)
                self.assertEqual(t, tgt)
                cur = t
                ns = gcr.sectors(t)
                for blank in self.MODES:
                    lab.poke(grorg, grd)
                    lab.poke(gen_tabs.RD_GEN_JOBS, jobs)
                    lab.poke(gen_tabs.RD_GEN_H, hblk)
                    self.assertTrue(lab.run(grorg, grlbl["gdone"]), "gen_rd did not finish")
                    lab.poke(slbl["zstart"], srv_z)
                    lab.poke(slbl["next"], srv_p)
                    if srv_h:
                        lab.poke(slbl["hi"], srv_h)
                    lab.poke(SRV_TRKP, bytes([gen_tabs.rd_perm(t)]))
                    lab.poke(SRV_NWANT, bytes([ns]))
                    lab.poke(SRV_WANT, bytes(gen_tabs.rd_perm(s) for s in range(ns)))
                    lab.mon("r pc=%04x" % slbl["start"])
                    lab.mon("device c:")
                    lab.poke(xlbl["done"], b"\0", "c")
                    lab.poke(xlbl[self.MODEVAR], bytes([blank]), "c")
                    lab.poke(xlbl["nblk"], bytes([ns]), "c")
                    lab.poke(REC, bytes(4 * ns), "c")
                    lab.mon("r pc=%04x" % xorg)
                    ok = False
                    for _ in range(40):
                        lab.s.sendall(b"x\n")
                        time.sleep(1.0)
                        lab.s.sendall(b"\n")
                        lab._read()
                        lab.mon("device c:")
                        if lab.peek(xlbl["done"], xlbl["done"], "c")[0]:
                            ok = True
                            break
                    if not ok:
                        c64 = lab.mon("r"), lab.peek(xlbl.get("prev", xlbl.get("base")), xlbl["done"], "c").hex()
                        lab.mon("device 8:")
                        print("STUCK c64", c64, "drive", lab.mon("r"), lab.peek(0, 0x0f).hex(),
                              lab.peek(SRV_WANT, SRV_WANT + 20).hex(), file=sys.stderr)
                    lab.mon("device c:")
                    rec = lab.peek(REC, REC + 4 * ns - 1, "c")
                    got = lab.peek(DEST, DEST + 256 * ns - 1, "c")
                    lab.mon("device 8:")
                    self.assertTrue(ok, "track %d: the C64 did not receive every block (blank %d)" % (t, blank))
                    order, ends, bad = [], [], []
                    for k in range(ns):
                        s_, ck, ahi, blo = rec[4 * k:4 * k + 4]
                        order.append(s_)
                        ends.append(65536 * (255 - blo) + 256 * (255 - ahi))
                        off = d64_offset(t, s_) if s_ < ns else 0
                        blk = got[256 * k:256 * k + 256]
                        x = 0
                        for b in blk:
                            x ^= b
                        if s_ >= ns or blk != orig[off:off + 256] or ck != x:
                            bad.append((k, s_, blk == orig[off:off + 256], ck == x))
                    per = (ends[-1] - ends[0]) / (ns - 1) / 985.248
                    rates.append((t, blank, per))
                    mname = "blanked" if blank & 0x80 else "on+spr" if blank & 0x40 else "on"
                    print("track %2d (%d sectors), screen %-7s: first block %.1f ms, then %.1f ms a block, "
                          "track %.0f ms (%.2f revolutions); order %s" % (
                              t, ns, mname, ends[0] / 985.248, per, ends[-1] / 985.248,
                              ends[-1] / 985.248 / 200.0, order), file=sys.stderr)
                    if bad:
                        k, s_ = bad[0][:2]
                        off = d64_offset(t, s_) if s_ < ns else 0
                        print("first bad block %d sector %d ck %02x\n got %s\nwant %s" % (
                            k, s_, rec[4 * k + 1], got[256 * k:256 * k + 256].hex(),
                            orig[off:off + 256].hex()), file=sys.stderr)
                    self.assertEqual(bad, [], "track %d: blocks wrong (k, sector, data ok, ck ok)" % t)
                    self.assertEqual(sorted(order), list(range(ns)), "track %d: sectors" % t)
        finally:
            lab.close()


class Srv2(Srv):
    """Srv with two bytes a handshake (srv.s built with PAIRS, rxs2.s; sndwin2.inc and rxwin2.inc)."""
    DEFS, RX, KS = ("PAIRS",), "rxs2.s", "SND_K2"


class Srv3(Srv):
    """Srv over the ATN link (srv.s built with ATNL, rxs3.s): the host clocks each bit pair with ATN,
    Krill's shape. Screen on, screen on with 8 sprites, blanked."""
    DEFS, RX, KS = ("ATNL",), "rxs3.s", "SND_KA"
    MODES, MODEVAR = (0, 0x40, 0x80), "mode"


def gcr_header_ts(hdr):
    d = gcr.decode(hdr)
    return d[3], d[2]


def d64_offset(t, s):
    n = 0
    for tr in range(1, t):
        n += gcr.sectors(tr)
    return (n + s) * 256


if __name__ == "__main__":
    unittest.main()
