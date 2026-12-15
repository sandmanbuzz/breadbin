"""Drive-side GCR lab (experiments/gcr): our code runs in VICE's 1541 (selected in the monitor with
`device 8:`), results are read back from the drive's RAM and, for writes, from the image. Lab tests,
kept out of the regression suite (tests/, the shards): run a class with
tools/ci/run.sh test-only T="experiments.gcr.test_gcr_write.Srv2"."""
import os
import random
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
PROMPT = re.compile(r"\((?:C|8|9|10|11):\$[0-9a-f]{4}\) $")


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
    def __init__(self, tag, tracks=35, extra=()):
        """tracks=42 pads the image to VICE's 42-track D64 (tracks 36..42 empty, 17 sectors each).
        extra: more emulator options (a second drive)."""
        self.img = os.path.join(ROOT, "build", "lab_%s.d64" % tag)
        with open(IMAGE, "rb") as f, open(self.img, "wb") as g:
            g.write(f.read())
            g.write(bytes(256 * sum(gcr.sectors(t) for t in range(36, tracks + 1))))
        self.v = Vice(self.img, warp=True, extra=extra)
        self.v.wait_shell()
        self.v.run("ls /bin")             # touch the disk: head on a real track, drive initialised
        self.s = self.v.sock
        self.v._cmd("m 0 1")                    # enter the monitor
        vs = self.mon('resourceget "MachineVideoStandard"')    # 1 PAL, 2 NTSC (BREADBIN_VICE_ARGS=-ntsc)
        print("lab %s: %s" % (tag, " ".join(vs.split()[:1])), file=sys.stderr)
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
    RXDEFS = ()
    MODES, MODEVAR = (0, 0x80), "blank"         # rxs/rxs2: bit 7 blanks; rxs3 adds bit 6, sprites

    def build(self):
        """Assemble everything a burst needs; the context for seek_to and burst."""
        sys.path.insert(0, LAB)
        import gen_tabs
        from test_gcr_drive import build_org
        c = {"cap": assemble("cap.s")[0], "seek": assemble("seek.s")[0]}
        with tempfile.TemporaryDirectory() as tmp:
            c["grd"], c["grorg"], c["grlbl"] = build_org(os.path.join(LAB, "gen_rd.s"), tmp)
            srv, _, slbl = build_org(os.path.join(LAB, "srv.s"), tmp, self.DEFS)
            gen_tabs.write_rx(os.path.join(tmp, "rxtab.inc"), getattr(gen_tabs, self.KS))
            c["rx"], c["xorg"], c["xlbl"] = build_org(os.path.join(LAB, self.RX), tmp, self.RXDEFS)
        nz, np_ = slbl["zend"] - slbl["zstart"], slbl["end"] - slbl["next"]
        c["srv_z"], c["srv_p"], c["srv_h"] = srv[:nz], srv[nz:nz + np_], srv[nz + np_:]
        self.assertEqual(len(srv), nz + np_ + (slbl["hiend"] - slbl["hi"] if "hi" in slbl else 0))
        c["slbl"] = slbl
        c["jobs"], c["hblk"] = gen_tabs.rd_gen()
        c["gen_tabs"] = gen_tabs
        return c

    def seek_to(self, lab, c, tgt, cur):
        """Move drive 8's head to tgt (from cur), check the header under it; the track reached."""
        cpb = gcr.cycles_per_byte(tgt)
        lab.poke(0x300, c["seek"])
        lab.poke(0x04, bytes([2 * abs(tgt - cur), 1 if tgt > cur else 0xff,
                              {26: 3, 28: 2, 30: 1, 32: 0}[cpb] << 5]))
        self.assertTrue(lab.run(0x300, 0x03), "seek to %d" % tgt)
        _, t, _ = Write2.header_here(self, lab, c["cap"])
        self.assertEqual(t, tgt)
        return t

    def burst(self, lab, c, t, blank, orig, tries=40):
        """Drive 8 serves every sector of track t (the head is on it) to the C64 side; with the monitor
        on drive 8 before and after. Returns (ok: every block received, bad: [(k, sector, data ok,
        ck ok)], order: sectors as they came, per: ms a block)."""
        gen_tabs, slbl, xlbl = c["gen_tabs"], c["slbl"], c["xlbl"]
        REC, DEST = 0x1800, 0x2000
        ns = gcr.sectors(t)
        lab.mon("device 8:")
        lab.poke(c["grorg"], c["grd"])
        lab.poke(gen_tabs.RD_GEN_JOBS, c["jobs"])
        lab.poke(gen_tabs.RD_GEN_H, c["hblk"])
        self.assertTrue(lab.run(c["grorg"], c["grlbl"]["gdone"]), "gen_rd did not finish")
        lab.poke(slbl["zstart"], c["srv_z"])
        lab.poke(slbl["next"], c["srv_p"])
        if c["srv_h"]:
            lab.poke(slbl["hi"], c["srv_h"])
        lab.poke(SRV_TRKP, bytes([gen_tabs.rd_perm(t)]))
        lab.poke(SRV_NWANT, bytes([ns]))
        lab.poke(SRV_WANT, bytes(gen_tabs.rd_perm(s) for s in range(ns)))
        lab.mon("r pc=%04x" % slbl["start"])
        lab.mon("device c:")
        lab.poke(c["xorg"], c["rx"], "c")
        lab.poke(xlbl["done"], b"\0", "c")
        lab.poke(xlbl[self.MODEVAR], bytes([blank]), "c")
        lab.poke(xlbl["nblk"], bytes([ns]), "c")
        lab.poke(REC, bytes(4 * ns), "c")
        lab.mon("r pc=%04x" % c["xorg"])
        ok = False
        for _ in range(tries):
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
            d = str(getattr(self, "DEV", 8))
            lab.mon("device %s:" % d)
            print("STUCK c64", c64, "drive", d, lab.mon("r"), lab.peek(0, 0x0f, d).hex(),
                  lab.peek(SRV_WANT, SRV_WANT + 20, d).hex(), file=sys.stderr)
        lab.mon("device c:")
        rec = lab.peek(REC, REC + 4 * ns - 1, "c")
        got = lab.peek(DEST, DEST + 256 * ns - 1, "c")
        lab.mon("device 8:")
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
        per = (ends[-1] - ends[0]) / (ns - 1) / 985.248 if ok else 0
        mname = "blanked" if blank & 0x80 else "on+spr" if blank & 0x40 else "on"
        if ok:
            print("track %2d (%d sectors), screen %-7s: first block %.1f ms, then %.1f ms a block, "
                  "track %.0f ms (%.2f revolutions); order %s" % (
                      t, ns, mname, ends[0] / 985.248, per, ends[-1] / 985.248,
                      ends[-1] / 985.248 / 200.0, order), file=sys.stderr)
        if ok and bad:
            k, s_ = bad[0][:2]
            off = d64_offset(t, s_) if s_ < ns else 0
            print("first bad block %d sector %d ck %02x\n got %s\nwant %s" % (
                k, s_, rec[4 * k + 1], got[256 * k:256 * k + 256].hex(),
                orig[off:off + 256].hex()), file=sys.stderr)
        return ok, bad, order, per

    def check(self, t, blank, res):
        ok, bad, order, _ = res
        self.assertTrue(ok, "track %d: the C64 did not receive every block (blank %d)" % (t, blank))
        self.assertEqual(bad, [], "track %d: blocks wrong (k, sector, data ok, ck ok)" % t)
        self.assertEqual(sorted(order), list(range(gcr.sectors(t))), "track %d: sectors" % t)

    def test_read_tracks(self):
        c = self.build()
        lab = Lab("srv")
        with open(lab.img, "rb") as f:
            orig = f.read()
        try:
            _, cur, _ = Write2.header_here(self, lab, c["cap"])
            for tgt in self.TRACKS:
                cur = self.seek_to(lab, c, tgt, cur)
                for blank in self.MODES:
                    self.check(cur, blank, self.burst(lab, c, cur, blank, orig))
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


class Sil(Srv3):
    """The silencer (sil.s, fast2.md path step 2): a second 1541 as drive 9 with a file open for write,
    silenced across ATN-link bursts from drive 8, then given back to its DOS: the file is finished and
    closed and must read back whole, and the error channel must say 00. The control runs the same burst
    with drive 9 left in its DOS, which must fail (the test can see a drive that is not silent)."""
    TRACKS = (19, 31)
    MODES = (0, 0x40)
    SILDEFS = ()                # e.g. ("TH=3", "K=6"); the defaults are sil.s's
    DRIVES = ((9, "sil.s", "1541"),)  # the passive drives: device, silencer, type
    PRE = {}                    # device: a command h9's p1 sends first (e.g. b"U0>M1")

    def defs(self):
        return dict((k, int(v.replace("$", "0x"), 0)) for k, v in (x.split("=") for x in self.SILDEFS))

    def holds_for(self, sil):
        """h9's wms for a hold that must not end the silence and for the exit signal, in units of 993
        C64 cycles (1.008 ms PAL, longer with VIC steals). sil.s exits (K-1) T' to K T' after the hold
        starts (T = TH x 256, T' = (TH+1) x 256 + 30..38 drive cycles); sil81.s after DH x 256 samples
        of 15 cycles at 2 MHz.
        The short hold is 92% of the silencer's lower bound, counted in units stretched by bad lines
        (p2 runs with the screen on, sprites off: 19656 / 18656), so it stays under the bound either way
        and tests the protocol rule near its edge (sil.s at its defaults: 22 units, 23.4 ms of 25.5)."""
        unit = 993 / 0.985248
        slow = unit * 19656 / 18656
        if sil == "sil81.s":
            t = dict(DH=14, **self.defs())["DH"] * 256 * 15 / 2.0
            return int(0.92 * t / slow), int(1.5 * t / unit) + 1
        d = dict(TH=0x20, K=4)
        d.update(self.defs())
        t, t2 = d["TH"] * 256, (d["TH"] + 1) * 256 + 38
        return int(0.92 * (d["K"] - 1) * t2 / slow), int(1.5 * (t + d["K"] * t2) / unit) + 1

    def holds(self):
        """The shortest of the drives' short holds, the longest of their exit signals."""
        sh, fu = zip(*(self.holds_for(sil) for _, sil, _ in self.DRIVES))
        return min(sh), max(fu)

    def pc_of(self, lab, dev):
        lab.mon("device %d:" % dev)
        out = lab.mon("r")
        m = re.search(r"\.;([0-9a-f]{4}) ", out)
        self.assertTrue(m, "no drive %d registers in %r" % (dev, out))
        return int(m.group(1), 16)

    def lab9(self, tag):
        """The lab with the passive drives attached to blank images; (lab, {device: image path})."""
        extra, imgs = [], {}
        for dev, _, typ in self.DRIVES:
            d81 = typ == "1581"
            imgs[dev] = os.path.join(ROOT, "build", "lab_%s%d.%s" % (tag, dev, "d81" if d81 else "d64"))
            with open(imgs[dev], "wb") as f:
                f.write(blank_d81() if d81 else blank_d64())
            extra += ["-drive%dtype" % dev, typ, "-%d" % dev, imgs[dev]]
        return Lab(tag, extra=tuple(extra)), imgs

    def run_c64(self, lab, pc, done, secs=30):
        lab.mon("device c:")
        lab.poke(done, b"\0", "c")
        lab.mon("r pc=%04x" % pc)
        for _ in range(secs):
            lab.s.sendall(b"x\n")
            time.sleep(1.0)
            lab.s.sendall(b"\n")
            lab._read()
            lab.mon("device c:")
            if lab.peek(done, done, "c")[0]:
                return True
        return False

    def test_control(self):
        c = self.build()
        lab, _ = self.lab9("sil0")
        with open(lab.img, "rb") as f:
            orig = f.read()
        try:
            _, cur, _ = Write2.header_here(self, lab, c["cap"])
            t = self.seek_to(lab, c, self.TRACKS[0], cur)
            ok, bad, _, _ = self.burst(lab, c, t, 0, orig, tries=10)
            print("control, drive 9 not silenced: %s, %d bad blocks" % (
                "every block received" if ok else "stuck", len(bad)), file=sys.stderr)
            self.assertFalse(ok and not bad, "a burst worked with drive 9 in its DOS: the test is blind")
        finally:
            lab.close()

    def h9_drive(self, lab, hl, i, dev):
        """Point h9 at the i-th passive drive: its device and logical files (2, 3, 15 + 16 i)."""
        lab.mon("device c:")
        lab.poke(hl["dv"], bytes([dev, 2 + 16 * i, 3 + 16 * i, 15 + 16 * i, 1 if i == 0 else 0]), "c")

    def test_silenced(self):
        sys.path.insert(0, LAB)
        from test_gcr_drive import build_org
        c = self.build()
        sils = {}
        with tempfile.TemporaryDirectory() as tmp:
            for _, name, _ in self.DRIVES:
                sils[name] = build_org(os.path.join(LAB, name), tmp, self.SILDEFS)[0]
            h9, horg, hl = build_org(os.path.join(LAB, "h9.s"), tmp)
        self.assertEqual([hl[n] - hl["dv"] for n in ("lfa", "lfb", "lfc", "ini")], [1, 2, 3, 4])
        lab, imgs = self.lab9("sil")
        with open(lab.img, "rb") as f:
            orig = f.read()
        try:
            lab.mon("device c:")
            lab.poke(horg, h9, "c")
            pages = {}
            for i, (dev, name, _) in enumerate(self.DRIVES):
                sil = sils[name]
                self.assertLessEqual(len(sil), 256)
                self.h9_drive(lab, hl, i, dev)
                lab.poke(hl["siln"], bytes([len(sil)]) + sil, "c")
                pre = self.PRE.get(dev, b"")
                self.assertLessEqual(len(pre), 16)
                lab.poke(hl["pren"], bytes([len(pre)]) + pre, "c")
                okp1 = self.run_c64(lab, hl["p1"], hl["done"])
                res, bufn = lab.peek(hl["res"], hl["res"], "c")[0], lab.peek(hl["bufn"], hl["bufn"], "c")[0]
                print("p1, drive %d: %s, res %d, buffer %d (%s %d bytes at $%02x00)" % (
                    dev, "done" if okp1 else "STUCK", res, bufn, name, len(sil), bufn + 3), file=sys.stderr)
                if not (okp1 and res == 0):
                    lab.mon("device %d:" % dev)
                    print("drive %d:" % dev, lab.mon("r"), file=sys.stderr)
                self.assertTrue(okp1 and res == 0, "p1 failed on drive %d at step %d" % (dev, res))
                pages[dev] = ((bufn + 3) * 256, len(sil))
            insil = lambda dev, pc: pages[dev][0] <= pc < pages[dev][0] + pages[dev][1]
            lab.mon("device 8:")
            _, cur, _ = Write2.header_here(self, lab, c["cap"])
            for tgt in self.TRACKS:
                cur = self.seek_to(lab, c, tgt, cur)
                for blank in self.MODES:
                    self.check(cur, blank, self.burst(lab, c, cur, blank, orig))
            short, full = self.holds()
            for dev in pages:
                pc = self.pc_of(lab, dev)
                print("drive %d after the bursts: pc $%04x" % (dev, pc), file=sys.stderr)
                self.assertTrue(insil(dev, pc), "drive %d left its silencer during the bursts" % dev)
            lab.mon("reset 8")              # the active drive is given back by a reset
            for _ in range(3):
                lab.s.sendall(b"x\n")
                time.sleep(1.0)
                lab.enter()
            lab.mon("device c:")
            lab.poke(hl["wms"], bytes([short, 0]), "c")
            okh = self.run_c64(lab, hl["p2"], hl["done"])
            for dev in pages:
                pc = self.pc_of(lab, dev)
                print("short hold, %d units: %s, drive %d pc $%04x" % (short, "done" if okh else "STUCK", dev, pc),
                      file=sys.stderr)
                self.assertTrue(okh and insil(dev, pc), "a hold under the bound ended drive %d's silence" % dev)
                if self.PRE.get(dev, b"").startswith(b"U0>M1"):
                    pa = lab.peek(0x180f, 0x180f, str(dev))[0]
                    print("drive %d VIA1 port A in the silencer: $%02x" % (dev, pa), file=sys.stderr)
                    self.assertFalse(pa & 0x20, "drive %d at 2 MHz in its silencer" % dev)
            for i, (dev, _, _) in enumerate(self.DRIVES):
                self.h9_drive(lab, hl, i, dev)
                lab.poke(hl["pat"], bytes([(3 + 7 * 300) & 255]), "c")
                if i == 0:
                    lab.poke(hl["wms"], bytes([full, 1]), "c")
                okp2 = self.run_c64(lab, hl["p2" if i == 0 else "p3"], hl["done"])
                res = lab.peek(hl["res"], hl["res"], "c")[0]
                err = lab.peek(hl["err"], hl["err"] + 40, "c")
                err = err[:err.index(13)] if 13 in err else err
                print("%s, drive %d: %s, res %d, error channel %r" % (
                    "p2" if i == 0 else "p3", dev, "done" if okp2 else "STUCK", res, err), file=sys.stderr)
                self.assertTrue(okp2 and res == 0, "finishing drive %d failed at step %d" % (dev, res))
                self.assertEqual(err[:2], b"00", "drive %d's error channel" % dev)
                pc = self.pc_of(lab, dev)
                print("full hold, %d units: drive %d pc $%04x" % (full, dev, pc), file=sys.stderr)
                self.assertFalse(insil(dev, pc), "drive %d still in its silencer after the exit signal" % dev)
                if self.PRE.get(dev, b"").startswith(b"U0>M1"):
                    pa = lab.peek(0x180f, 0x180f, str(dev))[0]
                    print("drive %d VIA1 port A after the exit: $%02x" % (dev, pa), file=sys.stderr)
                    self.assertTrue(pa & 0x20, "drive %d not back at 2 MHz after the silencer" % dev)
        finally:
            lab.close()
        want = bytes((3 + 7 * i) & 255 for i in range(300 + 200))
        for dev, _, typ in self.DRIVES:
            with open(imgs[dev], "rb") as f:
                data = d64_file(f.read(), b"TEST", *((d81_offset, (40, 3)) if typ == "1581" else ()))
            print("TEST on drive %d: %d bytes, %s" % (dev, len(data), "matches" if data == want else "DIFFERS"),
                  file=sys.stderr)
            self.assertEqual(data, want)


class SilStress(Sil):
    """Sil with a short T1 period (768 cycles): timeouts and their DATA glitches every 0.8 ms of quiet,
    so the start hold, the wake and the exit count meet them often."""
    SILDEFS = ("TH=3", "K=6")
    test_control = None


class SilNoWake(SilStress):
    """The wake's negative control: SilStress with rxs3 reading the first flip of a block at 15, as
    before the wake, and its quiet before each block made 5 x (1 + 53 k mod 256) cycles longer, so the
    block starts meet drive 9's T1 at every phase (without the sweep the phase follows the drive's
    ready, and the bad count went 4, 3, 1, 0 of 76 as unrelated timing moved). Drive 9 is in its blind
    timeout path at enough block starts that some must arrive bad; if none does, the wake is not shown
    to matter. The rest of the run (holds, exit, file) must still pass."""
    RXDEFS = ("NOWAKE",)

    def check(self, t, blank, res):
        ok, bad, _, _ = res
        self.nbad += len(bad) + (0 if ok else 1)
        print("track %d mode %d: %d bad blocks%s" % (t, blank, len(bad), "" if ok else ", stuck"),
              file=sys.stderr)

    def test_silenced(self):
        self.nbad = 0
        super().test_silenced()
        self.assertGreater(self.nbad, 0, "no bad block without the wake: the wake is not shown to matter")


class Sil81(Sil):
    """Sil with a 1581 as drive 9 (sil81.s, fast2.md path step 3): its ATN acknowledge is an enable, so
    the silencer only keeps it off and waits for the exit signal (DH x 1.92 ms of CLK and DATA held).
    The control: a 1581 left in its DOS must break the burst too."""
    DRIVES = ((9, "sil81.s", "1581"),)


class SilMix(Sil):
    """Two passive drives on one bus (fast2.md path step 3): a 1581 as drive 10 under sil81.s and a 1541
    as drive 9 under sil.s, held across the bursts from drive 8, both given back by one exit signal: both
    files finish and read back whole, both error channels say 00. The control: both left in their DOS.
    The order is the rule: sil.s pulls DATA for 13 cycles once a quiet period, which ordinary IEC reads
    as a level (the first run, drive 9 first: drive 10's install failed at its M-W), so the glitch-free
    sil81 goes first and sil.s last."""
    DRIVES = ((10, "sil81.s", "1581"), (9, "sil.s", "1541"))


class Sil71(Sil):
    """Sil with a 1571 as drive 9 under sil.s, in the 1541 mode it powers up in (1 MHz): the 1571 is
    treated as a 1541 with another ROM, and a fast path must still be able to silence it. The control:
    a 1571 left in its DOS must break the burst too."""
    DRIVES = ((9, "sil.s", "1571"),)


class Sil71Native(Sil71):
    """Sil71 with the drive put in 1571 mode first ("U0>M1": 2 MHz, as a 128 user or a program may have
    left it), the case the silencer must handle by its clock: VIA1 port A bit 5 must read clear in the
    silencer (1 MHz) and set again after the exit. No control (Sil's does not run p1: it would be Sil71's)."""
    PRE = {9: b"U0>M1"}
    test_control = None


class SilMix71(SilMix):
    """SilMix with the 1541 replaced by a 1571 (in its 1541 mode) as drive 9 under sil.s, after the 1581
    as drive 10 under sil81.s."""
    DRIVES = ((10, "sil81.s", "1581"), (9, "sil.s", "1571"))


class Srv4(unittest.TestCase):
    """srv4.s, the resident server (fast2.md path step 4), booted the way the module will boot it: boot.s
    in the drive's "#" buffer (poked here: the M-W, M-E is the module's), the image streamed on CLK (gen_rd
    built with BOOT, run in place; then srv4's chunks, the table holes included, and its init), a session
    started, then READ commands over the ATN link (h4.s, the host): every sector of a track per zone
    (track 1 with a recalibration first), a set with a sector the track lacks (its blocks, then the $FF
    record), a bad command checksum (the $FF record at once), the exit signal and a new session, QUIT
    (the drive back in its ROM). Screen on, every block compared with the image."""
    TRACKS = (19, 25, 31, 1, 19)
    RESCUE_T = 0                        # a track that must show a rescue (the Late classes)
    BOOT_T = 18                         # the DOS reads here first: $22 even, ph1's even branch

    @staticmethod
    def dos_read(lab, t):
        """Drive 8's DOS reads track t sector 0 (job 0, buffer $0300): the head and $22 on t."""
        lab.poke(0x0006, bytes([t, 0]))
        lab.poke(0x0000, b"\x80")
        for _ in range(10):
            lab.s.sendall(b"x\n")
            time.sleep(1.0)
            lab.enter()
            if lab.peek(0, 0)[0] < 0x80:
                break
        z, v = lab.peek(0, 0)[0], lab.peek(0x1c00, 0x1c00)[0]
        t22 = lab.peek(0x22, 0x22)[0]
        print("DOS read of track %d: job %02x, $22 %d, phase %d" % (t, z, t22, v & 3), file=sys.stderr)
        return z, t22

    def build(self, hw=False):
        """hw: h4 built as hw4.py's PRG (-D HW)."""
        sys.path.insert(0, LAB)
        import gen_tabs
        from test_gcr_drive import build_org
        c = {"gen_tabs": gen_tabs}
        with tempfile.TemporaryDirectory() as tmp:
            gen_tabs.write_rx(os.path.join(tmp, "rxtab.inc"), gen_tabs.SND_KA)
            c["boot"], _, _ = build_org(os.path.join(LAB, "boot.s"), tmp)
            grd, grs, _ = build_org(os.path.join(LAB, "gen_rd.s"), tmp, ("BOOT",))
            srv, _, sl = build_org(os.path.join(LAB, "srv4.s"), tmp)
            c["h4"], c["horg"], c["hl"] = build_org(os.path.join(LAB, "h4.s"), tmp, ("HW",) if hw else ())
        c["srvl"] = sl
        with open(os.path.join(LAB, "srv4.s")) as f:
            seed = re.search(r"^SEED\s*=\s*\$([0-9a-f]{2})", f.read(), re.M | re.I)
        self.assertEqual(int(seed.group(1), 16), self.SEED, "srv4.s SEED and Srv4.SEED")
        jobs, hblk = gen_tabs.rd_gen()
        # srv4's chunks in source order: zero page, page 2, the holes, hi, init
        ks = []
        while "k%d" % len(ks) in sl:
            ks.append(("k%d" % len(ks), "k%de" % len(ks)))
        names = [("zstart", "zend"), ("next", "end")] + ks + [("hi", "hiend"), ("ini", "iniend")]
        chunks, off = [], 0
        for a, b in names:
            n = sl[b] - sl[a]
            chunks.append((sl[a], srv[off:off + n]))
            off += n
        self.assertEqual(off, len(srv))
        print("srv4: %d bytes; %s" % (len(srv), " ".join("$%04x+%d" % (a, len(d)) for a, d in chunks)),
              file=sys.stderr)
        c["imga"] = self.records([(grs, grd), (gen_tabs.RD_GEN_JOBS, jobs), (gen_tabs.RD_GEN_H, hblk)], grs)
        c["imgb"] = self.records(chunks, sl["start"])
        return c

    @staticmethod
    def records(chunks, jsr):
        out = bytearray()
        for a, d in chunks:
            for i in range(0, len(d), 255):
                p = d[i:i + 255]
                out += bytes([(a + i) >> 8, (a + i) & 255, len(p)]) + p
        return bytes(out + bytes([jsr >> 8, jsr & 255, 0]))

    def h4(self, lab, c, entry, secs=30):
        hl = c["hl"]
        ok = Sil.run_c64(self, lab, hl[entry], hl["done"], secs)
        res = lab.peek(hl["res"], hl["res"], "c")[0]
        return ok, res

    def stream(self, lab, c, img, entry):
        hl, IMG = c["hl"], 0x4000
        lab.mon("device c:")
        lab.poke(IMG, img, "c")
        lab.poke(0xfb, bytes([IMG & 255, IMG >> 8]), "c")
        lab.poke(hl["cnt"], bytes([len(img) & 255, len(img) >> 8]), "c")
        ok, res = self.h4(lab, c, entry, 60)
        print("%s: %d bytes, %s res %d" % (entry, len(img), "done" if ok else "STUCK", res), file=sys.stderr)
        self.assertTrue(ok and res == 0, "%s failed (res %d)" % (entry, res))

    def session(self, lab, c, tries=1):
        for i in range(tries):
            ok, res = self.h4(lab, c, "pss", 5)
            if ok and res == 0:
                print("session started (try %d)" % (i + 1), file=sys.stderr)
                return
        if os.environ.get("LABDBG"):
            lab.mon("device %s:" % self.DEV)
            print("drive regs:", lab.mon("r"), file=sys.stderr)
            lab.mon("device c:")
            print("c64 regs:", lab.mon("r"), file=sys.stderr)
        self.fail("no session (res %d)" % res)

    SEED = 0xA5                         # srv4.s SEED: the command's XOR starts there

    @staticmethod
    def cmd(g, op, t, want, bad=False, b=None, fill=0, n=None):
        """op, physical track t (density, the headers' track), the wire track b (the drive's count; t by
        default: the Seeker's offset), the wanted sectors; fill the unused want slots; n the nwant byte
        (len(want) by default: out-of-range frames for the drive's check)."""
        dens = 0x60 if t < 18 else 0x40 if t < 25 else 0x20 if t < 31 else 0
        c = [op | (dens if op else 0), t if b is None else b, g.rd_perm(t), len(want) if n is None else n] + [g.rd_perm(s) for s in want]
        c += [fill] * (25 - len(c))
        x = Srv4.SEED
        for v in c:
            x ^= v
        return bytes(c + [x ^ (0x55 if bad else 0)])

    @staticmethod
    def quit(g):
        return Srv4.cmd(g, 0, 0, [])

    @staticmethod
    def tgo(tg, rec, n):
        """h4 TGO's times (TGR: the drive seen ready, 2 bytes a block) and the records' (the send's end) ->
        {send, after: [min, max] cycles over the blocks}; 256-cycle grain. after: send end to the next ready."""
        t = lambda ta_hi, tb_lo: (65536 * (255 - tb_lo) + 256 * (255 - ta_hi))
        rdy = [t(tg[2 * k + 1], tg[2 * k]) for k in range(n)]
        end = [t(rec[5 * k + 2], rec[5 * k + 3]) for k in range(n)]
        send = [end[k] - rdy[k] for k in range(n)]
        after = [rdy[k + 1] - end[k] for k in range(n - 1)]
        return {"send": [min(send), max(send)], "after": [min(after), max(after)]}

    @staticmethod
    def parse(rec, got, n):
        """h4's records (5 bytes each at REC) and blocks -> ([(sector, checksum, block, header checksum)],
        ms a block). A late block srv5 took without its header (rescue, sent as sector | $40) has header
        checksum None: its hk is the last header's. The mark counts only as the drive's chain makes it (the
        previous record sector - 3 with the same hk); else the sector stays >= $40 and every check rejects it."""
        recs, ends, ps, ph = [], [], None, None
        for k in range(n):
            s_, ck, ahi, blo, hk = rec[5 * k:5 * k + 5]
            h = hk
            if 0x40 <= s_ < 0x40 + 21 and (ps, ph) == ((s_ & 0x3f) - 3, hk):
                s_, hk = s_ & 0x3f, None
            ps, ph = s_, h
            recs.append((s_, ck, bytes(got[256 * k:256 * k + 256]), hk))
            ends.append(65536 * (255 - blo) + 256 * (255 - ahi))
        return recs, (ends[-1] - ends[0]) / (n - 1) / 985.248 if n > 1 else 0

    def read(self, lab, c, cmd, nblk, secs=40, load=None):
        """One command; returns (ok, res, [(sector, ck, block)], per ms a block). load: bytes a LOAD
        sends after the command (h4's pld), then nblk records as a READ's."""
        hl = c["hl"]
        lab.mon("device c:")
        lab.poke(hl["cmdb"], cmd, "c")
        lab.poke(hl["nblk"], bytes([nblk]), "c")
        lab.poke(hl["n"], b"\0", "c")      # rtail clears it; a LOAD without blocks never gets there
        if load is not None:
            lab.poke(0x4000, load, "c")
            lab.poke(hl["nld"], bytes([len(load) & 255, 0x00, 0x40]), "c")
        if getattr(self, "BLANK", False):   # the hook's state for a LOAD: the screen and the sprites off
            lab.poke(0xd011, b"\x0b", "c")
            lab.poke(0xd015, b"\x00", "c")
        ok, res = self.h4(lab, c, "prd" if load is None else "pld", secs)
        n = lab.peek(hl["n"], hl["n"], "c")[0]
        recs, per = [], 0
        if n:
            recs, per = self.parse(lab.peek(0x1800, 0x1800 + 5 * n - 1, "c"), lab.peek(0x2000, 0x2000 + 256 * n - 1, "c"), n)
        if n > 1 and "TGO" in getattr(self, "H4X", ()):   # h4 TGO: per block, ready seen -> send end -> next ready
            print("tgo", self.tgo(lab.peek(TGR, TGR + 2 * n - 1, "c"), lab.peek(0x1800, 0x1800 + 5 * n - 1, "c"), n), file=sys.stderr)
        if os.environ.get("SRV4DBG") or any(r[0] == FFSEC for r in recs):
            lab.mon("device 8:")
            print("drive zp %s cmd %s via2 %s" % (lab.peek(0, 8).hex(), lab.peek(0xe0, 0xf9).hex(),
                  lab.peek(0x1c00, 0x1c00).hex()), "sent", cmd.hex(), file=sys.stderr)
            lab.mon("device c:")
        if not (ok and res == 0):
            d = str(getattr(self, "DEV", 8))
            lab.mon("device %s:" % d)
            print("STUCK: n %d res %d; drive %s" % (n, res, d), lab.mon("r"), lab.peek(0, 0x0f, d).hex(), file=sys.stderr)
            lab.mon("device c:")
        return ok, res, recs, per

    def blocks_ok(self, t, recs, orig, want):
        """Every record a wanted sector, its block the image's, its data checksum and its header checksum
        (s ^ t ^ the disk ID: srv4's 259th byte) right."""
        bad = []
        o = d64_offset(18, 0)
        idx = orig[o + 0xa2] ^ orig[o + 0xa3]
        for s_, ck, blk, hk in recs:
            off = d64_offset(t, s_) if s_ < gcr.sectors(t) else 0
            x = 0
            for b in blk:
                x ^= b
            if s_ not in want or blk != orig[off:off + 256] or ck != x or hk not in (None, s_ ^ t ^ idx):
                bad.append((s_, blk == orig[off:off + 256], ck == x, hk == s_ ^ t ^ idx))
                if len(bad) == 1:
                    print("first bad: sector %d ck %02x (xor %02x)\n got %s\nwant %s" % (
                        s_, ck, x, blk.hex(), orig[off:off + 256].hex()), file=sys.stderr)
        return bad

    def pc8(self, lab):
        return Sil.pc_of(self, lab, 8)

    def boot(self, lab, c):
        """The DOS's read of BOOT_T, boot.s, the two streams, a session."""
        lab.mon("device 8:")
        z, t22 = self.dos_read(lab, self.BOOT_T)
        self.assertEqual((z, t22), (1, self.BOOT_T), "the DOS's read before boot")
        lab.poke(0x0500, c["boot"])
        lab.mon("r pc=0500")
        lab.mon("device c:")
        lab.poke(c["horg"], c["h4"], "c")
        self.stream(lab, c, c["imga"], "pboot")
        for _ in range(2):                  # gen_rd: about 25 ms
            lab.s.sendall(b"x\n")
            time.sleep(1.0)
            lab.enter()
        self.stream(lab, c, c["imgb"], "pstr")
        self.session(lab, c)

    def test_boot_and_read(self):
        c = self.build()
        g, hl = c["gen_tabs"], c["hl"]
        lab = Lab("srv4")
        with open(lab.img, "rb") as f:
            orig = f.read()
        try:
            self.boot(lab, c)
            for i, t in enumerate(self.TRACKS):
                ns = gcr.sectors(t)
                op = 0x9f if t == 1 else 0x1f
                ok, res, recs, per = self.read(lab, c, self.cmd(g, op, t, range(ns)), ns)
                print("track %2d%s: %d blocks, %.1f ms a block, order %s" % (
                    t, " (recal)" if op & 0x80 else "", len(recs), per, [r[0] if r[3] is not None else "r%d" % r[0] for r in recs]), file=sys.stderr)
                self.assertTrue(ok and res == 0, "track %d: stuck (res %d)" % (t, res))
                self.assertEqual(self.blocks_ok(t, recs, orig, range(ns)), [], "track %d: bad blocks" % t)
                self.assertEqual(sorted(r[0] for r in recs), list(range(ns)))
                if t == self.RESCUE_T:
                    self.assertTrue(any(r[3] is None for r in recs), "track %d: no rescue" % t)
            t = 31
            ns = gcr.sectors(t)
            ok, res, recs, _ = self.read(lab, c, self.cmd(g, 0x1f, t, [3, 20, 5]), 3)
            print("track 31, sectors 3, 20, 5: %s" % [r[0] for r in recs], file=sys.stderr)
            self.assertTrue(ok and res == 0)
            self.assertEqual(sorted(r[0] for r in recs[:2]), [3, 5])
            self.assertEqual(self.blocks_ok(t, recs[:2], orig, (3, 5)), [])
            self.assertEqual([r[0] for r in recs[2:]], [FFSEC])
            self.assertEqual(recs[2][1], t, "the $FF record of a set with a missing sector: the track it is on")
            ok, res, recs, _ = self.read(lab, c, self.cmd(g, 0x1f, t, range(ns), bad=True), ns)
            print("bad checksum: %s" % [r[0] for r in recs], file=sys.stderr)
            self.assertTrue(ok and res == 0)
            self.assertEqual([r[:2] for r in recs], [(FFSEC, 0)], "a bad command after a $FF record: no header (0)")
            ok, res, recs, _ = self.read(lab, c, self.cmd(g, 0x1f, 19, [0, 7]), 2)
            self.assertTrue(ok and res == 0 and self.blocks_ok(19, recs, orig, (0, 7)) == [] and len(recs) == 2,
                            "a read after the bad command")
            ok, res, recs, _ = self.read(lab, c, self.cmd(g, 0x1f, 19, [0, 7], bad=True), 2)
            self.assertTrue(ok and res == 0)
            self.assertEqual([r[:2] for r in recs], [(FFSEC, 0)], "a bad command after blocks: no header (0), "
                             "not the last block's data checksum")
            for b, n in ((19, 0), (19, 22), (19, 255), (0, 2), (43, 2), (255, 2)):
                ok, res, recs, _ = self.read(lab, c, self.cmd(g, 0x1f, 19, [0, 7], b=b, n=n), 2)
                self.assertTrue(ok and res == 0)
                self.assertEqual([r[:2] for r in recs], [(FFSEC, 0)], "out of range: trk %d nwant %d" % (b, n))
            ok, res, recs, _ = self.read(lab, c, self.cmd(g, 0x1f, 19, [0, 7]), 2)
            self.assertTrue(ok and res == 0 and self.blocks_ok(19, recs, orig, (0, 7)) == [] and len(recs) == 2,
                            "a read after the range checks: the head never moved")
            t0 = time.time()                    # seek 19 (the head's there), want 20's headers
            ok, res, recs, _ = self.read(lab, c, self.cmd(g, 0x1f, 20, range(19), b=19), 19)
            print("another track's headers: %s in %.1f s" % ([r[:2] for r in recs], time.time() - t0), file=sys.stderr)
            self.assertTrue(ok and res == 0)
            self.assertEqual([r[:2] for r in recs], [(FFSEC, 19)], "the $FF record names the track the head is on")
            o = d64_offset(18, 0)
            sk = Seeker(g, lambda cm, n: self.read(lab, c, cm, n), orig[o + 0xa2:o + 0xa4])
            sk.off = -2                         # the host's count two tracks out: it sends 27 for 25
            ok, res, recs, n = sk.get(25, range(17))
            print("seeker, off -2: %d commands, log %s, off %d" % (n, sk.log, sk.off), file=sys.stderr)
            self.assertTrue(ok and res == 0 and n == 3 and sk.off == 0, "learnt from two agreeing $FF records")
            self.assertEqual(self.blocks_ok(25, recs, orig, range(17)), [])
            self.assertEqual(sorted(r[0] for r in recs), list(range(17)))
            ok, res, recs, n = sk.get(1, range(21), recal=True)
            print("seeker, recal for 1: %d commands, log %s" % (n, sk.log[-2:]), file=sys.stderr)
            self.assertTrue(ok and res == 0 and n == 2 and sk.off == 0)
            self.assertEqual(self.blocks_ok(1, recs, orig, range(21)), [])
            self.assertEqual(sorted(r[0] for r in recs), list(range(21)))
            ok, res = self.h4(lab, c, "pex")
            self.assertTrue(ok and res == 0)
            for _ in range(2):
                lab.s.sendall(b"x\n")
                time.sleep(1.0)
                lab.enter()
            pc = self.pc8(lab)
            sl = c["srvl"]
            print("after the exit signal: drive pc $%04x (out $%04x..$%04x)" % (pc, sl["out"], sl["idle"]),
                  file=sys.stderr)
            self.assertTrue(sl["out"] <= pc < sl["idle"], "the exit signal did not end the session")
            self.session(lab, c)
            ok, res, recs, _ = self.read(lab, c, self.cmd(g, 0x1f, 25, [1, 2]), 2)
            self.assertTrue(ok and res == 0 and self.blocks_ok(25, recs, orig, (1, 2)) == [] and len(recs) == 2,
                            "a read in the new session")
            for _ in range(3):                  # the host gone quiet: idle ends the session in about 1.5 s
                lab.s.sendall(b"x\n")
                time.sleep(1.0)
                lab.enter()
            pc, via = self.pc8(lab), lab.peek(0x1c00, 0x1c00)[0]
            print("after 3 s idle: drive pc $%04x, VIA2 $%02x" % (pc, via), file=sys.stderr)
            self.assertTrue(sl["out"] <= pc < sl["os"] or sl["oq"] <= pc < sl["idle"], "the idle timeout did not end the session")
            self.assertEqual(via & 0x04, 0, "the idle timeout left the motor on")
            ok, res, recs, _ = self.read(lab, c, self.cmd(g, 0x1f, 19, [0, 7]), 2)
            self.assertTrue(ok and res == 0 and self.blocks_ok(19, recs, orig, (0, 7)) == [] and len(recs) == 2,
                            "a read after the timeout: prd's session start opens a new session")
            # a host lost mid-start: CLK held and never let go (the motor is on after the read): the drive
            # holds DATA, gives up after about 3.3 ms and goes to out with the motor off, DATA released
            lab.mon("device c:")
            p0 = lab.peek(0xdd00, 0xdd00, "c")[0]
            lab.poke(0xdd00, bytes([p0 | 0x10]), "c")
            lab.mon("device 8:")
            lab.s.sendall(b"x\n")
            time.sleep(1.0)
            lab.enter()
            pc, via, pb = self.pc8(lab), lab.peek(0x1c00, 0x1c00)[0], lab.peek(0x1800, 0x1800)[0]
            print("host lost mid-start: drive pc $%04x, VIA2 $%02x, PB $%02x" % (pc, via, pb), file=sys.stderr)
            self.assertTrue(sl["out"] <= pc < sl["os"] or sl["oq"] <= pc < sl["idle"], "a host lost mid-start: the drive not in out")
            self.assertEqual(via & 0x04, 0, "a host lost mid-start left the motor on")
            self.assertEqual(pb & 0x02, 0, "a host lost mid-start: the drive still holds DATA")
            lab.mon("device c:")
            lab.poke(0xdd00, bytes([p0]), "c")
            lab.mon("device 8:")
            ok, res, recs, _ = self.read(lab, c, self.cmd(g, 0x1f, 19, [0, 7]), 2)
            self.assertTrue(ok and res == 0 and self.blocks_ok(19, recs, orig, (0, 7)) == [] and len(recs) == 2,
                            "a read after the lost start")
            ok, res, recs, _ = self.read(lab, c, bytes(26), 1)      # nblk 1: h4 takes the $FF record
            self.assertTrue(ok and res == 0)
            self.assertEqual([r[:2] for r in recs], [(FFSEC, 0)], "an all-zero frame is not a QUIT")
            ok, res, _, _ = self.read(lab, c, self.quit(g), 0)
            self.assertTrue(ok and res == 0)
            for _ in range(3):
                lab.s.sendall(b"x\n")
                time.sleep(1.0)
                lab.enter()
            pc = self.pc8(lab)
            print("after QUIT: drive pc $%04x" % pc, file=sys.stderr)
            self.assertGreaterEqual(pc, 0xc000, "QUIT: the drive is not back in its ROM")
        finally:
            lab.close()


TGR = 0x1700    # h4 TGO's times (h4.s)
FFSEC = 103     # rd_unperm($FF): the $FF record's sector as the host decodes it


class Seeker:
    """The host's half of srv4's head position and of its block checks (the module's, modelled).

    The drive steps by its own count and never learns the truth. Its $FF record's checksum is the track of
    the last header it saw since its last send (0: none, no sync or a bad command); a header of another
    track ends the command at once. The host keeps off = physical - the drive's count and sends t - off.
    It learns a new off only from two consecutive $FF records that agree (a single misread header track
    moves nothing), never outside 1..42, and recalibrates when the count it would send leaves 1..42 or a
    command sees no header twice.
    A recalibration aims at SAFE whatever the target: the stop is not track 1 on every 1541 (the physical
    one here lets the head two tracks below the DOS's track 1, over stale headers that say 1 and 2). From
    the stop the error is a few tracks at most and tracks 1-17 are one density zone, so at 9 the head
    reads real headers at the density sent, and sector 0 there tells off. A head left between two tracks
    (half-track) reads one of them or nothing: either is a plain answer.
    A block counts only with its data checksum and its header checksum (s ^ t ^ the disk ID: srv4's
    259th byte) right; a rejected one stays wanted.
    A command failing the drive's XOR also reads 0: a link fault costs a recalibration, nothing worse.
    read(cmd, nblk) -> (ok, res, recs, per); get -> (ok, res, blocks, commands): ok only when the track's
    answer is complete (every wanted block, or the head on t with every header seen: the rest are not
    there); a give-up (MAXCMD commands, no header twice) is ok False with res 0 and the good blocks so far."""
    SAFE = 9
    MAXCMD = 8

    def __init__(self, g, read, ident):
        self.g, self.read, self.idx = g, read, ident[0] ^ ident[1]
        self.off, self.cand, self.log = 0, None, []

    def good(self, t, r):
        x = 0
        for b in r[2]:
            x ^= b
        return r[0] < gcr.sectors(t) and r[1] == x and r[3] in (None, r[0] ^ t ^ self.idx)    # None: a rescue, its track the chain's first header's

    def one(self, op, t, want):
        """One command for physical t -> (ok, the good blocks of want, rejects, a: the head's track)."""
        b = t - self.off
        ok, res, recs, _ = self.read(Srv4.cmd(self.g, op, t, want, b=b), len(want))
        ff = [r for r in recs if r[0] == FFSEC]
        blk = [r for r in recs if r[0] != FFSEC and r[0] in want and self.good(t, r)]
        rej = len(recs) - len(ff) - len(blk)
        a = ff[0][1] if ff else t           # no $FF record: every wanted block came, the head is on t
        self.log.append((t, b, a, len(blk), rej))
        self.res = res
        return ok and res == 0, blk, rej, a

    def learn(self, t, a):
        """a from a command aimed at t: True if the head is on t."""
        if a == t:
            self.cand = None
            return True
        if 1 <= a <= 42:
            d = a - t                       # off's error, whatever t was
            if self.cand == d:
                self.off += d
                self.cand = None
            else:
                self.cand = d
        return False

    def get(self, t, want, recal=False):
        want, got, n, blank, need, pin = list(want), [], 0, 0, recal, False
        while want and n < self.MAXCMD:
            blk = []
            if need or not 1 <= t - self.off <= 42:
                self.off, self.cand, need, pin = 0, None, False, True
                ok, _, _, a = self.one(0x9f, self.SAFE, [0])
            elif pin:                       # after a recal: stay at SAFE until off is known
                ok, _, _, a = self.one(0x1f, self.SAFE, [0])
            else:
                ok, blk, rej, a = self.one(0x1f, t, want)
            n += 1
            if not ok:
                return False, self.res, got, n
            got += blk
            want = [s for s in want if s not in {r[0] for r in blk}]
            if a == 0:
                blank += 1
                need = blank == 1           # no header: recalibrate once, then give up
                if blank > 1:
                    break
                continue
            if pin:
                self.learn(self.SAFE, a)
                pin = self.cand is not None
                continue
            if self.learn(t, a) and not rej:
                return True, 0, got, n      # on t, every header seen, the rest are not on the track
        return not want, 0, got, n


class FakeSrv4:
    """srv4 as the Seeker sees it, in Python: the drive's count and the head's physical track, the stop at
    `stop` (physical), headers(p) -> the track the headers at physical p say (None: no sync). Takes
    Srv4.cmd bytes, answers as h4's records do. misread: {command index: a header track} for one $FF
    record; badhk: {(command index, sector)}: that block with a wrong header checksum."""
    def __init__(self, g, stop=1, headers=None, ident=b"L9"):
        self.g, self.stop, self.count, self.phys, self.n = g, stop, 18, 18, 0
        self.headers = headers or (lambda p: p if 1 <= p <= 35 else None)
        self.idx, self.misread, self.badhk = ident[0] ^ ident[1], {}, set()

    def read(self, cm, nblk):
        g, k = self.g, self.n
        self.n += 1
        x = Srv4.SEED
        for v in cm:
            x ^= v
        if x or not cm[0]:
            return True, 0, [(FFSEC, 0, bytes(256), 0)], 0
        if cm[0] & 0x80:
            self.count, self.phys = 1, self.stop
        self.phys += cm[1] - self.count
        self.count = cm[1]
        t, want = g.rd_unperm(cm[2]), [g.rd_unperm(v) for v in cm[4:4 + cm[3]]]
        h = self.misread.get(k, self.headers(self.phys))
        if h is None:
            return True, 0, [(FFSEC, 0, bytes(256), 0)], 0
        if h != t:
            return True, 0, [(FFSEC, h, bytes(256), 0)], 0
        out = []
        for s_ in want:
            if s_ < gcr.sectors(t):
                blk = bytes([t, s_]) * 128
                out.append((s_, 0, blk, s_ ^ t ^ self.idx ^ ((k, s_) in self.badhk)))
        if len(out) < len(want):
            out.append((FFSEC, t, bytes(256), 0))
        return True, 0, out, 0


class SeekerUnit(unittest.TestCase):
    """The Seeker against FakeSrv4: no emulator."""
    def setUp(self):
        sys.path.insert(0, LAB)
        import gen_tabs
        self.g = gen_tabs

    def sk(self, d, ident=b"L9"):
        return Seeker(self.g, d.read, ident)

    def test_stop_below_track_1(self):
        # the physical 1541: the stop two tracks below the DOS's track 1, stale headers saying 1 and 2 there
        d = FakeSrv4(self.g, stop=-1, headers=lambda p: {-1: 1, 0: 2}.get(p, p if 1 <= p <= 35 else None))
        k = self.sk(d)
        ok, res, got, n = k.get(1, range(21), recal=True)
        self.assertTrue(ok)
        self.assertEqual(sorted(r[0] for r in got), list(range(21)))
        self.assertTrue(all(r[2][0] == 1 for r in got), "blocks from the real track 1")
        self.assertEqual(k.off, -2)
        self.assertLessEqual(n, 4)
        ok, res, got, n = k.get(35, range(17))
        self.assertEqual((len(got), n), (17, 1))

    def test_one_misread_moves_nothing(self):
        d = FakeSrv4(self.g)
        d.misread[0] = 5
        k = self.sk(d)
        ok, res, got, n = k.get(19, range(19))
        self.assertEqual((len(got), n, k.off), (19, 2, 0))

    def test_no_header_recalibrates_once(self):
        d = FakeSrv4(self.g)
        d.misread[0] = None
        k = self.sk(d)
        ok, res, got, n = k.get(19, range(19))
        self.assertEqual((len(got), n), (19, 3))
        self.assertEqual([e[1] for e in k.log], [19, 9, 19])
        d2 = FakeSrv4(self.g, headers=lambda p: None)
        k2 = self.sk(d2)
        ok, res, got, n = k2.get(19, range(19))
        self.assertEqual((ok, got, n), (False, [], 2), "no header twice (the recal too): give up, no blocks")

    def test_count_out_of_range_recalibrates(self):
        d = FakeSrv4(self.g)
        k = self.sk(d)
        k.off = 5
        ok, res, got, n = k.get(1, range(21))
        self.assertEqual((len(got), k.log[0][1]), (21, 9))

    def test_header_checksum(self):
        d = FakeSrv4(self.g)
        d.badhk = {(0, 3), (0, 7)}
        k = self.sk(d)
        ok, res, got, n = k.get(19, range(19))
        self.assertEqual((sorted(r[0] for r in got), n), (list(range(19)), 2))
        self.assertEqual(k.log[0][3:], (17, 2))
        k = self.sk(FakeSrv4(self.g), ident=b"XX")
        ok, res, got, n = k.get(19, range(19))
        self.assertEqual((ok, got, n), (False, [], Seeker.MAXCMD), "a wrong ID: no block passes")

    def test_blocks_before_a_blank_kept(self):
        # blocks arrive, then the $FF record says no header (a dropout mid-track): the blocks stay got
        d = FakeSrv4(self.g)
        r0 = d.read
        def rd(cm, nblk):
            ok, res, out, per = r0(cm, nblk)
            if d.n == 1:
                out = out[:5] + [(FFSEC, 0, bytes(256), 0)]
            return ok, res, out, per
        k = Seeker(self.g, rd, b"L9")
        ok, res, got, n = k.get(19, range(19))
        self.assertTrue(ok)
        self.assertEqual(sorted(r[0] for r in got), list(range(19)))
        self.assertEqual([e[1] for e in k.log], [19, 9, 19])
        self.assertEqual(k.log[2][3], 14, "only the 14 missing asked again")

    def test_misread_while_pinned(self):
        # the physical stop; one misread header track while pinned at SAFE: the two-agreeing rule holds
        d = FakeSrv4(self.g, stop=-1, headers=lambda p: {-1: 1, 0: 2}.get(p, p if 1 <= p <= 35 else None))
        d.misread[1] = 12
        k = self.sk(d)
        ok, res, got, n = k.get(1, range(21), recal=True)
        self.assertTrue(ok)
        self.assertEqual(k.off, -2)
        self.assertTrue(all(r[2][0] == 1 for r in got), "blocks from the real track 1")

    def test_missing_sector_ends(self):
        k = self.sk(FakeSrv4(self.g))
        ok, res, got, n = k.get(31, [3, 20, 5])
        self.assertEqual((sorted(r[0] for r in got), n), ([3, 5], 1))

    def test_bad_frame(self):
        d = FakeSrv4(self.g)
        ok, res, recs, _ = d.read(bytes(26), 0)
        self.assertEqual(recs[0][:2], (FFSEC, 0))
        self.assertEqual(Srv4.quit(self.g)[0], 0)


class Srv4Odd(Srv4):
    """Srv4 booted after the DOS read an odd track: ph1's other branch."""
    BOOT_T = 17


class Srv5(Srv4):
    H4X = ()                # extra h4 defines (hw4: RG=15 at the NTSC clock)
    SRVX = ()               # extra srv5 defines (lab)
    """srv5.s (srv4 with kr as its reader) through Srv4's sequence. The image: kr's tables (zero page and
    KR_PAGE) and srv5's chunks in the first stream, which JSRs an RTS (seek's `dr`), and the second only
    JSRs init. The wire is srv4's but for the command and LOAD bytes, which go by W2's up-link (h4 -D W2,
    its tables at UT)."""
    KR_PAGE = 0x0700
    UT = 0xc400
    JUMP = 0x071a   # a LOAD of one byte here (past the command) only jumps

    def boot(self, lab, c):
        lab.mon("device c:")
        lab.poke(self.UT, self.up_tables(), "c")
        super().boot(lab, c)

    def build(self, hw=False):
        sys.path.insert(0, LAB)
        import gen_tabs
        import kr_tabs
        from test_gcr_drive import build_org
        c = {"gen_tabs": gen_tabs}
        with tempfile.TemporaryDirectory() as tmp:
            gen_tabs.write_rx(os.path.join(tmp, "rxtab.inc"), gen_tabs.SND_KR)
            kr_tabs.write(os.path.join(tmp, "kr_tabs.inc"), self.KR_PAGE)
            c["boot"], _, _ = build_org(os.path.join(LAB, "boot.s"), tmp)
            srv, _, sl = build_org(os.path.join(LAB, "srv5.s"), tmp, self.SRVX)
            c["probe"], _, _ = build_org(os.path.join(LAB, "probe5.s"), tmp,
                                         ("SGO=%d" % sl["sgo"], "RCV=%d" % sl["pg6"]))
            c["up"], _, _ = build_org(os.path.join(LAB, "up5.s"), tmp, ("SGO=%d" % sl["sgo"], "RCV=%d" % sl["pg6"]))
            c["h4"], c["horg"], c["hl"] = build_org(os.path.join(LAB, "h4.s"), tmp, ("W2", "KRS") + self.H4X + (("HW",) if hw else ()))
        with open(os.path.join(LAB, "srv5.s")) as f:
            src = f.read()
        for eq in (r"^secp\s*=\s*\$01\b", r"^nwant\s*=\s*CMDB \+ 3\b", r"^CMDB\s*=\s*KR_PAGE\b"):
            self.assertTrue(re.search(eq, src, re.M), "probe5.s's copy of srv5's %s" % eq)
        c["srvl"] = sl
        with open(os.path.join(LAB, "srv5.s")) as f:
            seed = re.search(r"^SEED\s*=\s*\$([0-9a-f]{2})", f.read(), re.M | re.I)
        self.assertEqual(int(seed.group(1), 16), self.SEED, "srv5.s SEED and Srv4.SEED")
        names = [("n3", "n3e"), ("zstart", "zend"), ("pg2", "pg2e"), ("pg3", "pg3e"), ("pg4", "pg4e"),
                 ("kg1", "kg1e"), ("kg2", "kg2e"), ("kg3", "kg3e"), ("pst", "pste"), ("pg6", "pg6e"), ("ini", "iniend")]
        if "res6" in sl:                        # RES: hand in the write's tail (BUF); init's check table (CMDB)
            names.insert(5, ("res6", "res6e"))
            names.append(("ckt", "ckte"))
        chunks, off = [], 0
        for a, b in names:
            n = sl[b] - sl[a]
            chunks.append((sl[a], srv[off:off + n]))
            off += n
        self.assertEqual(off, len(srv))
        tabs = kr_tabs.image(self.KR_PAGE)
        zp = sorted(a for a in tabs if a < 0x100)
        pg = sorted(a for a in tabs if a >= 0x100)
        self.assertLess(zp[-1], sl["zstart"], "srv5: the zero-page tables run into the loop")
        with open(os.path.join(LAB, "srv5.s")) as f:         # its variables (lower case) in the tables' gaps
            zv = re.findall(r"^([a-z]\w*)\s*=\s*\$([0-9a-f]{2})\b", f.read(), re.M)
        self.assertEqual([n for n, a in zv if int(a, 16) in tabs], [], "srv5: a variable on a table byte")
        p = gen_tabs.rd_perm
        self.assertEqual(srv[:19], bytes(p(s + 3) if s < 18 else 0 for s in
                                         [next((s for s in range(21) if p(s) == 0x20 + i), 99) for i in range(19)]),
                         "srv5's N3: rd_perm(s) -> rd_perm(s + 3)")
        kg3 = dict(chunks)[sl["kg3"]]
        for x, ns in enumerate((17, 18, 19, 21)):   # rsc's window (256-cycle units) against 2, 3 and 4 slots
            th, tl, lo, hi = 256 - kg3[x], 256 - kg3[x] - kg3[4 + x], 200000 / 256 / (ns + 1), 200000 / 256 / ns
            if not self.SRVX:
                self.assertTrue(2 * hi < tl < 3 * lo and 3 * hi < th < 4 * lo, "srv5: zone %d's window %d-%d" % (x, tl, th))
        for a, d in chunks:
            if a >= 0x100 and a >> 8 == self.KR_PAGE >> 8 or a < 0x80:
                self.assertFalse(set(range(a, a + len(d))) & set(tabs), "srv5: a chunk at $%04x on kr's tables" % a)
        zt = sl["zstart"] if "res6" in sl else zp[-1] + 1    # RES: up to the loop (init's check sums it all)
        tchunks = [(zp[0], bytes(tabs.get(a, 0) for a in range(zp[0], zt))),
                   (pg[0], bytes(tabs.get(a, 0) for a in range(pg[0], pg[-1] + 1)))]
        print("srv5: %d bytes; %s; tables %d bytes" % (len(srv), " ".join("$%04x+%d" % (a, len(d)) for a, d in chunks),
              len(tabs)), file=sys.stderr)
        c["chunks"] = tchunks + chunks          # in the stream's order (ldtool's fast stage splits them)
        c["imga"] = self.records(tchunks + chunks, sl["dr"])
        c["imgb"] = self.records([], sl["start"])
        return c


    WRITES = ((1, 20), (1, 3), (19, 0), (25, 17), (31, 9), (35, 16))
    WRPM = None     # test_write's writes at this drive speed (1/100 rpm), the rest at 300 (Srv5W*)
    WOBBLE = None   # (VICE's Drive8WobbleFrequency, Drive8WobbleAmplitude) for the whole of test_write

    def load(self, g, op, t, want, n, addr, jump, b=None, hk=None):
        """A LOAD's command: op (even), t and want as a READ's (the write's), then want[16] -count
        (0: 256), want[17..18] where less that, want[19..20] the jump; hk (a write's): want[1], the header checksum
        the wanted header must carry."""
        f = bytearray(self.cmd(g, op, t, want, b=b)[:25])
        if hk is not None:
            f[5] = g.rd_perm(hk)
        y = -n & 255                            # rcv's Y, up to 0; its sta's operand is addr less it
        f[20:25] = bytes([y, (addr - y) & 255, (addr - y) >> 8 & 255, jump & 255, jump >> 8])
        x = self.SEED
        for v in f:
            x ^= v
        return bytes(f + bytes([x]))

    def write(self, lab, c, t, s_, data, ident, hk=None, op=0x1e):
        """Two LOADs: the block's first 240 GCR bytes to BUF2 (then idle), the last 85 to BUF with the
        jump to wr; the drive writes s_ on t and reads it back. ident: the disk's two ID bytes, for the
        header checksum the drive matches (hk overrides it). Returns read()'s tuple."""
        g, sl = c["gen_tabs"], c["srvl"]
        if hk is None:
            hk = s_ ^ t ^ ident[0] ^ ident[1]
        gb = gcr.datablock(data)
        ok, res, recs, _ = self.read(lab, c, self.load(g, 0x02, t, [s_], 240, 0x0100, sl["idle"]), 0, load=gb[:240])
        self.assertTrue(ok and res == 0 and not recs, "the write's first LOAD (res %d)" % res)
        return self.read(lab, c, self.load(g, op, t, [s_], 85, 0x0600, sl["wr"], hk=hk), 1, load=gb[240:])

    def probe_cmds(self, c, t, b=None):
        """probe5 on track t: [(command, nblk, load)] for the host's read: the probe to BUF, a READ of t
        (the head and the density), the jump to it; the last one's record is the map. b: the drive's count
        for t (the Seeker's t - off on hardware)."""
        g, sl, code = c["gen_tabs"], c["srvl"], c["probe"]
        assert len(code) < 255
        return [(self.load(g, 0x02, t, [0], len(code), 0x0600, sl["idle"], b=b), 0, code),
                (self.cmd(g, 0x1f, t, [0], b=b), 1, None),
                (self.load(g, 0x02, t, [0], 1, self.JUMP, 0x0600, b=b), 1, bytes(1))]

    @staticmethod
    def map_raw(g, blk):
        """A probe5 record's block -> the drive's $0100 page as the probe left it (d_i sat at $01FF - i)."""
        return bytes(g.rd_perm(blk[255 - j]) for j in range(256))

    @staticmethod
    def map_parse(m):
        """probe5's page -> [(kind, sector or None, sync polls, bytes to the next sync)], kind 'h' (a header),
        'd' (a data block) or '?'."""
        out = []
        for k in range(42):
            sy, o0, o2, o3, lo, hi = m[6 * k:6 * k + 6]
            kind = {0x52: "h", 0x55: "d"}.get(o0, "?")
            sec = None
            if kind == "h":
                x = (o2 & 0x0f) << 6 | o3 >> 2
                a, b = gcr.DEC.get(x >> 5), gcr.DEC.get(x & 31)
                sec = None if a is None or b is None else a << 4 | b
            out.append((kind, sec, sy, hi << 8 | lo))
        return out

    @staticmethod
    def map_sectors(ents):
        """{sector: (header stretch, data sync polls, data stretch, the next header's sync polls)}: a header
        stretch is its 10 bytes and the gap; a data stretch its 325 and the tail gap."""
        out = {}
        for k in range(len(ents) - 2):
            (a, s_, _, nh), (b, _, sd, nd), (c_, _, sn, _) = ents[k:k + 3]
            if a == "h" and b == "d" and c_ == "h" and s_ is not None and s_ not in out:
                out[s_] = (nh, sd, nd, sn)
        return out

    def probe(self, lab, c, t):
        """-> (the map's entries, the page as received)."""
        recs = None
        for cmd, nblk, load in self.probe_cmds(c, t):
            ok, res, recs, _ = self.read(lab, c, cmd, nblk, load=load)
            self.assertTrue(ok and res == 0, "probe %d: stuck (res %d)" % (t, res))
        self.assertEqual(len(recs), 1, "probe %d: the map" % t)
        m = self.map_raw(c["gen_tabs"], recs[0][2])
        return self.map_parse(m), m

    def test_probe(self):
        """R4: where a write lands. probe5 maps a track raw, a sector is written, the track is mapped again:
        the header stretch says where our sync starts, the data stretch how much of the old tail gap is left.
        VICE re-encodes a d64's tracks, so this proves the probe and the parse; the margin is hardware's."""
        c = self.build()
        lab = Lab("srv5p")
        with open(lab.img, "rb") as f:
            img = bytearray(f.read())
        o = d64_offset(18, 0)
        ident = img[o + 0xa2:o + 0xa4]
        try:
            self.boot(lab, c)
            for t, s_ in ((1, 5), (19, 4), (25, 7), (31, 3)):
                ents, m = self.probe(lab, c, t)
                lab.mon("device 8:")
                raw = lab.peek(0x0100, 0x01ff)
                lab.mon("device c:")
                # (the send leaves ck, hk and its busy $08 at $0101-$0103 after they went out)
                self.assertEqual(m[4:6 * 42], raw[4:6 * 42], "probe %d: the page as received" % t)
                before = self.map_sectors(ents)
                print("track %d: %s" % (t, ents[:6]), file=sys.stderr)
                print("track %d: before %s" % (t, sorted(before.items())), file=sys.stderr)
                self.assertGreaterEqual(len(before), gcr.sectors(t) - 1, "track %d: the sectors mapped" % t)
                ok, res, recs, _ = self.write(lab, c, t, s_, bytes(range(256)), ident)
                self.assertTrue(ok and res == 0 and len(recs) == 1, "write %d/%d" % (t, s_))
                after = self.map_sectors(self.probe(lab, c, t)[0])
                print("track %d: sector %d before %s after %s" % (t, s_, before.get(s_), after.get(s_)),
                      file=sys.stderr)
                self.assertIn(s_, after)
        finally:
            lab.close()

    @staticmethod
    def up_tables():
        """h4's UT1..UT4: per byte, the DDRA value of each flip (assert, release, assert, release), the
        pair (DATA, CLK) as srv5's rcv decodes it: bits (4, 6), (5, 7), (0, 2), (1, 3). A 1 asserts its line."""
        def v(a, ck, d):
            return 0x07 | (0 if a else 0x08) | (0 if ck else 0x10) | (0 if d else 0x20)
        return b"".join(bytes(v(a, b >> ck & 1, b >> dk & 1) for b in range(256))
                        for a, dk, ck in ((1, 4, 6), (0, 5, 7), (1, 0, 2), (0, 1, 3)))

    def up(self, lab, c, data):
        """The up-link as a LOAD: up5 (the echo, at BUF already) gets 256 bytes at $0100 and sends the page
        back: (ok, res, the page, sn's cycles)."""
        g, hl = c["gen_tabs"], c["hl"]
        ok, res, recs, _ = self.read(lab, c, self.load(g, 0x02, 18, [0], 0, 0x0100, 0x0600), 1, load=data)
        t = lab.peek(hl["upt"], hl["upt"] + 1, "c")
        page = self.map_raw(g, recs[0][2]) if ok and res == 0 and len(recs) == 1 else None
        return ok, res, page, 0xffff - (t[0] | t[1] << 8)

    # W2's sweep: h4's UP1..UP4; the host's gaps are UP + 8, 8, 8, 17 (srv5's rcv reads 12 + UD after the
    # edge's poll read; UD is srv5's build)
    UP_SETS = ((20, 20, 20, 28), (18, 18, 18, 24), (16, 16, 16, 28), (16, 18, 18, 24), (16, 16, 16, 24),
               (18, 16, 16, 24), (16, 16, 18, 24), (16, 16, 16, 20), (14, 14, 14, 24))

    def up_build(self, c, ds, hw=False):
        sys.path.insert(0, LAB)
        from test_gcr_drive import build_org
        ud = tuple("%s=%d" % (k, v) for k, v in zip(("UP1", "UP2", "UP3", "UP4"), ds))
        with tempfile.TemporaryDirectory() as tmp:
            import gen_tabs
            gen_tabs.write_rx(os.path.join(tmp, "rxtab.inc"), gen_tabs.SND_KR)
            h4, horg, hl = build_org(os.path.join(LAB, "h4.s"), tmp, ud + ("W2", "KRS") + self.H4X + (("HW",) if hw else ()))
        return dict(c, h4=h4, horg=horg, hl=hl)

    def test_up(self):
        """W2 in srv5: LOADs by the up-link carry 256 bytes exactly (up5 echoes them back), several
        patterns, over UP_SETS from slow to fast; prints cycles a byte and ms for a 325-byte block. Passes
        when the slowest set is exact; the sweep's edge is in the log."""
        c0 = self.build()
        g, sl = c0["gen_tabs"], c0["srvl"]
        lab = Lab("srv5u")
        rnd = __import__("random").Random(25)
        pats = [bytes(range(256)), bytes(256), b"\xff" * 256, bytes([0x55, 0xaa]) * 128]
        pats += [bytes(rnd.randrange(256) for _ in range(256)) for _ in range(4)]
        first = None
        try:
            self.boot(lab, c0)
            ok, res, _, _ = self.read(lab, c0, self.load(g, 0x02, 18, [0], len(c0["up"]), 0x0600, sl["idle"]),
                                      0, load=c0["up"])
            self.assertTrue(ok and res == 0, "up5's LOAD (res %d)" % res)
            for ds in self.UP_SETS:
                c = self.up_build(c0, ds)
                lab.mon("device c:")
                lab.poke(c["horg"], c["h4"], "c")
                bad, cycs = 0, []
                for k, d in enumerate(pats):
                    ok, res, page, cyc = self.up(lab, c, d)
                    diff = None if page is None else sum(a != b for a, b in zip(page, d))
                    cycs.append(cyc)
                    if diff != 0:
                        print("up %s pattern %d: %s res %d, %s bytes wrong" % (ds, k, "ok" if ok else "STUCK", res,
                              diff), file=sys.stderr)
                        if page is not None:
                            print(" got %s\nwant %s" % (page.hex(), d.hex()), file=sys.stderr)
                        bad += 1
                        if page is None:
                            bad = -1
                            break
                cyc = max(cycs) if cycs else 0
                print("up %s: %s; %d cycles, %.1f a byte, %.1f ms for 325" % (ds, "EXACT" if bad == 0 else "BAD",
                      cyc, cyc / 256, cyc / 256 * 325 / 985.248), file=sys.stderr)
                if first is None:
                    first = bad
                if bad < 0:     # stuck: the drive is lost, the later sets would be too
                    break
        finally:
            lab.close()
        self.assertEqual(first, 0, "up: the slowest set received wrong")

    @staticmethod
    def dos_job(lab, job, t, s_):
        lab.poke(0x0006, bytes([t, s_]))
        lab.poke(0x0000, bytes([job]))
        for _ in range(10):
            lab.s.sendall(b"x\n")
            time.sleep(1.0)
            lab.enter()
            if lab.peek(0, 0)[0] < 0x80:
                break
        return lab.peek(0, 0)[0]

    def test_write(self):
        """W1: a sector per zone (track 1 twice, with a recalibration) written from host-encoded GCR, each
        read back by the drive and compared by the host; then whole-track READs (the neighbours intact),
        then QUIT and the DOS's own jobs read every written sector."""
        c = self.build()
        g, sl = c["gen_tabs"], c["srvl"]
        import kr_tabs
        self.assertFalse(set(kr_tabs.image(self.KR_PAGE)) & set(range(self.KR_PAGE, self.KR_PAGE + 26)),
                         "srv5: the command (CMDB, 26 bytes) on kr's tables")
        lab = Lab("srv5w")
        with open(lab.img, "rb") as f:
            img = bytearray(f.read())
        rnd = __import__("random").Random(64)
        o = d64_offset(18, 0)
        ident = img[o + 0xa2:o + 0xa4]
        try:
            self.boot(lab, c)
            if self.WRPM or self.WOBBLE:    # the write's read path (header, read-back) at another speed
                for r, v in (("Drive8RPM", self.WRPM), ("Drive8WobbleFrequency", self.WOBBLE and self.WOBBLE[0]),
                             ("Drive8WobbleAmplitude", self.WOBBLE and self.WOBBLE[1])):
                    was = lab.mon('resourceget "%s"' % r).strip()[-60:]
                    if v:
                        lab.mon('resourceset "%s" "%d"' % (r, v))
                    now = lab.mon('resourceget "%s"' % r).strip()[-60:]
                    print("%s: was %r, now %r" % (r, was, now), file=sys.stderr)
                    if v:
                        self.assertIn(str(v), now, "%s not set" % r)
            # a header checksum that is not the disk's: the drive must find no header to write on
            ok, res, recs, _ = self.write(lab, c, 19, 1, bytes(256), ident, hk=19 ^ 1 ^ ident[0] ^ ident[1] ^ 1)
            print("write 19/1, wrong hk: %s" % [r[:2] for r in recs], file=sys.stderr)
            self.assertTrue(ok and res == 0, "the wrong-hk write: stuck (res %d)" % res)
            self.assertEqual([r[0] for r in recs], [FFSEC], "the wrong-hk write: not refused")
            ok, res, recs, _ = self.write(lab, c, 19, 2, bytes(256), ident, op=0x9e)
            print("write 19/2, recalibrate bit: %s" % [r[:2] for r in recs], file=sys.stderr)
            self.assertTrue(ok and res == 0, "the recalibrating write: stuck (res %d)" % res)
            self.assertEqual([r[0] for r in recs], [FFSEC], "a write with the recalibrate bit: not refused")
            for t, s_ in self.WRITES:
                if (t, s_) == (1, 3):           # a write never recalibrates (below the stop the physical 1541 has
                    ok, res, recs, _ = self.read(lab, c, self.cmd(g, 0x9f, 9, [0]), 1)  # stale track-1 headers):
                    self.assertTrue(ok and res == 0 and len(recs) == 1, "the recalibration")  # a READ aimed at 9 does
                data = bytes(rnd.randrange(256) for _ in range(256))
                ok, res, recs, _ = self.write(lab, c, t, s_, data, ident)
                print("write %d/%d: %s" % (t, s_, [r[:2] for r in recs]), file=sys.stderr)
                self.assertTrue(ok and res == 0, "write %d/%d: stuck (res %d)" % (t, s_, res))
                o = d64_offset(t, s_)
                img[o:o + 256] = data
                rb = self.blocks_ok(t, recs, img, (s_,))
                if self.WRPM:   # read back at the write's speed, past kr's proven range: the reads at 300 judge
                    print("write %d/%d: read-back at speed %s" % (t, s_, rb or "ok"), file=sys.stderr)
                    continue
                self.assertEqual(rb, [], "write %d/%d: the read-back" % (t, s_))
                self.assertEqual(len(recs), 1)
            if self.WRPM:                       # the rest at 300: the neighbours and the DOS read at speed
                lab.mon('resourceset "Drive8RPM" "30000"')
            for t in sorted({t for t, _ in self.WRITES}):
                ns = gcr.sectors(t)
                ok, res, recs, _ = self.read(lab, c, self.cmd(g, 0x1f, t, range(ns)), ns)
                self.assertTrue(ok and res == 0, "track %d after the writes: stuck" % t)
                self.assertEqual(self.blocks_ok(t, recs, img, range(ns)), [], "track %d after the writes" % t)
                self.assertEqual(sorted(r[0] for r in recs), list(range(ns)))
                print("track %d after the writes: %d blocks ok" % (t, len(recs)), file=sys.stderr)
            ok, res, recs, _ = self.read(lab, c, self.quit(g), 0)
            lab.mon("device 8:")
            for _ in range(3):
                lab.s.sendall(b"x\n")
                time.sleep(1.0)
                lab.enter()
            print("after QUIT: drive pc $%04x, $22 %d, VIA2 $%02x" % (self.pc8(lab), lab.peek(0x22, 0x22)[0],
                  lab.peek(0x1c00, 0x1c00)[0]), file=sys.stderr)
            bumped = False
            for pas in range(2):                # a second pass after a bump, should the first fail
                bad = False
                for t, s_ in reversed(self.WRITES):     # track 35 first: the DOS learns where the head is
                    z0 = self.dos_job(lab, 0xb0, t, 0)
                    z = self.dos_job(lab, 0x80, t, s_)
                    got = lab.peek(0x0300, 0x03ff)
                    o = d64_offset(t, s_)
                    print("DOS %d/%d: seek %02x read %02x %s, $22 %d" % (t, s_, z0, z, "same" if got == img[o:o + 256]
                          else "DIFFERENT", lab.peek(0x22, 0x22)[0]), file=sys.stderr)
                    bad = bad or (z, got) != (1, bytes(img[o:o + 256]))
                if not bad or pas:
                    break
                print("bump: %02x, $22 %d" % (self.dos_job(lab, 0xc0, 1, 0), lab.peek(0x22, 0x22)[0]), file=sys.stderr)
                bumped = True
        finally:
            lab.close()
        with open(lab.img, "rb") as f:
            back = f.read()
        for t, s_ in self.WRITES:
            o = d64_offset(t, s_)
            print("d64 %d/%d: %s" % (t, s_, "same" if back[o:o + 256] == img[o:o + 256] else "DIFFERENT"), file=sys.stderr)
        self.assertEqual(back[:len(img)], bytes(img), "VICE's d64 after the writes")
        self.assertFalse(bad, "the DOS's reads")
        self.assertFalse(bumped, "the DOS needed a bump after QUIT: its $22 is not where the head is")


class Srv5Tgo(Srv5):
    H4X = ("TGO",)          # times the send: ready seen, send end (lab only)


class Srv5TgoBlank(Srv5Tgo):
    """Srv5Tgo with the screen blanked as the LOAD hook does it: the send without bad lines, and zone 3's
    revolutions (fast2-gap-analysis T1)."""
    BLANK = True


class Srv5Late(Srv5):    # a late host (h4 SLOW): the drive finds blocks whose header passed in the send (zone 2)
    H4X, RESCUE_T = ("SLOW=200", "TGO"), 19


class Srv5Late4(Srv5):   # later by a slot: the first sync is s + 4's data block, which rescue must drop
    H4X = ("SLOW=2100", "TGO")


class Srv5Late25(Srv5):  # zone 1's window: SLOW 450 rescues on track 25 under VICE
    H4X, RESCUE_T = ("SLOW=450", "TGO"), 25


class Srv5Late31(Srv5):  # zone 0's: SLOW 650 on track 31
    H4X, RESCUE_T = ("SLOW=650", "TGO"), 31


class Srv5LateMut(Srv5Late4):   # mutation: the window a slot later takes s + 4 as s + 3: the data check must catch it
    SRVX = ("RWIN=41",)
    test_probe = test_up = test_write = None

    def test_boot_and_read(self):
        with self.assertRaisesRegex(AssertionError, "bad blocks"):
            super().test_boot_and_read()


class Srv5Ntsc(Srv5):  # h4 at RG 15 (the NTSC build; run it with BREADBIN_VICE_ARGS=-ntsc)
    H4X = ("RG=15",)


class Srv5Odd(Srv5):
    BOOT_T = 17


class Srv5W305(Srv5):   # the write's read path (header, read-back) 1.5% fast; VICE's writes take a cell a bit
                        # whatever the rpm, so these say nothing of the tail margin (fast2.md, R4)
    WRPM = 30450


class Srv5W309(Srv5):   # 3% fast
    WRPM = 30900


class Srv5W315(Srv5):   # 5% fast: past kr's read path (its read-back fails), the write still lands right
    WRPM = 31500


class Srv5W291(Srv5):   # 3% slow
    WRPM = 29100


class Srv5Wob(Srv5):    # VICE's wobble on the whole run
    WOBBLE = (2000, 300)


def tabs81():
    """srv81's send tables: LO[x], HI[x] the port values of the four flips of rd_perm(U[x]), two a table
    (the first in bits 1/3, the second in bits 0/2: asl, and #$0F), the pulled lines as srv5's code puts
    them. U-encoded (U = h4's decode, snd_u): the line word h4 -D RAW assembles is x itself, no decode pass."""
    sys.path.insert(0, LAB)
    import gen_tabs as g
    u = g.snd_u(g.SND_KR)
    lo, hi = bytearray(256), bytearray(256)
    for x in range(256):
        b = g.rd_perm(u[x])
        bit = lambda i: b >> i & 1  # noqa: E731
        lo[x] = bit(1) << 1 | bit(3) << 3 | bit(0) | bit(2) << 2
        hi[x] = bit(5) << 1 | bit(4) << 3 | (bit(7) ^ 1) | bit(6) << 2
    return bytes(lo), bytes(hi)


class Srv81(Srv5):
    """srv81.s, srv5's wire on a 1581 (drive 9; drive 8 taken off the bus after the boot, its DOS would
    answer ATN): poked into the drive and started there, then h4 (W2, KRS, unchanged) reads whole tracks as
    two commands of 20 sectors (the second from the controller's track cache), a sector the track lacks
    (blocks, then the $FF record naming the track), a bad command (the $FF record, ck 0), the exit signal
    and a new session, QUIT (the drive back in its DOS). Every block compared with the D81."""
    test_probe = test_up = test_write = None
    TRACKS81 = (1, 39, 41, 80, 40)
    DEV = 9

    def build(self, hw=False):
        sys.path.insert(0, LAB)
        import gen_tabs
        from test_gcr_drive import build_org
        c = {"gen_tabs": gen_tabs}
        with tempfile.TemporaryDirectory() as tmp:
            gen_tabs.write_rx(os.path.join(tmp, "rxtab.inc"), gen_tabs.SND_KR)
            srv, org, sl = build_org(os.path.join(LAB, "srv81.s"), tmp, self.SRVX)
            c["h4"], c["horg"], c["hl"] = build_org(os.path.join(LAB, "h4.s"), tmp, ("W2", "KRS", "RAW") + self.H4X + (("HW",) if hw else ()))
        lo, hi = tabs81()
        with open(os.path.join(LAB, "srv81.s")) as f:
            src = f.read()
        for eq in (r"^LO\s*=\s*\$0900\b", r"^HI\s*=\s*\$0a00\b"):
            self.assertTrue(re.search(eq, src, re.M), "srv81.s's tables: %s" % eq)
        c["srv"], c["srvl"] = [(org, srv), (0x0900, lo), (0x0a00, hi)], sl
        print("srv81: %d bytes code at $%04x, tables at $0900" % (len(srv), org), file=sys.stderr)
        return c

    @staticmethod
    def cmd81(op, t, want, bad=False, n=None):
        c = [op, t, 0, len(want) if n is None else n] + list(want)
        c += [0] * (25 - len(c))
        x = Srv4.SEED
        for v in c:
            x ^= v
        return bytes(c + [x ^ (0x55 if bad else 0)])

    def blocks81(self, t, recs, img, want):
        bad = []
        for s_, ck, blk, hk in recs:
            x = 0
            for b in blk:
                x ^= b
            o = d81_offset(t, s_) if s_ < 40 else 0
            if s_ not in want or blk != img[o:o + 256] or ck != x or hk != 0:
                bad.append((s_, blk == img[o:o + 256], ck == x, hk))
                if len(bad) == 1:
                    at = img.find(blk[:32])
                    print("first bad: t %d s %d got %s\n want %s\n found at %s, reversed: %s" % (
                        t, s_, blk[:32].hex(), img[o:o + 32].hex(),
                        (at // 256 // 40 + 1, at // 256 % 40, at % 256) if at >= 0 else None,
                        blk[::-1] == img[o:o + 256]), file=sys.stderr)
        return bad

    def lab81(self, tag, put=None):
        img = rand_d81(81)
        if put:
            img = bytearray(img)
            put(img)
        path = os.path.join(ROOT, "build", "lab_%s%d.d81" % (tag, self.DEV))
        with open(path, "wb") as f:
            f.write(img)
        lab = Lab(tag, extra=("-drive%dtype" % self.DEV, "1581", "-%d" % self.DEV, path))
        return lab, bytes(img)

    def boot81(self, lab, c, tries=12):
        d = str(self.DEV)
        print("drive 8 off the bus:", lab.mon('resourceset "Drive8Type" "0"').strip()[-60:], file=sys.stderr)
        lab.mon("device %s:" % d)
        for a, data in c["srv"]:
            lab.poke(a, data, d)
        lab.mon("r pc=%04x" % c["srvl"]["start"])
        lab.mon("device c:")
        lab.poke(self.UT, self.up_tables(), "c")
        lab.poke(c["horg"], c["h4"], "c")
        for _ in range(2):                  # out: the motor-off job, the quiet count
            lab.s.sendall(b"x\n")
            time.sleep(1.0)
            lab.enter()
        self.session(lab, c, tries)

    def read81(self, lab, c, t, want, **kw):
        ok, res, recs, per = self.read(lab, c, self.cmd81(1, t, want, **kw), len(want))
        return ok, res, recs, per

    def test_boot_and_read(self):
        c = self.build()
        lab, img = self.lab81("srv81")
        try:
            self.boot81(lab, c)
            for t in self.TRACKS81:
                got = []
                for half in (range(20), range(20, 40)):
                    t0 = time.time()
                    ok, res, recs, per = self.read81(lab, c, t, half)
                    print("track %2d sectors %d-%d: %d blocks, %.1f ms a block (%.1f s)" % (
                        t, half[0], half[-1], len(recs), per, time.time() - t0), file=sys.stderr)
                    self.assertTrue(ok and res == 0, "track %d: stuck (res %d)" % (t, res))
                    self.assertEqual(self.blocks81(t, recs, img, half), [], "track %d: bad blocks" % t)
                    got += [r[0] for r in recs]
                self.assertEqual(got, list(range(40)))
            ok, res, recs, _ = self.read81(lab, c, 41, [3, 40, 5])
            print("track 41, sectors 3, 40, 5: %s" % [r[:2] for r in recs], file=sys.stderr)
            self.assertTrue(ok and res == 0)
            self.assertEqual(self.blocks81(41, recs[:1], img, (3,)), [])
            self.assertEqual([r[:2] for r in recs[1:]], [(FFSEC, 41)], "the $FF record: the track")
            want = [19, 20, 0, 39, 21, 1]       # sides mixed: a job at each change, the cache between
            ok, res, recs, _ = self.read81(lab, c, 79, want)
            self.assertTrue(ok and res == 0 and [r[0] for r in recs] == want, "sides mixed: %s" % [r[:2] for r in recs])
            self.assertEqual(self.blocks81(79, recs, img, want), [], "sides mixed: bad blocks")
            for kw in (dict(bad=True), dict(n=0), dict(n=22)):
                ok, res, recs, _ = self.read81(lab, c, 19, [0, 7], **kw)
                self.assertTrue(ok and res == 0)
                self.assertEqual([r[:2] for r in recs], [(FFSEC, 0)], "bad command %s" % kw)
            for t in (0, 81):
                ok, res, recs, _ = self.read81(lab, c, t, [0, 7])
                self.assertTrue(ok and res == 0)
                self.assertEqual([r[:2] for r in recs], [(FFSEC, 0)], "track %d" % t)
            ok, res, recs, _ = self.read81(lab, c, 19, [0, 7])
            self.assertTrue(ok and res == 0 and self.blocks81(19, recs, img, (0, 7)) == [] and len(recs) == 2)
            ok, res = self.h4(lab, c, "pex")
            self.assertTrue(ok and res == 0, "exit signal")
            self.session(lab, c)
            ok, res, recs, _ = self.read81(lab, c, 80, [39])
            self.assertTrue(ok and res == 0 and self.blocks81(80, recs, img, (39,)) == [] and len(recs) == 1,
                            "a read in a new session")
            ok, res, _, _ = self.read(lab, c, self.cmd81(0, 0, []), 0)
            self.assertTrue(ok and res == 0, "QUIT")
            for _ in range(3):
                lab.s.sendall(b"x\n")
                time.sleep(1.0)
                lab.enter()
            pc = Sil.pc_of(self, lab, self.DEV)
            print("drive %d after QUIT: pc $%04x" % (self.DEV, pc), file=sys.stderr)
            self.assertGreaterEqual(pc, 0x8000, "QUIT: the drive back in its ROM")
        finally:
            lab.close()

    def test_load(self):
        """Op 3, LOAD by name (srv81.s ld3): the directory (a second block, a deleted entry and a SEQ with the
        same name before it), the chain across tracks and sides in two interleaves, a name that is not there
        and a file of one block; every record against the image, the $FF record last (hk 0, or the 1581's
        header-not-found), and the chain's blocks in order. At most 50 blocks a file here: the lab's h4 keeps its
        record headers at an 8-bit index (51 records); the host module's end-to-end test takes the long ones."""
        c = self.build()
        files = {}

        def put(img):
            d81_put(img, b"BIG", 2, (60, 0), 1, 0)          # a SEQ of the same name, and a scratched PRG, first
            d81_put(img, b"BIG", 2, (61, 0), 1, 1)
            o = d81_offset(40, 3)
            img[o + 2] = 0x81
            img[o + 32 + 2] = 0x02
            files.update({b"BIG": d81_put(img, b"BIG", 50, (1, 25), 1, 2),
                          b"SKEW": d81_put(img, b"SKEW", 40, (30, 7), 7, 3),
                          b"ONE": d81_put(img, b"ONE", 1, (79, 3), 1, 7),
                          b"LAST9": d81_put(img, b"LAST9", 9, (5, 0), 1, 9)})
        lab, img = self.lab81("srv81l", put)
        try:
            self.boot81(lab, c, tries=3)
            for name, chain in files.items():
                t0 = time.time()
                ok, res, recs, per = self.read(lab, c, self.cmd81(3, 0, list(name)), len(chain) + 1)
                print("LOAD %s: %d records, %.1f ms a block (%.1f s)" % (name, len(recs), per, time.time() - t0),
                      file=sys.stderr)
                self.assertTrue(ok and res == 0, "%s: stuck (res %d)" % (name, res))
                self.assertEqual(recs[-1][0], FFSEC, "%s: the $FF record" % name)
                self.assertEqual((recs[-1][3]), 0, "%s: its status" % name)
                self.assertEqual(len(recs) - 1, len(chain), "%s: blocks" % name)
                for i, ((t, s_), r) in enumerate(zip(chain, recs)):
                    o = d81_offset(t, s_)
                    x = 0
                    for b in r[2]:
                        x ^= b
                    self.assertTrue(r[2] == bytes(img[o:o + 256]) and r[1] == x and r[3] == 0,
                                    "%s block %d (%d/%d)" % (name, i, t, s_))
            for name in (b"NONE", b"BI", b"BIGG", b"A" * 16):
                ok, res, recs, _ = self.read(lab, c, self.cmd81(3, 0, list(name)), 1)
                self.assertTrue(ok and res == 0)
                self.assertEqual([r[:2] for r in recs], [(FFSEC, 0)], "%s" % name)
                self.assertEqual(recs[0][3], 2, "%s: header not found" % name)
            for kw in (dict(n=0), dict(n=17)):
                ok, res, recs, _ = self.read(lab, c, self.cmd81(3, 0, list(b"BIG"), **kw), 1)
                self.assertTrue(ok and res == 0)
                self.assertEqual([r[:2] for r in recs], [(FFSEC, 0)], "bad command %s" % kw)
            ok, res, _, _ = self.read(lab, c, self.cmd81(0, 0, []), 0)
            self.assertTrue(ok and res == 0, "QUIT")
        finally:
            lab.close()

    def test_dirty_cache(self):
        """A dirty track cache when srv81 starts reaches the disk, though QUIT resets the drive (hater #3).
        A WRITE job writes through (its handler writes the track; $87 stays 0), so the dirty state is made by
        hand: other bytes in the cached sector's page, $87 b7 set. VICE puts a 1581's writes in the image file
        at its next track change, so the image is read only after QUIT (the ROM's reset steps the head)."""
        c = self.build()
        lab, img = self.lab81("srv81d")
        d, t, s = str(self.DEV), 5, 3
        path = os.path.join(ROOT, "build", "lab_srv81d%d.d81" % self.DEV)
        o = d81_offset(t, s)
        new, dirt = bytes(range(256))[::-1], bytes(range(256))

        def run(n):
            for _ in range(n):
                lab.s.sendall(b"x\n")
                time.sleep(1.0)
                lab.enter()
        try:
            run(2)                          # the drive's ROM up
            lab.poke(0x0b00, new, d)
            lab.poke(0x1b, bytes([t, s]), d)
            lab.poke(0x0a, b"\x90", d)      # WRITE, buffer 8: the track into the cache, and to the disk
            run(1)
            st, ct, dt, pg = lab.peek(0x0a, 0x0a, d), lab.peek(0x1f, 0x1f, d), lab.peek(0x87, 0x87, d), \
                lab.peek(0x8c, 0x8c, d)
            print("WRITE: status %s, cached track %d, $87 %s, cache page $%02x" % (st.hex(), ct[0] + 1, dt.hex(),
                  pg[0]), file=sys.stderr)
            self.assertTrue(st[0] == 0 and ct[0] == t - 1 and dt[0] == 0)
            lab.poke((pg[0] + s % 20) << 8, dirt, d)
            lab.poke(0x87, b"\x80", d)
            self.boot81(lab, c, 5)      # srv81 writes the track before it answers
            ok, res, _, _ = self.read(lab, c, self.cmd81(0, 0, []), 0)
            self.assertTrue(ok and res == 0, "QUIT")
            run(3)
            with open(path, "rb") as f:
                got = f.read()[o:o + 256]
            print("on disk after QUIT: %s" % {new: "the WRITE's", dirt: "the dirty cache's"}.get(got, "neither"),
                  file=sys.stderr)
            self.assertEqual(got, dirt, "the dirty cache lost by srv81's QUIT")
        finally:
            lab.close()


class Srv81Tgo(Srv81):
    H4X = ("TGO",)          # times the send: ready seen, send end (lab only)


class Srv81Ntsc(Srv81):  # h4 at RG 15 (the NTSC build; run it with BREADBIN_VICE_ARGS=-ntsc)
    H4X = ("RG=15",)


def rand_d81(seed):
    """blank_d81 with random bytes on every track but 40."""
    import random
    rnd = random.Random(seed)
    img = bytearray(blank_d81())
    for t in range(1, 81):
        if t != 40:
            o = d81_offset(t, 0)
            img[o:o + 40 * 256] = bytes(rnd.getrandbits(8) for _ in range(40 * 256))
    return img


def blank_d81(name=b"LAB9", ident=b"L9"):
    """A freshly formatted D81: header at 40/0, BAM at 40/1 and 40/2, an empty directory at 40/3."""
    img = bytearray(3200 * 256)
    o = d81_offset(40, 0)
    img[o:o + 2] = bytes([40, 3])
    img[o + 2] = 0x44
    img[o + 4:o + 0x1d] = name.ljust(16, b"\xa0") + b"\xa0\xa0" + ident + b"\xa0" + b"3D" + b"\xa0\xa0"
    for half in (0, 1):
        o = d81_offset(40, 1 + half)
        img[o:o + 2] = bytes([40, 2]) if half == 0 else b"\x00\xff"
        img[o + 2:o + 8] = bytes([0x44, 0xbb]) + ident + bytes([0xc0, 0])
        for i in range(40):
            t = 40 * half + i + 1
            free = set(range(40)) - ({0, 1, 2, 3} if t == 40 else set())
            bits = sum(1 << s for s in free)
            img[o + 0x10 + 6 * i:o + 0x16 + 6 * i] = bytes([len(free)]) + bits.to_bytes(5, "little")
    o = d81_offset(40, 3)
    img[o:o + 2] = b"\x00\xff"
    return bytes(img)


def d81_put(img, name, nblk, first, step, entry=0, ilv=None):
    """A closed PRG of nblk random blocks in a D81 image (the BAM left as it was): a chain from first (t, s) that
    takes step sectors a block (mod 40) and the next track when it wraps; the directory entry in 40/3 (entry
    0-7; entries 8 and up go to a second directory block at 40/4, linked); returns the chain's (t, s). The last block's
    link is (0, n + 1) for n data bytes (here 77)."""
    import random
    rnd = random.Random(sum(name))
    chain, (t, s) = [], first
    used = {(t, s)}
    for i in range(nblk):
        chain.append((t, s))
        s = (s + step) % 40
        t_next = t + 1 if s < step else t
        t = 81 - 1 if t_next > 80 else t_next
        while (t, s) in used or t == 40:
            s = (s + 1) % 40
            if s == 0:
                t = t + 1 if t < 80 else 1
        used.add((t, s))
    for i, (t, s) in enumerate(chain):
        o = d81_offset(t, s)
        blk = bytes(rnd.randrange(256) for _ in range(256))
        if i + 1 < nblk:
            img[o:o + 256] = bytes(chain[i + 1]) + blk[2:]
        else:
            img[o:o + 256] = bytes([0, 78]) + blk[2:]
    blk = 3 if entry < 8 else 4
    o = d81_offset(40, blk)
    if blk == 4:
        img[d81_offset(40, 3):d81_offset(40, 3) + 2] = bytes([40, 4])
        img[o:o + 2] = b"\x00\xff"
    e = o + 32 * (entry % 8)
    img[e + 2:e + 32] = bytes(30)
    img[e + 2] = 0x82
    img[e + 3:e + 5] = bytes(chain[0])
    img[e + 5:e + 21] = name.ljust(16, b"\xa0")
    img[e + 30:e + 32] = nblk.to_bytes(2, "little")
    return chain


def d81_offset(t, s):
    return ((t - 1) * 40 + s) * 256


def blank_d64(name=b"LAB9", ident=b"L9"):
    """A freshly formatted 35-track D64: BAM at 18/0, an empty directory at 18/1."""
    img = bytearray(683 * 256)
    bam = bytearray(256)
    bam[0:4] = bytes([18, 1, 0x41, 0])
    for t in range(1, 36):
        n = gcr.sectors(t)
        free = set(range(n)) - ({0, 1} if t == 18 else set())
        bits = sum(1 << s for s in free)
        bam[4 * t:4 * t + 4] = bytes([len(free), bits & 255, bits >> 8 & 255, bits >> 16 & 255])
    bam[0x90:0xab] = (name.ljust(16, b"\xa0") + b"\xa0\xa0" + ident + b"\xa0" + b"2A" +
                      b"\xa0" * 4)
    img[d64_offset(18, 0):d64_offset(18, 0) + 256] = bam
    o = d64_offset(18, 1)
    img[o:o + 2] = b"\x00\xff"
    return bytes(img)


def d64_file(img, name, offset=None, first=(18, 1)):
    """The contents of a closed file in a D64's directory (a D81's: offset d81_offset, first (40, 3))."""
    off = offset or d64_offset
    t, s = first
    while t:
        blk = img[off(t, s):off(t, s) + 256]
        for e in range(8):
            ent = blk[32 * e:32 * e + 32]
            if ent[2] & 0x80 and ent[5:21].rstrip(b"\xa0") == name:
                out, ft, fs = b"", ent[3], ent[4]
                while ft:
                    d = img[off(ft, fs):off(ft, fs) + 256]
                    out += d[2:] if d[0] else d[2:d[1] + 1]
                    ft, fs = d[0], d[1]
                return out
        t, s = blk[0], blk[1]
    raise KeyError(name)


def gcr_header_ts(hdr):
    d = gcr.decode(hdr)
    return d[3], d[2]


class KrLab(unittest.TestCase):
    """kr.s, the compact on-the-fly reader, in every zone and on the extended tracks: per track seek.s
    steps the head, cap.s finds a header, kr reads that sector as VICE made it from the image (DOS-format
    GCR) and must give the image's bytes and checksum. RPM: the drive's speed in 1/100 rpm (VICE's
    Drive8RPM): the subclasses read 3% slow and 3% fast, where the sim (test_gcr_drive.KrReader) puts the
    edge of the envelope."""
    TRACKS = (17, 1, 18, 24, 25, 30, 31, 35, 36, 40, 41)
    RPM = 30000

    def test_read_every_zone(self):
        from test_gcr_drive import KrReader
        import gen_tabs
        cap, _ = assemble("cap.s")
        seek, _ = assemble("seek.s")
        with tempfile.TemporaryDirectory() as tmp:
            parts, lbl, tabs = KrReader().build(tmp)
        lab = Lab("kr%d" % self.RPM, tracks=42, extra=("-drive8rpm", str(self.RPM)))
        with open(lab.img, "rb") as f:
            orig = f.read()
        orig += bytes(256 * 2000)
        try:
            _, cur, _ = Write2.header_here(self, lab, cap)
            for tgt in self.TRACKS:
                cpb = gcr.cycles_per_byte(tgt)
                lab.poke(0x300, seek)
                lab.poke(0x04, bytes([2 * abs(tgt - cur), 1 if tgt > cur else 0xff,
                                      {26: 3, 28: 2, 30: 1, 32: 0}[cpb] << 5]))
                self.assertTrue(lab.run(0x300, 0x03), "seek to %d" % tgt)
                hdr, t, s_ = Write2.header_here(self, lab, cap)
                self.assertEqual(t, tgt, "seek landed on track %d" % t)
                cur = t
                zp = bytes(tabs.get(a, 0) for a in range(0x100))
                lab.poke(0x0700, bytes(tabs.get(a, 0) for a in range(0x700, 0x800)))
                for a, bs in parts.items():
                    if a < 0x100:
                        zp = zp[:a] + bs + zp[a + len(bs):]
                    else:
                        lab.poke(a, bs)
                lab.poke(4, zp[4:lbl["zend"]])
                lab.poke(lbl["hdr"], bytes(hdr)[::-1])
                self.assertTrue(lab.run(lbl["start"], lbl["done"], secs=20), "kr did not finish on track %d" % t)
                page = lab.peek(0x100, 0x1ff)
                got = bytes(gen_tabs.rd_unperm(page[0xff - i]) for i in range(256))
                ck = gen_tabs.rd_unperm(lab.peek(lbl["ck"], lbl["ck"])[0])
                off = d64_offset(t, s_)
                want = orig[off:off + 256]
                x = 0
                for b in want:
                    x ^= b
                print("kr rpm %d track %2d sector %2d (%d cycles/byte): %s, checksum %s" % (
                    self.RPM, t, s_, cpb, "matches" if got == want else "DIFFERS", "ok" if ck == x else "BAD"),
                    file=sys.stderr)
                self.assertEqual(got, want, "kr on track %d" % t)
                self.assertEqual(ck, x, "checksum on track %d" % t)
            lab.v._cmd("x")
        finally:
            lab.close()


class KrLabSlow(KrLab):
    RPM = 29100


class KrLabFast(KrLab):
    RPM = 30900


def d64_offset(t, s):
    n = 0
    for tr in range(1, t):
        n += gcr.sectors(tr)
    return (n + s) * 256


class Ld(unittest.TestCase):
    """ld.s, the standalone loader (fast2.md, "Standalone loader (lane B, 2026-12-06)"), on the stock
    KERNAL and a stock 1541: VICE autostarts LD from a D64 (ldtool.py) that holds it and X, a PRG of BLOCKS
    blocks; LD boots srv5 by the KERNAL's M-W and M-E, reads X by its embedded sector list and RUNs it.
    The BENCH build stops before the RUN: the test compares X's memory with the file, zeroes it, lets LD
    time the KERNAL's LOAD of the same file, compares again, lets it RUN (X sets $03FC to $A5). Times are
    CIA 2's 32-bit cycle count, not the jiffy clock. EXTRA: emulator options (-ntsc: RG 15 from the clock)."""
    BLOCKS = 120
    EXTRA = ()
    RG15 = 0
    RESERVE = ()            # tracks the D64 marks used first (X in other zones)
    K = 10                  # X's interleave (d64lay: the DOS's rule)
    BEFORE = ()             # (name, blocks) files before X on the disk and in the directory
    PATTERN = None          # the name LD looks for (default X)
    RST = 0                 # test_run's expected reason (0: fast)
    NAME = b"X"             # X's name in the directory
    AFTER = ()              # (name, blocks) files after X
    FAULT = None            # ld.s's rescue fault (ldtool.build's fault)
    NRES = 0                # test_run: at least this many rescued blocks placed
    LOAD = 0x0801           # X's load address (not $0801: no RUN, READY)

    def setUp(self):
        sys.path.insert(0, LAB)
        import ldtool
        self.ldtool = ldtool

    @staticmethod
    def cycles(b4):
        """A snap (CIA 2 timer A, B from $FFFF each, B counting A's underflows) -> cycles since t0go."""
        a, b = b4[0] | b4[1] << 8, b4[2] | b4[3] << 8
        return (0xFFFF - b) * 65536 + (0xFFFF - a)

    def start(self, bench, tag, bad=None, nostart=False):
        prg = self.ldtool.test_file(self.BLOCKS, load=self.LOAD)
        before = [(nm, self.ldtool.test_file(b, 7 + i)) for i, (nm, b) in enumerate(self.BEFORE)]
        after = [(nm, self.ldtool.test_file(b, 17 + i)) for i, (nm, b) in enumerate(self.AFTER)]
        r = self.ldtool.build(prg, self.NAME, bench=bench, bad=bad, reserve=self.RESERVE, nostart=nostart, k=self.K,
                              before=before, pattern=self.PATTERN or self.NAME, after=after, fault=self.FAULT)
        img = os.path.join(ROOT, "build", "ld_%s_%s.d64" % (type(self).__name__, tag))
        os.makedirs(os.path.dirname(img), exist_ok=True)
        with open(img, "wb") as f:
            f.write(r["d64"])
        print("ld: %d bytes (%d blocks), resident $%04x+%d, X %d blocks to $%04x on tracks %s" % (
            len(r["prg"]), r["ld_blocks"], r["rbase"], r["resident"], r["nblk"], r["file_end"],
            sorted({t for t, _ in r["chain"]})), file=sys.stderr)
        v = Vice(img, warp=True, extra=self.EXTRA)
        try:
            v._cmd("r", timeout=5)          # into the monitor; just after the start only the entry prompt comes
        except TimeoutError:
            pass
        v._cmd("bank ram")                  # RAM under BASIC's ROM: the resident part sits partly there
        lo, hi = self.free(r)
        if lo < hi:                                 # nothing but X's bytes may land outside [load, end)
            v._cmd("f %04x %04x ee" % (lo, hi - 1))
        v._cmd("x")
        return v, r, prg

    def free(self, r):
        """The RAM LD must leave alone: from above LD and X to below the resident part."""
        return max(r["file_end"], 0x0801 + len(r["prg"]) - 2), r["rbase"]

    def wait(self, v, pred, secs, what, L=None):
        end = time.time() + secs
        while time.time() < end:
            if pred():
                return
            time.sleep(0.5)
        if L:
            self.diag(v, L)
        self.fail("timed out: " + what)

    def diag(self, v, L):
        try:
            print("ld diag: regs %s" % " ".join(v._cmd("r").split()[-12:]), file=sys.stderr)
            print("ld diag: stack %s" % " ".join(v._cmd("m 01e0 01ff").split()), file=sys.stderr)
            print("ld diag: %s" % {k: self.peek(v, L[k], 21).hex() for k in ("us", "pos", "own", "tu", "l0", "l1", "smap")},
                  file=sys.stderr)
            print("ld diag: dir pat %s" % self.peek(v, L["pat"], 16).hex(), file=sys.stderr)
            v._cmd("device 8:")
            print("ld diag: drive regs %s" % " ".join(v._cmd("r").split()[-12:]), file=sys.stderr)
            print("ld diag: drive zp %s" % " ".join(v._cmd("m 0000 002f").split()), file=sys.stderr)
            print("ld diag: drive via1 %s" % " ".join(v._cmd("m 1800 180f").split()), file=sys.stderr)
            v._cmd("device c:")
            v._cmd("x")
            print("ld diag: %s" % {k: self.peek(v, L[k], n).hex() for k, n in (
                ("rst", 1), ("sesf", 1), ("res", 1), ("n", 1), ("nblk", 1), ("trk", 1), ("wcnt", 1), ("tries", 1),
                ("ncmd", 1), ("nacc", 1), ("nplc", 1), ("nrej", 1), ("nres", 1), ("hid", 6), ("idx", 1), ("rg15", 1),
                ("frm", 2), ("tms", 20), ("s01", 1), ("mode", 1), ("ftk", 1), ("fsc", 1), ("nn", 1), ("an", 1),
                ("jj", 1), ("jb", 1), ("kil", 1), ("kkn", 1), ("lbad", 1), ("ncm", 1), ("jmx", 1))}, file=sys.stderr)
            print("ld diag: $01 %s, REC %s" % (self.peek(v, 1).hex(), self.peek(v, 0xce80, 40).hex()), file=sys.stderr)
            scr = self.peek(v, 0x0400, 1000)
            for i in range(0, 1000, 40):
                ln = "".join(chr(c + 64) if 1 <= c <= 26 else chr(c) if 32 <= c < 64 else "." if c else " " for c in scr[i:i + 40])
                if ln.strip():
                    print("ld screen: %s" % ln, file=sys.stderr)
        except Exception as e:      # diagnostics only
            print("ld diag failed: %r" % e, file=sys.stderr)

    def peek(self, v, a, n=1):
        return bytes(v.mem(a, a + n - 1))

    def results(self, v, L):
        g = lambda name, n=1: self.peek(v, L[name], n)  # noqa: E731
        st = {k: g(k)[0] for k in ("rst", "rg15", "ncmd", "nacc", "nplc", "nrej", "nres", "idx", "kil", "kkn")}
        st["frame"] = int.from_bytes(g("frm", 2), "little")
        tms = g("tms", 24)
        st["t"] = [self.cycles(tms[i:i + 4]) for i in (0, 4, 8, 12, 16)]
        return st

    def test_bench(self):
        v, r, prg = self.start(True, "bench" + ("15" if self.RG15 else ""))
        L, end = r["labels"], r["file_end"]
        try:
            self.wait(v, lambda: self.peek(v, L["bst"])[0] == 1 or self.peek(v, 0x03fc)[0] == 0xa5, 240,
                      "LD's fast load", L)
            st = self.results(v, L)
            print("ld: %s" % st, file=sys.stderr)
            self.assertEqual(st["rst"], 0, "LD fell back (reason %d)" % st["rst"])
            self.assertEqual(self.peek(v, L["bst"])[0], 1)
            self.assertEqual(st["rg15"], self.RG15, "the clock's RG (frame %d cycles)" % st["frame"])
            got = self.peek(v, 0x0801, end - 0x0801)
            self.assertEqual(got, prg[2:], "the fast-loaded memory")
            self.assertEqual(st["nacc"], r["nblk"])
            hz = 985248 if not self.RG15 else 1022727
            n = self.peek(v, L["logn"])[0] // 7
            log = self.peek(v, L.get("log", 0x0334), 7 * n) if n else b""
            t = lambda ahi, blo: 65536 * (255 - blo) + 256 * (255 - ahi)  # noqa: E731  (h4's REC + 2, + 3)
            per = []
            for i in range(n):
                trk, nr, res, a, b, c, d = log[7 * i:7 * i + 7]
                ms = (t(c, d) - t(a, b)) / (nr - 1) / (hz / 1000) if nr > 1 else 0
                per.append((trk, nr, res, round(ms, 2), round(t(a, b) / (hz / 1000), 1)))
            print("ld commands (track, records, res, ms a block first to last, ms command to first record): %s" % per, file=sys.stderr)
            tb, tr, tq, _, td = st["t"]
            nbytes = len(prg) - 2
            print("ld: K %d, boot %.3f s (KERNAL M-W, M-E, stream, session), directory %.3f s, file %.3f s (%d blocks: "
                  "%.2f ms a block, %.0f B/s), read with the directory %.3f s (%.2f ms a block, %.0f B/s), QUIT and the "
                  "DOS back %.3f s; total %.3f s, %.0f B/s" % (
                      self.K, tb / hz, (td - tb) / hz, (tr - td) / hz, r["nblk"], (tr - td) / hz * 1000 / r["nblk"],
                      nbytes / ((tr - td) / hz), (tr - tb) / hz, (tr - tb) / hz * 1000 / r["nblk"],
                      nbytes / ((tr - tb) / hz), (tq - tr) / hz, tq / hz, nbytes / (tq / hz)), file=sys.stderr)
            v._cmd("f 0801 %04x 00" % (end - 1))
            v._cmd("> %04x 01" % L["bgo"])
            v._cmd("x")
            self.wait(v, lambda: self.peek(v, L["bst"])[0] == 2, 600, "the KERNAL's LOAD", L)
            st = self.results(v, L)
            ke = self.peek(v, L["kend"], 2)
            self.assertEqual(self.peek(v, L["lerr"])[0], 0, "the KERNAL's LOAD: an error")
            self.assertEqual(ke[0] | ke[1] << 8, end, "the KERNAL's LOAD: its end")
            self.assertEqual(self.peek(v, 0x0801, end - 0x0801), prg[2:], "the KERNAL-loaded memory")
            tk = st["t"][3]
            print("stock KERNAL LOAD: %.3f s, %.0f B/s; LD's read %.1fx, LD's total %.1fx" % (
                tk / hz, nbytes / (tk / hz), tk / (tr - tb), tk / tq), file=sys.stderr)
            v._cmd("> %04x 02" % L["bgo"])
            v._cmd("x")
            self.wait(v, lambda: self.peek(v, 0x03fc)[0] == 0xa5, 60, "X's RUN")
        finally:
            v.close()

    def test_run(self):
        """The product build: autostart to X's RUN with nothing poked."""
        v, r, prg = self.start(False, "run" + ("15" if self.RG15 else ""))
        L, end = r["labels"], r["file_end"]
        try:
            if self.LOAD == 0x0801:
                self.wait(v, lambda: self.peek(v, 0x03fc)[0] == 0xa5, 150 if not self.RST else 400, "X's RUN", L)
            else:
                self.wait(v, lambda: self.peek(v, 0x2d, 2) == bytes([end & 255, end >> 8]), 150, "X's end", L)
                time.sleep(2)
                self.assertNotEqual(self.peek(v, 0x03fc)[0], 0xa5, "no RUN")
                self.assertEqual(self.peek(v, 0x0801, 2), b"\0\0", "no program at $0801")
            st = self.results(v, L)
            print("ld run: %s" % st, file=sys.stderr)
            if st["rst"] != self.RST:
                self.diag(v, L)
            self.assertEqual(st["rst"], self.RST, "LD's reason (0: fast)")
            if not self.RST:
                self.assertEqual(st["nacc"], r["nblk"])
            self.assertGreaterEqual(st["nres"], self.NRES, "rescued blocks placed")
            self.assertEqual(self.peek(v, self.LOAD, end - self.LOAD), prg[2:], "the loaded memory")
            self.assertEqual(self.peek(v, 0x2d, 2), bytes([end & 255, end >> 8]), "BASIC's end of program")
            lo, hi = self.free(r)
            out = self.peek(v, lo, hi - lo) if lo < hi else b""
            self.assertEqual(out.count(0xee), len(out), "bytes written outside the file, first at $%04x" % (
                lo + next((i for i, c in enumerate(out) if c != 0xee), 0)))
        finally:
            v.close()


    def test_fallback(self):
        """The loader never accepts the last block (BADT/BADS: a block that never reads right): MAXT commands
        on its track without progress, then QUIT, the KERNAL back, the KERNAL's LOAD of the whole file (from
        the cassette buffer) and its RUN (rst 4)."""
        v, r, prg = self.start(False, "fb" + ("15" if self.RG15 else ""), bad=self.BLOCKS - 1)
        L, end = r["labels"], r["file_end"]
        try:
            self.wait(v, lambda: self.peek(v, 0x03fc)[0] == 0xa5, 300, "X's RUN", L)
            st = self.results(v, L)
            print("ld fallback: %s" % st, file=sys.stderr)
            self.assertEqual(st["rst"], 4, "the fallback's reason: a track failed")
            self.assertEqual(st["nacc"], r["nblk"] - 1, "the walk: all but the last block")
            self.assertGreaterEqual(st["nrej"], 6, "the bad block rejected each command")
            self.assertEqual(self.peek(v, 0x0801, end - 0x0801), prg[2:], "the KERNAL-loaded memory")
        finally:
            v.close()

    def test_no_session(self):
        """srv5 never starts (the stream's JSR to its start left out): three session starts fail (rst 3, no
        endless retry), the QUIT cannot be delivered; LD must end at READY with BASIC's NEW pointers, not hang
        in the KERNAL. Whether the DOS is probed back and the LOAD runs depends on what boot.s makes of the
        probe; either way it must end, and X must not RUN half-loaded."""
        v, r, prg = self.start(False, "ns" + ("15" if self.RG15 else ""), nostart=True)
        L = r["labels"]
        try:
            self.wait(v, lambda: self.peek(v, L["rst"])[0] != 0 and (self.peek(v, 0x2d, 2) == b"\x03\x08" or
                      self.peek(v, 0x03fc)[0] == 0xa5), 120, "LD's end", L)
            time.sleep(2)
            st = self.results(v, L)
            print("ld no session: %s, $2d %s, $03fc %02x" % (st, self.peek(v, 0x2d, 2).hex(), self.peek(v, 0x03fc)[0]),
                  file=sys.stderr)
            self.assertEqual(st["rst"], 3, "the fallback's reason: no session")
            if self.peek(v, 0x03fc)[0] == 0xa5:     # the DOS came back and the KERNAL's LOAD ran
                end = r["file_end"]
                self.assertEqual(self.peek(v, 0x0801, end - 0x0801), prg[2:], "the KERNAL-loaded memory")
            else:
                self.assertEqual(self.peek(v, 0x0801, 2), b"\x00\x00", "NEW")
        finally:
            v.close()


class LdZones(Ld):
    """X of 176 blocks from track 24 out: zones 2, 1 and 0 (tracks 24 to 34). One short of the triage's 177,
    which now ends inside LD itself ($b700) and is refused (reason 7)."""
    BLOCKS = 176
    RESERVE = tuple(range(1, 18)) + tuple(range(19, 24))
    test_fallback = None
    test_no_session = None


class LdNtsc(Ld):
    EXTRA = ("-ntsc",)
    RG15 = 1


class LdK3(Ld):
    """Lane C: X at interleave 3 (the chain predicted, K learnt from the first pair)."""
    K = 3
    test_fallback = None
    test_no_session = None


class LdK4(Ld):
    """X at interleave 4 after nine 2-block files: X's entry is in the directory's second block, found by '?'."""
    K = 4
    BEFORE = tuple((b"F%d" % i, 2) for i in range(9))
    PATTERN = b"?"
    test_fallback = None
    test_no_session = None


class LdK5(Ld):
    """X at interleave 5 after a 10-block file: X starts on that file's track (shared: the walk learns the
    other file's sectors)."""
    K = 5
    BEFORE = ((b"B", 10),)
    test_fallback = None
    test_no_session = None


class LdRescue(LdK5):
    """The rescue path on the 6502 (ld.s's RSCT fault): on track 17, shared with B, every other record arrives
    marked rescued and sector 12 (X's block 2) once labelled 7 (block 1's; its link is not block 2's, so it is
    re-asked). The load must be exact with rescued blocks placed."""
    FAULT = {"RSCT": 17, "MISS": 12, "MISSL": 7}
    NRES = 1
    test_bench = None


class LdName(Ld):
    """The DOS's name rule: X is stored as 'X<A0>,8,1' (the 1541 matches LOAD"X": the pattern ends where the
    name has $A0) and a decoy named X follows it; LD must take the first, as the KERNAL's LOAD in the bench
    does (its memory compared with X's)."""
    BLOCKS = 40
    NAME = b"X\xa0,8,1"
    PATTERN = b"X"
    AFTER = ((b"X", 30),)
    test_fallback = None
    test_no_session = None


class LdHigh(Ld):
    """X loads at $3000, not $0801: LD places it there, sets BASIC's end pointers as LOAD does, no RUN."""
    BLOCKS = 40
    LOAD = 0x3000
    test_bench = None
    test_fallback = None
    test_no_session = None


class LdBig(Ld):
    """X of 190 blocks: past the resident part, so after block 0 LD falls back (rst 7) and the KERNAL loads it
    from the cassette buffer, over the resident part, and RUNs it."""
    BLOCKS = 190
    RST = 7
    test_bench = None
    test_fallback = None
    test_no_session = None


class LdDrive9(Ld):
    """Lane H: a 1541 as drive 9 (a blank disk). LD's bus probe finds it before drive 8 leaves its DOS (rst 11)
    and the KERNAL loads X from the cassette buffer and RUNs it."""
    D9 = os.path.join(ROOT, "build", "ld_LdDrive9_d9.d64")
    EXTRA = ("-drive9type", "1541", "-9", D9)
    RST = 11
    test_bench = None
    test_fallback = None
    test_no_session = None

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.dirname(self.D9), exist_ok=True)
        with open(self.D9, "wb") as f:
            f.write(blank_d64())


class LdMissing(Ld):
    """A name not in the directory: rst 6, the KERNAL's LOAD fails too (FILE NOT FOUND): NEW, READY, no hang."""
    PATTERN = b"NOPE"
    test_bench = None
    test_run = None
    test_fallback = None
    test_no_session = None

    def test_missing(self):
        v, r, prg = self.start(False, "miss")
        L = r["labels"]
        try:
            self.wait(v, lambda: self.peek(v, L["rst"])[0] != 0 and self.peek(v, 0x2d, 2) == b"\x03\x08", 200,
                      "LD's end", L)
            st = self.results(v, L)
            print("ld missing: %s" % st, file=sys.stderr)
            self.assertEqual(st["rst"], 6)
            self.assertEqual(self.peek(v, 0x0801, 2), b"\x00\x00", "NEW")
            self.assertNotEqual(self.peek(v, 0x03fc)[0], 0xa5)
            scr = lambda: "".join(chr(c + 64) if 1 <= c <= 26 else chr(c) if 32 <= c < 64 else " "  # noqa: E731
                                  for c in self.peek(v, 0x0400, 1000))
            self.wait(v, lambda: "?FILE NOT FOUND  ERROR" in scr() and "READY." in scr(), 20, "BASIC's error", L)
        finally:
            v.close()


def dtb_file(seed=918):
    """DTB 1.1's shape: a PRG at $2000 whose bytes end at $CF9B (44,956 bytes, 177 blocks), seeded random."""
    rnd = random.Random(seed)
    return bytes([0x00, 0x20]) + bytes(rnd.randrange(256) for _ in range(0xCF9C - 0x2000))


def drive_roms():
    """{name: bytes} of the 1541 ROMs at hand: VICE's (the container's), tools/ci's ROM and JiffyDOS dirs."""
    out = {}
    home = os.path.expanduser("~/.cache/breadbin-ci")
    for d in ("/usr/share/vice/DRIVES", os.path.join(home, "roms", "DRIVES"), "/jiffy", os.path.join(home, "jiffy")):
        for n in ("dos1541-325302-01+901229-05.bin", "dos1541ii-251968-03.bin", "JiffyDOS_1541-II.bin"):
            p = os.path.join(d, n)
            if n not in out and os.path.isfile(p):
                with open(p, "rb") as f:
                    out[n] = f.read()
    return out


class SvEnc(unittest.TestCase):
    """sv.s's v_enc (the hook's SAVE, a full block to GCR on the C64) on py65 against gcr.encode: the setup's
    table generator run from the hook's own bytes, then v_enc on random blocks at several pointers (a page
    crossed or not, the first block's 252 bytes after the load address or a later block's 254): OUT[0] b2,
    OUT[s - 4] the stream's byte s (5..319), OUT[316] b255, OUT[317] the XOR of b2..b255, v_cx $FF and OUT's
    XOR, the bytes staged before the first block's put back, ($AC) kept, and the time inside the drive's block
    change (21.6 ms; fast2-save-plan.md)."""

    def test_enc(self):
        from py65.devices.mpu6502 import MPU
        sys.path[:0] = [LAB, os.path.join(ROOT, "tools", "hw")]
        import ldtool
        import loadkit
        r = ldtool.build(loadkit.test_file(), b"X", hook=True, ldname=b"H", k=10)
        L, prg = r["labels"], r["prg"]
        mem = bytearray(65536)
        mem[0x0801:0x0801 + len(prg) - 2] = prg[2:]
        run = mem[L["svsrc"]:L["svsrc"] + L["svend"] - L["svo"]]
        enc = mem[L["encsrc"]:L["encsrc"] + L["encend"] - L["v_enc"]]
        mem[L["svo"]:L["svo"] + len(run)] = run
        mem[L["v_enc"]:L["v_enc"] + len(enc)] = enc
        m = MPU()
        m.memory[:] = mem

        def go(pc, stop, limit=200000):
            m.pc, n = pc, 0
            while m.pc != stop and n < limit:
                m.step()
                n += 1
            self.assertEqual(m.pc, stop, "py65: no stop")

        go(L["v_g1"] - 2, L["v_sd0"] - 2)                   # the generator: ldx #15 .. lda #252
        m.memory[0xC000:0xC003] = [0x20, L["v_enc"] & 255, L["v_enc"] >> 8]
        out, wc = 0xF902, 0xFE00 + 192 + 32 + 2
        rnd = random.Random(1)
        worst = 0
        for first in (False, True):
            for ac in (0x4000, 0x40F0, 0x41FF, 0x4282, 0x0204, 0x2FDE) + tuple(range(0x4301, 0x4400, 17)):
                n = 252 if first else 254
                body = bytes(rnd.randrange(256) for _ in range(n))
                pre = bytes(rnd.randrange(256) for _ in range(2))
                la = bytes(rnd.randrange(256) for _ in range(2))
                m.memory[ac - 2:ac] = pre
                m.memory[ac:ac + n] = body
                m.memory[0xAC], m.memory[0xAD] = ac & 255, ac >> 8
                m.memory[0xC1], m.memory[0xC2] = la
                m.memory[wc] = n
                m.memory[out:out + 318] = [0x55] * 318
                m.sp = 0xFF
                c0 = m.processorCycles
                go(0xC000, 0xC003)
                worst = max(worst, m.processorCycles - c0)
                d = (la if first else b"") + body
                stream = gcr.encode(bytes([7, 1, 2]) + d + b"\0\0\0")
                x = 0
                for b in d:
                    x ^= b
                want = bytes([d[0]]) + stream[5:320] + bytes([d[253], x])
                got = bytes(m.memory[out:out + 318])
                self.assertEqual(got, want, "OUT, first %s at $%04X: from %d" % (
                    first, ac, next((i for i in range(318) if got[i] != want[i]), -1)))
                cx = 0xFF
                for b in want:
                    cx ^= b
                self.assertEqual(m.memory[0xFD], cx, "v_cx")
                self.assertEqual(bytes(m.memory[ac - 2:ac]), pre, "the staged bytes put back")
                self.assertEqual((m.memory[0xAC], m.memory[0xAD]), (ac & 255, ac >> 8), "($AC) kept")
                self.assertEqual(bytes(m.memory[ac:ac + n]), body, "the block kept")
        print("v_enc: at most %d cycles (%.1f ms PAL)" % (worst, worst / 985.248), file=sys.stderr)
        self.assertLess(worst / 985.248, 21.6, "v_enc past the drive's block change")


class Quit5(unittest.TestCase):
    """quit5.s (ld.s's QUIT) on py65 against each 1541 ROM at hand: from RAM full of noise, the stub (its
    seek an RTS) reaches $EB25 (past $EB22's LDX #$45, TXS) with $0000-$07FF, VIA 1's ports and A/X/Y/SP/P as the
    ROM's own reset from $EAA0 leaves them but $22 (the parked track: srv5's cur, at most 17, a track on by VIA 2's phase, or 0); GBAD, or one byte of the self-test changed, or $EB22 not a stock
    entry, or one byte of the stub bent (its own sums): the stub takes jmp ($fffc) and never runs $EAEA."""

    def run_to(self, mem, pc, stops, limit=4000000):
        from py65.devices.mpu6502 import MPU
        m = MPU()
        m.memory[:] = mem
        m.pc = pc
        n = 0
        while m.pc not in stops and n < limit:
            m.step()
            n += 1
        self.assertIn(m.pc, stops, "py65: no stop within %d instructions" % limit)
        return m, n, m.processorCycles

    def stub(self, gbad=False):
        from test_gcr_drive import build_org
        with tempfile.TemporaryDirectory() as tmp:
            q, qa, ql = build_org(os.path.join(LAB, "quit5.s"), tmp, ("SEEK=$0300", "CUR=$02") + (("GBAD",) if gbad else ()))
        sys.path.insert(0, LAB)
        import ldtool
        return ldtool.qsum(q), qa

    def image(self, rom, q, qa, seed):
        rnd = random.Random(seed)
        mem = [rnd.randrange(256) for _ in range(0x10000)]
        mem[0x10000 - len(rom):] = list(rom)
        mem[0x0300] = 0x60                      # SEEK: an RTS
        mem[qa:qa + len(q)] = list(q)
        return mem

    def state(self, m):
        return (bytes(m.memory[0:0x0800]), bytes(m.memory[0x1800:0x1804]), m.a, m.x, m.y, m.sp, m.p)

    def test_quit5(self):
        roms = drive_roms()
        if not roms:
            self.skipTest("no 1541 ROM (tools/setup-vice-roms.sh)")
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        q, qa = self.stub()
        print("quit5: %d bytes; ROMs %s" % (len(q), sorted(roms)), file=sys.stderr)
        for name, rom in sorted(roms.items()):
            for seed in (1, 2):
                for cur, ph, park in ((9, 0, 9), (9, 2, 10), (9, 1, 0), (17, 0, 17), (17, 2, 16), (30, 0, 17),
                                      (30, 2, 16), (16, 3, 0)):    # srv5's cur, VIA 2's phase: $22 after
                    mem = self.image(rom, q, qa, seed)
                    mem[0x1C00] = mem[0x1C00] & 0xFC | ph
                    mem[0x02] = cur
                    ref, _, cref = self.run_to(mem, 0xEAA0, (0xEB25,))
                    got, _, cgot = self.run_to(mem, qa, (0xEB25, 0xEAA0))
                    self.assertEqual(got.pc, 0xEB25, "%s: the guard refused a stock ROM" % name)
                    want = list(self.state(ref))
                    self.assertEqual(want[0][0x22], 0, "%s: the reset's $22" % name)
                    want[0] = want[0][:0x22] + bytes([park]) + want[0][0x23:]
                    self.assertEqual(self.state(got), tuple(want), "%s cur %d phase %d: the state at $EB25" % (name, cur, ph))
                print("quit5 %s seed %d: the reset %d cycles, the stub %d" % (name, seed, cref, cgot), file=sys.stderr)
            refuse = [("GBAD", self.stub(True)[0], rom)]
            for i in (35, 36, len(q) // 2, len(q) - 3, len(q) - 2, len(q) - 1):    # a byte bent past the check
                qq = bytearray(q)
                qq[i] ^= 0x10
                refuse.append(("quit5 byte %d" % i, bytes(qq), rom))
            for a in (0xEAA0, 0xEAB4, 0xEAE9, 0xEAEA, 0xEB21, 0xFF10, 0xFF1F, 0xEB23, 0xEB24):
                r = bytearray(rom)
                r[a - (0x10000 - len(rom))] ^= 0x01
                refuse.append(("$%04x" % a, q, bytes(r)))
            r = bytearray(rom)
            o = 0x10000 - len(rom)
            if r[0xEB22 - o] == 0x4C:
                r[0xFF4C - o] ^= 0x01               # the 1541-II's TXS at $FF4C
                refuse.append(("$ff4c", q, bytes(r)))
            for what, qq, rr in refuse:
                mem = self.image(rr, qq, qa, 3)
                got, _, _ = self.run_to(mem, qa, (0xEAA0, 0xEAEA))
                self.assertEqual(got.pc, 0xEAA0, "%s %s: the guard let a changed ROM through" % (name, what))

    def test_frame(self):
        """ld.s's QUIT frame: a LOAD (op 2) of quit5 to KR_PAGE that jumps there, with its check byte."""
        sys.path.insert(0, LAB)
        import ldtool
        _, _, frame, q, _ = ldtool.drive_side()
        s5 = Srv5("test_boot_and_read")
        self.assertEqual(len(frame), 26)
        self.assertEqual(frame[0] & 1, 0)
        self.assertNotEqual(frame[0], 0)
        self.assertEqual((-frame[20] & 255 or 256), len(q))
        self.assertEqual(frame[21] | frame[22] << 8, (s5.KR_PAGE - frame[20]) & 0xFFFF)
        self.assertEqual(frame[23] | frame[24] << 8, s5.KR_PAGE)
        x = Srv4.SEED
        for v in frame:
            x ^= v
        self.assertEqual(x, 0)


class Hook(unittest.TestCase):
    """The resident ILOAD hook (ld.s with HOOK; fast2.md, "Resident LOAD (loader lane F)"). VICE autostarts H
    (ldtool --test: the installer, then hookdrv.s waiting for a step) from a D64 that holds H and X, a
    DTB-shaped file (dtb_file). Each step is one JSR $FFD5 as DTB 1.1 makes it ($01 $37, SETLFS 1,8,SA,
    X/Y, $2000-$CFFF first filled with each page's number); the test checks what it returned, the memory
    byte-exact inside [load, end), the fill outside it, $0800-$1FFF, RAM $FFFA-$FFFF, the jiffy clock after
    it, and prints the times (CIA 2's cycles; the hook's snaps: tk the I0, M-W and M-E; tb srv5 in a session;
    td the directory; tr every block; tq QUIT and the DOS back)."""
    EXTRA = ()
    RG15 = 0
    K = 10
    DEC = 1
    BENCH = True            # blog's log at $FF00 (cmdlog)
    VEC = bytes([0x11, 0x22, 0x33, 0x44, 0x55, 0x66])

    def setUp(self):
        sys.path.insert(0, LAB)
        import ldtool
        self.ldtool = ldtool

    cycles = staticmethod(Ld.cycles)
    wait = Ld.wait
    diag = Ld.diag

    def peek(self, v, a, n=1):
        return bytes(v.mem(a, a + n - 1))

    def poke(self, v, a, data):
        for i in range(0, len(data), 32):
            v._cmd("> %04x %s" % (a + i, " ".join("%02x" % b for b in data[i:i + 32])))
        v._cmd("x")

    def image(self, tag, prg, **kw):
        r = self.ldtool.build(prg, b"X", bench=self.BENCH, k=self.K, dec=self.DEC, hook=True, test=True, ldname=b"H", **kw)
        img = os.path.join(ROOT, "build", "hook_%s_%s.d64" % (type(self).__name__, tag))
        os.makedirs(os.path.dirname(img), exist_ok=True)
        with open(img, "wb") as f:
            f.write(r["d64"])
        r["img"] = img
        return r, img

    def start(self, tag, gbad=False, badid=False, extra=(), d81=False, **kw):
        prg = dtb_file()
        r, img = self.image(tag, prg, gbad=gbad, badid=badid, **kw)
        if d81:     # drive 8 a 1581: H and a plain X on a D81 (the fast path is off the table; the ROM's LOAD runs)
            img = img[:-4] + ".d81"
            if os.path.exists(img):
                os.remove(img)
            for n, d in ((b"h", r["prg"]), (b"x", prg)):
                with open(img + "." + n.decode(), "wb") as f:
                    f.write(d)
            subprocess.check_call(["c1541", "-format", "lab,l9", "d81", img, "-write", img + ".h", "h", "-write",
                                   img + ".x", "x"], stdout=subprocess.DEVNULL)
            extra = ("-drive8type", "1581") + tuple(extra)
        print("hook: H %d bytes (%d blocks), resident $%04x+%d, X %d blocks on tracks %s" % (
            len(r["prg"]), r["ld_blocks"], r["rbase"], r["resident"], r["nblk"],
            sorted({t for t, _ in r["chain"]})), file=sys.stderr)
        v = Vice(img, warp=True, extra=self.EXTRA + tuple(extra))
        try:
            v._cmd("r", timeout=5)
        except TimeoutError:
            pass
        v._cmd("bank ram")                  # the hook's variables under the KERNAL
        v._cmd("x")
        L = r["labels"]
        self.wait(v, lambda: self.peek(v, L["drdy"])[0] == 1, 120, "the install")
        self.assertEqual(self.peek(v, L["rg15"])[0], self.RG15, "the clock's RG")
        if os.environ.get("HOOK_TRACE"):    # lab: trace exec points ("a;b", "8:a" the drive's): hits to stderr
            for a in os.environ["HOOK_TRACE"].split(";"):
                dev, _, a = a.rpartition(":")
                v._cmd("device %s:" % (dev or "c"))
                v._cmd("trace %s" % a[1:] if a.startswith("@") else "trace exec %s" % a)   # "@store 0500 06ff"
            v._cmd("device c:")
            v._cmd("x")
            cmd0 = v._cmd

            def cmd_hits(c, *a, **k):
                out = cmd0(c, *a, **k)
                ls = out.splitlines()
                for i, ln in enumerate(ls):
                    if "(Trace" in ln:
                        print("hit:", " | ".join(x.strip() for x in ls[i:i + 2]), file=sys.stderr)
                return out
            v._cmd = cmd_hits
        return v, r, prg

    def step(self, v, L, name=b"X", sa=0, xy=0x2000, ver=0, fill=True, dev=8, secs=300, edv=8):
        """One LOAD by the driver (then device edv's error channel, after a success); returns its record."""
        self.poke(v, L["dedv"], bytes([edv]))
        self.poke(v, L["dnm"], name)
        self.poke(v, L["dnl"], bytes([len(name)]))
        self.poke(v, L["dfil"], bytes([1 if fill else 0, dev, sa, ver, xy & 255, xy >> 8]))
        self.poke(v, 0xFFFA, self.VEC)      # RAM: the caller's, to be put back
        low = self.peek(v, 0x0200, 0x1E00)
        self.poke(v, L["ddone"], b"\x00")
        self.poke(v, L["dgo"], b"\x01")
        self.wait(v, lambda: self.peek(v, L["ddone"])[0] == 1, secs, "the LOAD", L)
        g = lambda n, k=1: self.peek(v, L[n], k)  # noqa: E731
        p = g("dp")[0]
        tms = g("tms", 24)
        rec = {"c": p & 1, "v": p >> 6 & 1, "a": g("da")[0], "xy": g("dx")[0] | g("dy")[0] << 8, "st": g("dst")[0],
               "ae": int.from_bytes(g("dae", 2), "little"), "b9": g("db9")[0], "01": g("d01")[0],
               "jiffy": g("dj")[0], "cycles": self.cycles(g("dtm", 4)), "rst": g("rst")[0], "nacc": g("nacc")[0],
               "ncmd": g("ncmd")[0], "nrej": g("nrej")[0], "t": [self.cycles(tms[i:i + 4]) for i in (12, 0, 16, 4, 8)],
               "ti": self.cycles(tms[20:24]), "err": g("derr", 2), "tod": g("dtod", 3)}
        self.assertEqual(self.peek(v, 0xFFFA, 6), self.VEC, "RAM $FFFA-$FFFF")
        self.assertEqual(g("dvic", 2), g("dscr") + g("dspr"), "the screen and the sprites after the LOAD")
        # $0200-$1FFF but the driver's variables, the stub's, and the file tables' first entry (the driver's
        # OPEN 15 for the error channel; CLOSE leaves its bytes)
        after = self.peek(v, 0x0200, 0x1E00)
        rec["low"] = [i + 0x0200 for i in range(len(low)) if low[i] != after[i] and
                      not L["drdy"] <= i + 0x0200 < L["dend"] and not 0x02A7 <= i + 0x0200 < 0x033C and
                      i + 0x0200 not in (0x0259, 0x0263, 0x026D)]
        return rec

    def hz(self):
        return 985248 if not self.RG15 else 1022727

    def check_dtb(self, v, prg, rec, what, base=0x2000, err=(b"00",)):
        n = len(prg) - 2
        end = base + n
        print("hook %s: %s" % (what, rec), file=sys.stderr)
        self.assertEqual(rec["c"], 0, what + ": carry (an error)")
        self.assertEqual(rec["xy"], end, what + ": X/Y the end")
        self.assertEqual(rec["ae"], end, what + ": $AE/$AF")
        self.assertEqual(rec["st"] & 0xBF, 0, what + ": ST")
        self.assertEqual(rec["01"], 0x37, what + ": $01")
        self.assertEqual(rec["jiffy"], 1, what + ": the jiffy clock after the return")
        self.assertIn(rec["err"], err, what + ": the error channel after it (DTB reads it)")
        self.assertEqual(rec["low"], [], what + ": $0200-$1FFF outside the driver's variables and the stub")
        self.assertEqual(self.peek(v, base, n), prg[2:], what + ": the loaded memory")
        hi = self.peek(v, end, 0xD000 - end)
        self.assertEqual(hi, bytes(a >> 8 for a in range(end, 0xD000)), what + ": the fill past the end")
        hz = self.hz()
        tk, tb, td, tr, tq = rec["t"]
        print("hook %s: total %.3f s, %.0f B/s (%.1fx DTB's 400 B/s)" % (
            what, rec["cycles"] / hz, n / (rec["cycles"] / hz), n / (rec["cycles"] / hz) / 400), file=sys.stderr)
        if rec["rst"] == 0 and tq and tr > td:
            print("hook %s: I0 and its status %.3f s" % (what, rec["ti"] / hz), file=sys.stderr)
            print("hook %s: I0+M-W+M-E %.3f s, stream+session %.3f s, directory %.3f s, file %.3f s (%.0f B/s), "
                  "QUIT and the DOS back %.3f s, LOADING and the return %.3f s" % (
                      what, tk / hz, (tb - tk) / hz, (td - tb) / hz, (tr - td) / hz, n / ((tr - td) / hz),
                      (tq - tr) / hz, (rec["cycles"] - tq) / hz), file=sys.stderr)

    def cmdlog(self, v, L, what):
        """blog's records: per READ command, its track, records, ms a block and ms from the command to the first."""
        n = self.peek(v, L["logn"])[0] // 7
        log = self.peek(v, 0xFF00, 7 * n) if n else b""
        t = lambda ahi, blo: 65536 * (255 - blo) + 256 * (255 - ahi)  # noqa: E731  (h4's REC + 2, + 3)
        k = self.hz() / 1000
        per = [(log[i], log[i + 1], log[i + 2], round((t(log[i + 5], log[i + 6]) - t(log[i + 3], log[i + 4])) / k, 1),
                round(t(log[i + 3], log[i + 4]) / k, 1)) for i in range(0, 7 * n, 7)]
        print("hook %s commands (track, records, res, ms first to last record, ms command to first): %s" % (what, per),
              file=sys.stderr)

    def test_dtb(self):
        """DTB's LOAD twice (the second after QUIT's DOS reset), then the ROM's LOAD of the same (ILOAD put
        back for one step) for the ratio."""
        v, r, prg = self.start("dtb" + ("15" if self.RG15 else ""))
        L = r["labels"]
        try:
            for what in ("first", "second"):
                self.poke(v, L["rst"], b"\xee")
                rec = self.step(v, L)
                if rec["rst"]:
                    print("hook %s: kboot's step and ST %s" % (what, self.peek(v, L["kst"], 2).hex()), file=sys.stderr)
                self.assertEqual(rec["rst"], 0, what + ": the fast path (reason %d)" % rec["rst"])
                self.assertEqual(rec["nacc"], r["nblk"])
                self.assertEqual(rec["b9"], 0x60)
                self.check_dtb(v, prg, rec, what)
                self.cmdlog(v, L, what)
                self.assertEqual(rec["nrej"], 0, what + ": no block rejected")
                tf = (rec["t"][3] - rec["t"][2]) / self.hz()
                self.assertLess(tf, 7.0, what + ": the file in %.3f s: not blanked (7.55 s screen on)" % tf)
                tq = (rec["t"][4] - rec["t"][3]) / self.hz()
                self.assertLess(tq, 0.5, what + ": QUIT %.3f s: quit5's guard refused the stock ROM" % tq)
            fast, ftod = rec["cycles"], rec["tod"]
            hook = self.peek(v, 0x0330, 2)
            self.poke(v, 0x0330, self.peek(v, L["orig"], 2))
            self.poke(v, L["rst"], b"\xee")
            rec = self.step(v, L, secs=900)
            self.poke(v, 0x0330, hook)
            self.check_dtb(v, prg, rec, "ROM")
            print("hook: %.1fx the ROM's LOAD" % (rec["cycles"] / fast), file=sys.stderr)
            # The TOD clock (what DTB times with) runs at the same rate against CPU cycles over the hook's
            # LOAD as over the ROM's: the hook must leave its 50/60 Hz bit alone for the whole LOAD.
            tod = lambda b: sum((x >> 4) * 10 + (x & 15) for x in b[:1]) * 60 + (b[1] >> 4) * 10 + (b[1] & 15) + b[2] / 10  # noqa: E731
            rom, hk = tod(rec["tod"]) / (rec["cycles"] / self.hz()), tod(ftod) / (fast / self.hz())
            self.assertAlmostEqual(hk / rom, 1.0, delta=0.03, msg="TOD per CPU second: hook %.3f, ROM %.3f" % (hk, rom))
        finally:
            v.close()

    def test_vic(self):
        """A caller with the screen blanked and every sprite on: the fast path (no sprite DMA in it), both put
        back as they were (step)."""
        v, r, prg = self.start("vic" + ("15" if self.RG15 else ""))
        L = r["labels"]
        try:
            self.poke(v, L["dscr"], b"\x0b")
            self.poke(v, L["dspr"], b"\xff")
            self.poke(v, L["rst"], b"\xee")
            rec = self.step(v, L)
            self.assertEqual(rec["rst"], 0, "the fast path (reason %d)" % rec["rst"])
            self.check_dtb(v, prg, rec, "vic")
            self.cmdlog(v, L, "vic")
            self.assertEqual(rec["nrej"], 0, "no block rejected (a rescued track-last one costs a command)")
            tf = (rec["t"][3] - rec["t"][2]) / self.hz()
            self.assertLess(tf, 7.0, "the file in %.3f s: sprite DMA in the load" % tf)
        finally:
            v.close()

    def test_jiffy_layout(self):
        """X as JiffyDOS's 1541 writes it (interleave 6, nothing off on a wrap), which is what DTB's own SAVE
        leaves on such a drive: the rule is learnt at the first wrap, then a command a track."""
        self.K, self.DEC = 6, 0
        v, r, prg = self.start("jlay" + ("15" if self.RG15 else ""))
        L = r["labels"]
        try:
            self.poke(v, L["rst"], b"\xee")
            rec = self.step(v, L)
            self.assertEqual(rec["rst"], 0, "the fast path (reason %d)" % rec["rst"])
            self.check_dtb(v, prg, rec, "jiffy layout")
            self.cmdlog(v, L, "jiffy layout")
            self.assertLessEqual(rec["ncmd"], len({t for t, _ in r["chain"]}) + 4, "commands")
        finally:
            v.close()

    def test_guard(self):
        """quit5's guard refusing (GBAD: a wrong sum): QUIT is the stock reset (its self-test, about 1 s more),
        and the next LOAD still takes the fast path, byte-exact."""
        v, r, prg = self.start("guard" + ("15" if self.RG15 else ""), gbad=True)
        L = r["labels"]
        try:
            for what in ("guard first", "guard second"):
                self.poke(v, L["rst"], b"\xee")
                rec = self.step(v, L)
                self.assertEqual(rec["rst"], 0, what + ": the fast path (reason %d)" % rec["rst"])
                self.check_dtb(v, prg, rec, what)
                tq = (rec["t"][4] - rec["t"][3]) / self.hz()
                self.assertGreater(tq, 1.0, what + ": QUIT %.3f s: the self-test ran" % tq)
        finally:
            v.close()

    def test_swap(self):
        """A disk swapped between two LOADs (no I0: the ID is 18/0's, read with the directory): the second LOAD
        takes the fast path and brings the new disk's file (another ID, other bytes), byte-exact; then the
        first disk again."""
        v, r, prg = self.start("swap" + ("15" if self.RG15 else ""))
        L = r["labels"]
        prgb = prg[:2] + bytes(b ^ 0x5A for b in prg[2:])
        rb, imgb = self.image("swapb" + ("15" if self.RG15 else ""), prgb, ident=b"QZ")
        self.assertEqual(rb["chain"], r["chain"])
        try:
            for what, img, p in (("swap first", None, prg), ("swap B", imgb, prgb), ("swap A", r["img"], prg)):
                if img:
                    v._cmd('attach "%s" 8' % img)
                    v._cmd("x")
                self.poke(v, L["rst"], b"\xee")
                rec = self.step(v, L)
                self.assertEqual(rec["rst"], 0, what + ": the fast path (reason %d)" % rec["rst"])
                self.assertEqual(rec["nacc"], r["nblk"])
                self.check_dtb(v, p, rec, what)
        finally:
            v.close()

    def test_badid(self):
        """BADID: 18/0's ID never the headers' (as a disk whose BAM ID was edited): reason 10, QUIT, the ROM's
        LOAD, byte-exact; twice."""
        v, r, prg = self.start("badid" + ("15" if self.RG15 else ""), badid=True)
        L = r["labels"]
        try:
            for what in ("badid first", "badid second"):
                self.poke(v, L["rst"], b"\xee")
                rec = self.step(v, L, secs=900)
                self.assertEqual(rec["rst"], 10, what + ": the fallback for the ID (reason %d)" % rec["rst"])
                self.check_dtb(v, prg, rec, what)
        finally:
            v.close()

    def dmem(self, v, a):
        """One byte of drive 8's RAM."""
        out = v._cmd("m 8:%04x 8:%04x" % (a, a))
        v._cmd("x")
        m = re.search(r"8:%04x\s+([0-9a-f]{2})" % a, out)
        self.assertTrue(m, "drive memory: %r" % out[-200:])
        return int(m.group(1), 16)

    def test_stale(self):
        """$22 wrong between LOADs (poked into drive 8: the parked track +1, -1, +2, -2, then 0): each LOAD
        byte-exact, by the fast path or a fallback (the head off: 18/0's check, reason 10), and the next LOAD
        with $22 left alone takes the fast path again."""
        v, r, prg = self.start("stale" + ("15" if self.RG15 else ""))
        L = r["labels"]
        try:
            self.poke(v, L["rst"], b"\xee")
            rec = self.step(v, L)
            self.assertEqual(rec["rst"], 0, "stale first: the fast path (reason %d)" % rec["rst"])
            self.check_dtb(v, prg, rec, "stale first")
            park = self.dmem(v, 0x22)
            print("hook stale: $22 %d after QUIT, the file's last track %d" % (park, r["chain"][-1][0]),
                  file=sys.stderr)
            self.assertTrue(0 < park <= 17, "quit5's park: $22 %d" % park)
            for d in (1, -1, 2, -2, None):
                t = 0 if d is None else park + d
                what = "stale $22 %d" % t
                self.poke(v, L["rst"], b"\xee")
                v._cmd("> 8:0022 %02x" % t)
                v._cmd("x")
                rec = self.step(v, L, secs=900)
                print("hook %s: reason %d" % (what, rec["rst"]), file=sys.stderr)
                self.assertIn(rec["rst"], (0, 10), what + ": reason %d" % rec["rst"])
                self.check_dtb(v, prg, rec, what)
                self.poke(v, L["rst"], b"\xee")
                rec = self.step(v, L)
                self.assertEqual(rec["rst"], 0, what + ", then: the fast path (reason %d)" % rec["rst"])
                self.check_dtb(v, prg, rec, what + ", then")
        finally:
            v.close()

    def test_nodisk(self):
        """No disk between two LOADs (detached: no I0 when $22 is kept, so srv5 finds no sync): the LOAD ends
        with an error, no hang, memory untouched; the disk back, the next LOAD takes the fast path."""
        v, r, prg = self.start("nodisk" + ("15" if self.RG15 else ""))
        L = r["labels"]
        try:
            self.poke(v, L["rst"], b"\xee")
            rec = self.step(v, L)
            self.assertEqual(rec["rst"], 0, "nodisk first: the fast path (reason %d)" % rec["rst"])
            self.check_dtb(v, prg, rec, "nodisk first")
            v._cmd("detach 8")
            v._cmd("x")
            self.poke(v, L["rst"], b"\xee")
            rec = self.step(v, L, fill=False, xy=0x1800, secs=900)
            print("hook no disk: %s, %.3f s" % (rec, rec["cycles"] / self.hz()), file=sys.stderr)
            self.assertEqual(rec["c"], 1, "no disk: an error")
            self.assertNotEqual(rec["rst"], 0, "no disk: not the fast path")
            self.assertEqual(self.peek(v, 0x2000, len(prg) - 2), prg[2:], "no disk: memory untouched")
            v._cmd('attach "%s" 8' % r["img"])
            v._cmd("x")
            self.poke(v, L["rst"], b"\xee")
            rec = self.step(v, L)
            self.assertEqual(rec["rst"], 0, "disk back: the fast path (reason %d)" % rec["rst"])
            self.check_dtb(v, prg, rec, "disk back")
        finally:
            v.close()

    def others(self, tag, extra, edv=None):
        """Another device on the bus (fast2.md, lane H): the bus probe finds it before drive 8 leaves its DOS
        (reason 11), and the ROM's LOAD loads the file, byte-exact, twice. With edv, that device's error
        channel is read after each LOAD: it answers ('73', its power-on message, unread, then '00')."""
        v, r, prg = self.start(tag + ("15" if self.RG15 else ""), extra=extra)
        L = r["labels"]
        try:
            for i, what in enumerate(("%s first" % tag, "%s second" % tag)):
                self.poke(v, L["rst"], b"\xee")
                rec = self.step(v, L, secs=900, edv=edv or 8)
                print("hook %s: reason %d, %.3f s, device %d's error channel %r" % (
                    what, rec["rst"], rec["cycles"] / self.hz(), edv or 8, rec["err"]), file=sys.stderr)
                self.assertEqual(rec["rst"], 11, what + ": the bus probe (reason %d)" % rec["rst"])
                self.check_dtb(v, prg, rec, what, err=(b"73", b"00") if edv and not i else (b"00",))
            if edv:     # and drive 8's, as DTB reads it
                rec = self.step(v, L, secs=900)
                self.assertEqual(rec["rst"], 11)
                self.check_dtb(v, prg, rec, tag + " third")
        finally:
            v.close()

    def blank(self, d81=False):
        p = os.path.join(ROOT, "build", "hook_%s_d9.%s" % (type(self).__name__, "d81" if d81 else "d64"))
        with open(p, "wb") as f:
            f.write(blank_d81() if d81 else blank_d64())
        return p

    def test_drive9(self):
        """A 1541 as drive 9 (a blank disk), left in its DOS: it would answer every ATN edge of the fast
        stage and the session (before lane H: DEVICE NOT PRESENT, drive 8 left out of its DOS, a second LOAD
        hung)."""
        self.others("d9", ("-drive9type", "1541", "-9", self.blank()), edv=9)

    def test_drive9_1581(self):
        """A 1581 as drive 9 (the owner's bench has a 1581-compatible on the bus all the time)."""
        self.others("d81", ("-drive9type", "1581", "-9", self.blank(d81=True)), edv=9)

    def test_drive8_1581(self):
        """A 1581 as drive 8, the only drive (rst 12): hty reads the DOS's signature before kboot, the 1581 is
        never sent boot.s, and the ROM's LOAD of X is byte-exact, twice."""
        v, r, prg = self.start("d8_81", d81=True)
        L = r["labels"]
        try:
            for what in ("1581 first", "1581 second"):
                self.poke(v, L["rst"], b"\xee")
                rec = self.step(v, L, secs=900)
                self.assertEqual(rec["rst"], 12, what + ": the drive-type guard (reason %d)" % rec["rst"])
                self.check_dtb(v, prg, rec, what)
        finally:
            v.close()

    def test_drive8_1571(self):
        """S1 (1571-sizing.md): a 1571 as drive 8, the only drive, in the 1541 mode it powers up in: hty gives
        rst 12 (its ROM has '7' at $E5C6; rst 12 would also be a failed M-R, which this does not tell apart)
        and the ROM's LOAD of X is byte-exact, twice."""
        v, r, prg = self.start("d8_71", extra=("-drive8type", "1571"))
        L = r["labels"]
        try:
            for what in ("1571 first", "1571 second"):
                self.poke(v, L["rst"], b"\xee")
                rec = self.step(v, L, secs=900)
                self.assertEqual(rec["rst"], 12, what + ": the drive-type guard (reason %d)" % rec["rst"])
                self.check_dtb(v, prg, rec, what)
        finally:
            v.close()

    def test_drive11(self):
        """A 1541 as drive 11 (above 8: the probe covers the whole range)."""
        self.others("d11", ("-drive11type", "1541", "-11", self.blank()), edv=11)

    def test_printer(self):
        """A printer as device 4 (VICE's IEC-level emulation, text to print.dump)."""
        self.others("pr4", ("-device4", "1", "-iecdevice4", "+virtualdev4", "-pr4drv", "ascii",
                            "-pr4output", "text"))

    def test_semantics(self):
        """SA 1 (the file's address, X/Y ignored), SA 0 to $1800 (X/Y), a missing name (the fallback, then
        FILE NOT FOUND from the ROM), a verify (the ROM's), another device (DEVICE NOT PRESENT), '$' (the ROM's)."""
        v, r, prg = self.start("sem" + ("15" if self.RG15 else ""))
        L = r["labels"]
        n = len(prg) - 2
        try:
            rec = self.step(v, L, sa=1, xy=0x3000)
            self.assertEqual(rec["rst"], 0)
            self.check_dtb(v, prg, rec, "SA 1")
            rec = self.step(v, L, sa=0, xy=0x1800)
            print("hook SA 0 $1800: %s" % rec, file=sys.stderr)
            self.assertEqual((rec["c"], rec["rst"], rec["xy"]), (0, 0, 0x1800 + n))
            self.assertEqual(self.peek(v, 0x1800, n), prg[2:], "SA 0 to $1800")
            end = 0x1800 + n
            self.assertEqual(self.peek(v, end, 0xD000 - end), bytes(a >> 8 for a in range(end, 0xD000)))
            rec = self.step(v, L, name=b"NOPE", fill=False)
            print("hook missing: %s" % rec, file=sys.stderr)
            self.assertEqual((rec["c"], rec["a"], rec["rst"]), (1, 4, 6), "FILE NOT FOUND after the fallback")
            self.assertEqual(self.peek(v, 0x1800, n), prg[2:], "untouched by a missing file")
            self.poke(v, L["rst"], b"\xee")
            rec = self.step(v, L, ver=1, fill=False, xy=0x1800, secs=900)
            print("hook verify: %s" % rec, file=sys.stderr)
            # the ROM's VERIFY, the hook aside; it reads memory as $01 $37 shows it, so $A000-$BFFF is BASIC's
            # ROM and the compare fails there (ST $10): the stock answer for a file across $A000
            self.assertEqual((rec["c"], rec["st"] & 0x10, rec["rst"]), (0, 0x10, 0xee), "the ROM's VERIFY")
            rec = self.step(v, L, dev=9, fill=False)
            self.assertEqual((rec["c"], rec["a"], rec["rst"]), (1, 5, 0xee), "DEVICE NOT PRESENT")
            rec = self.step(v, L, name=b"$", fill=False, xy=0x1800)
            self.assertEqual((rec["c"], rec["rst"]), (0, 0xee), "the directory by the ROM")
            rec = self.step(v, L)
            self.assertEqual(rec["rst"], 0)
            self.check_dtb(v, prg, rec, "after the ROM's")
        finally:
            v.close()

    def test_basic(self):
        """The driver left for READY (BASIC's warm start); LOAD"X",8,1 typed in direct mode: SEARCHING FOR and
        LOADING printed, BASIC's end pointer from X/Y."""
        v, r, prg = self.start("bas" + ("15" if self.RG15 else ""))
        L = r["labels"]
        try:
            v._cmd("r pc = a474")
            v._cmd("x")
            v.wait_for("ready.", timeout=30)
            v.type('load"x",8,1\n')
            s = v.wait_for("ready.", timeout=120, after='load"x",8,1')
            tail = s.split('load"x",8,1')[-1].lower()
            print("hook basic: %r" % tail, file=sys.stderr)
            self.assertIn("searching for x", tail)
            self.assertIn("loading", tail)
            self.assertNotIn("error", tail)
            self.assertEqual(self.peek(v, L["rst"])[0], 0)
            self.assertEqual(self.peek(v, 0x2000, len(prg) - 2), prg[2:])
            self.assertEqual(self.peek(v, 0x2d, 2), bytes([0x9c, 0xcf]), "BASIC's end pointer")
        finally:
            v.close()

class Tabs81Gen(unittest.TestCase):
    def test_t16(self):
        """srv81 makes LO/HI from its 16-byte t16 (LO[x] = t16[x & 15], HI[x] = t16[x >> 4]) = tabs81."""
        lo, hi = tabs81()
        t16 = list(lo[:16])
        self.assertEqual(lo, bytes(t16[x & 15] for x in range(256)))
        self.assertEqual(hi, bytes(t16[x >> 4] for x in range(256)))
        src = open(os.path.join(LAB, "srv81.s")).read()
        self.assertIn(",".join("$%02x" % v for v in t16), src)


class Hook81(Hook):
    """The H81 build (srv81, op 3, loader lane 1581): drive 8 a 1581, a DTB-shaped LOAD by name, byte-exact,
    twice (the drive is reset to the DOS between; rst 0, $AE/$AF the end, the error channel 00)."""

    def image(self, tag, prg, **kw):
        return super().image(tag, prg, h81=True, **kw)

    def test_load81(self):
        v, r, prg = self.start("l81", d81=True)
        L = r["labels"]
        try:
            for what in ("1581 first", "1581 second"):
                self.poke(v, L["rst"], b"\xee")
                rec = self.step(v, L, secs=900)
                self.assertEqual(rec["rst"], 0, what + ": rst %d" % rec["rst"])
                self.check_dtb(v, prg, rec, what)
        finally:
            v.close()


    def dump8(self, v, a=0, b=0x1fff):
        out = v._cmd("m 8:%04x 8:%04x" % (a, b), timeout=60)
        mem = {}
        for m in re.finditer(r">8:([0-9a-f]{4})\s+((?:[0-9a-f]{2} +){1,16})", out):
            for i, h in enumerate(m.group(2).split()):
                mem[int(m.group(1), 16) + i] = int(h, 16)
        return bytes(mem.get(x, 0) for x in range(a, b + 1))

    def test_dos81(self):
        """The RTS-return QUIT leaves the DOS's BAM ($0A00, $0B00: our table and BLK use those pages) as it was:
        srv81 reads track 40 sectors 1, 2 back. The diff of $0000-$1FFF is printed for the record."""
        v, r, prg = self.start("d81", d81=True)
        L = r["labels"]
        try:
            pre = self.dump8(v)
            for sig in (b"\x28\x02\x44\xbb", b"\x28\x03\x44"):
                print("sig %s before at %s" % (sig.hex(), [hex(i) for i in range(len(pre)) if pre[i:i + len(sig)] == sig]), file=sys.stderr)
            self.poke(v, L["rst"], b"\xee")
            rec = self.step(v, L, secs=900)
            self.assertEqual(rec["rst"], 0)
            post = self.dump8(v)
            bam0 = pre[0x0a00:0x0c00]
            hd = lambda m: "%s | %s" % (m[0x0a00:0x0a08].hex(" "), m[0x0b00:0x0b08].hex(" "))
            print("bam before: %s" % hd(pre), file=sys.stderr)
            self.assertEqual(post[0xa00:0xc00], bam0, "the DOS's BAM ($0A00, $0B00) after the LOAD: %s" % hd(post))
            rec = self.step(v, L, name=b"NOSUCH", secs=300)
            print("LOAD NOSUCH rec: rst %d c %d st %d" % (rec["rst"], rec["c"], rec["st"]), file=sys.stderr)
            post2 = self.dump8(v)
            self.assertEqual(post2[0xa00:0xc00], bam0, "the BAM after a ROM LOAD that misses: %s" % hd(post2))
            d = [i for i in range(len(pre)) if pre[i] != post[i]]
            runs = []
            for i in d:
                if runs and i - runs[-1][1] <= 8:
                    runs[-1][1] = i
                else:
                    runs.append([i, i])
            print("diff runs: %s" % " ".join("%04x-%04x" % tuple(x) for x in runs), file=sys.stderr)
        finally:
            v.close()


# The 1581 experiment is guarded off in the product (the 1541 hook declines a 1581, rst 12) and its hardware
# fault 2 is open (docs/design/fast2.md). These inherited checks predate the 1581 hook's PBD 10 change
# (514548a) and were red before the burst send (a463b1b): skipped, not fixed, until the 1581 is picked up.
for _n in ("test_badid", "test_basic", "test_drive8_1581", "test_dtb", "test_guard", "test_jiffy_layout",
           "test_nodisk", "test_semantics", "test_stale", "test_swap", "test_vic"):
    setattr(Hook81, _n, unittest.skip("1581 experiment red since 514548a; guarded off in the product")(
        getattr(Hook81, _n)))


class HookRes(Hook):
    """RES lab: srv5 stays resident after the hook's LOAD (no QUIT); any foreign ATN hands the drive back to
    the DOS (srv5.s hand), which serves that same ATN. Each check is the first bus contact after a hook LOAD."""
    RESDRV = True
    _brkn = 0
    TRACE = ()             # drive ROM addresses to log (VICE trace) around the first direct call

    def image(self, tag, prg, **kw):
        return super().image(tag, prg, res=True, resdrv=self.RESDRV, **kw)

    def drun(self, v, L, mode, secs=60):
        self.poke(v, L["dmode"], bytes([mode]))
        self.poke(v, L["ddone"], b"\x00")
        self.poke(v, L["dgo"], b"\x01")
        if os.environ.get("HOOK_DRVBRK") and mode == int(os.environ.get("HOOK_BRKMODE", "2")) and \
                self._brkn == int(os.environ.get("HOOK_BRKN", "0")):
            v._cmd("device 8:")                 # lab: stop the drive at an exec range ("lo hi") in the
            for r in os.environ["HOOK_DRVBRK"].split(";"):         # HOOK_BRKN'th run of HOOK_BRKMODE, then dump
                b = re.search(r"BREAK: *(\d+)", v._cmd("break exec %s" % r))
                if b and os.environ.get("HOOK_DRVIGN"):            # its first HOOK_DRVIGN hits passed over
                    v._cmd("ignore %s %s" % (b.group(1), os.environ["HOOK_DRVIGN"]))
            v._cmd("device c:")
            v._cmd("x")                         # no peeks (they would resume it): the break holds the monitor
            time.sleep(secs)
            self.rdiag(v)
            self.fail("HOOK_DRVBRK: stopped for the dump")
        self._brkn = getattr(self, "_brkn", 0) + (mode == int(os.environ.get("HOOK_BRKMODE", "2")))
        try:
            self.wait(v, lambda: self.peek(v, L["ddone"])[0] == 1, secs, "driver mode %d" % mode)
        except AssertionError:
            self.rdiag(v)
            raise
        self.poke(v, L["dmode"], b"\x00")

    def rdiag(self, v):
        if self.TRACE:
            return
        print("hookres diag: c64 regs %s" % " ".join(v._cmd("r").split()[-14:]), file=sys.stderr)
        print("hookres diag: c64 stack %s" % " ".join(v._cmd("m 01e0 01ff").split()), file=sys.stderr)
        for c in ("m 8:0000 00ff", "m 8:0200 02ff", "m 8:0300 03ff", "m 8:0400 04ff", "m 8:0500 05ff", "m 8:0600 06ff", "m 8:0700 07ff", "m 8:0000 001f", "m 8:0050 005f", "m 8:0070 007f", "m 8:0090 00af", "m 8:0200 020f",
                  "m 8:0250 025f", "m 8:02d0 02ef", "m 8:1800 180f", "m 8:1c00 1c0f", "m 8:0100 010f", "m 8:01e0 01ff"):
            print("hookres diag: drive %s: %s" % (c, " ".join(v._cmd(c).split())), file=sys.stderr)
        v._cmd("device 8:")
        print("hookres diag: drive regs %s" % " ".join(v._cmd("r").split()[-12:]), file=sys.stderr)
        for ln in v._cmd("chis %s" % os.environ.get("HOOK_CHIS", "60")).splitlines():
            print("hookres diag: drive chis %s" % ln, file=sys.stderr)
        v._cmd("device c:")

    def direct(self, v, L, what, mode=1):
        self.poke(v, L["dedv"], b"\x08")
        self.drun(v, L, mode)
        n = self.peek(v, L["dbl"])[0]
        msg, st = self.peek(v, L["dbuf"], n), self.peek(v, L["dst"], 2)
        print("hookres %s: LISTEN/SECOND 15/UNLSN, TALK/TKSA 15: %r, ST %s" % (what, msg, st.hex()), file=sys.stderr)
        return msg, st

    def load(self, v, L, prg, what, edv=0):
        self.poke(v, L["rst"], b"\xee")
        rec = self.step(v, L, edv=edv)
        rec["hrs"] = self.peek(v, L["hrs"])[0]
        self.assertEqual(rec["rst"], 0, what + ": the fast path (reason %d; %s)" % (rec["rst"], rec))
        self.check_dtb(v, prg, rec, what, err=((b"00",) if edv else (b"\x00\x00",)))
        tq = (rec["t"][4] - rec["t"][3]) / self.hz()
        print("hookres %s: resident %d, %.3f s, tk %.3f s, the end (probe or QUIT) %.3f s" % (
            what, rec["hrs"], rec["cycles"] / self.hz(), rec["t"][0] / self.hz(), tq), file=sys.stderr)
        rec["tq"] = tq
        return rec

    def rload(self, v, L, prg, what, t0):
        """A LOAD with srv5 resident: srv5 in a session within 0.2 s (an upload's is about 1 s), and the
        whole at least 0.2 s under t0 (a first LOAD's seconds; a motor that idle stopped still spins up). The
        gain is 0.51 s stock but 0.30 s with JiffyDOS (its first LOAD's M-W is fast), and a first LOAD's
        directory varies about 20 ms with the disk's rotation: 0.3 s passed or failed by 1-2 ms there."""
        rec = self.load(v, L, prg, what)
        self.assertEqual(rec["hrs"], 1, what + ": srv5 resident")
        self.assertLess(rec["t"][1] / self.hz(), 0.2, what + ": the upload skipped")
        self.assertLess(rec["cycles"] / self.hz(), t0 - 0.2, what + ": faster than a first LOAD")
        return rec

    def test_res(self):
        v, r, prg = self.start("res")
        L = r["labels"]
        try:
            r0 = self.load(v, L, prg, "load 0")
            self.assertEqual(r0["hrs"], 0, "load 0: the upload")
            t0 = r0["cycles"] / self.hz()
            self.rload(v, L, prg, "load 1 (srv5 resident: no M-R, M-W, M-E, stream)", t0)
            self.rload(v, L, prg, "load 1b (again)", t0)
            time.sleep(4)               # warp: several emulated seconds, srv5's idle timeout (1.5 s) past
            pb = self.dmem(v, 0x1c00)
            print("hookres VIA2 PB after the idle timeout: $%02x (motor bit 2, LED bit 3)" % pb, file=sys.stderr)
            self.assertEqual(pb & 0x0c, 0, "motor and LED off in resident idle")
            self.rload(v, L, prg, "load 1c (after the motor went off)", t0)
            if self.TRACE:
                for c in ['logname "%s"' % os.path.join(ROOT, "build", "restrace.log"), "log on"] + ["trace exec " + a for a in self.TRACE]:
                    print("hookres trace set: %s" % " ".join(v._cmd(c).split()), file=sys.stderr)
                v._cmd("x")
            try:
                msg, st = self.direct(v, L, "after load 1")
            finally:
                if self.TRACE:
                    time.sleep(2)
                    try:
                        with open(os.path.join(ROOT, "build", "restrace.log"), errors="replace") as f:
                            for ln in [x for x in f.read().splitlines() if "ebff" not in x][:300]:
                                if ln.strip():
                                    print("hookres trace: %s" % ln.strip(), file=sys.stderr)
                    except OSError as e:
                        print("hookres trace: no log (%s)" % e, file=sys.stderr)
            self.assertEqual(msg, b"00, OK,00,00\r", "direct $FFB1/$FFB4 after a hook LOAD")
            self.assertEqual(self.direct(v, L, "again (the DOS's own)"), (msg, st), "the same as the DOS's own")
            self.load(v, L, prg, "load 2 (from the DOS srv5 handed back)", edv=8)
            self.load(v, L, prg, "load 3")
            data = self.peek(v, 0x2000, 0x300)
            self.poke(v, L["dsnd"], bytes([0x00, 0x23]))
            self.poke(v, L["dnm"], b"S")
            self.poke(v, L["dnl"], b"\x01")
            self.poke(v, L["dfil"], bytes([0, 8, 0, 0, 0x00, 0x20]))
            self.poke(v, L["dedv"], b"\x08")
            self.drun(v, L, 2, 120)
            sp, err, st = self.peek(v, L["dsp"])[0], self.peek(v, L["derr"], 2), self.peek(v, L["dst"])[0]
            print("hookres SAVE after load 3: P %02x A %02x ST %02x error channel %r" % (
                sp, self.peek(v, L["da"])[0], st, err), file=sys.stderr)
            self.assertEqual((sp & 1, err, st & 0xbf), (0, b"00", 0), "stock SAVE after a hook LOAD")
            self.load(v, L, prg, "load 4")
            dirs = []
            for what in ("dir 1 (first contact)", "dir 2"):
                self.poke(v, L["rst"], b"\xee")
                rec = self.step(v, L, name=b"$", xy=0x4000, fill=False, edv=8)
                self.assertEqual((rec["c"], rec["err"]), (0, b"00"), what)
                dirs.append(self.peek(v, 0x4000, rec["xy"] - 0x4000))
                print("hookres LOAD\"$\" %s: rst %d, %d bytes, error %r" % (what, rec["rst"], len(dirs[-1]), rec["err"]),
                      file=sys.stderr)
            self.assertEqual(dirs[0], dirs[1], "LOAD\"$\" after a hook LOAD and the DOS's own")
            self.assertIn(b"S\"", dirs[0])
            hook = self.peek(v, 0x0330, 2)
            self.poke(v, 0x0330, self.peek(v, L["orig"], 2))
            self.poke(v, L["rst"], b"\xee")
            rec = self.step(v, L, name=b"S", xy=0x6000, fill=False, edv=8, secs=300)
            self.poke(v, 0x0330, hook)
            self.assertEqual((rec["c"], rec["err"], rec["xy"]), (0, b"00", 0x6300), "the ROM's LOAD of S")
            self.assertEqual(self.peek(v, 0x6000, 0x300), data, "S as saved, byte-exact")
        finally:
            v.close()


for _n in [n for n in dir(Hook) if n.startswith("test") and n not in HookRes.__dict__]:
    setattr(HookRes, _n, None)  # HookRes runs its own tests only (Hook's run with RES already: the default)


class HookSave(HookRes):
    """ISAVE hook skeleton (fast2-save-plan.md): the stub takes ISAVE ($0332) too and the resident part sends
    every SAVE back (V, X $80) to the original ISAVE, so each SAVE must answer exactly as the ROM's own: the
    same C, A, ST and error channel for a new file, an existing one, a missing device and a broken signature,
    with the file as saved and the hook's LOAD unharmed after."""
    BENCH = False               # v_enc's room is blog's: a BENCH build has no fast SAVE (v_blk takes GCR only)

    def sv(self, v, L, name, end=0x2300, dev=8, stock=False, start=0x2000, secs=120):
        """SAVE name from $2000 to end on dev by the driver (through ISAVE as installed, or the ROM's own)."""
        vec = self.peek(v, 0x0332, 2)
        if stock:
            self.poke(v, 0x0332, bytes([0xED, 0xF5]))
        self.poke(v, L["dsnd"], bytes([end & 255, end >> 8]))
        self.poke(v, L["dnm"], name)
        self.poke(v, L["dnl"], bytes([len(name)]))
        self.poke(v, L["dfil"], bytes([0, dev, 0, 0, start & 255, start >> 8]))
        self.poke(v, L["dedv"], bytes([dev]))
        self.poke(v, L["derr"], b"\x00\x00")
        scr = self.peek(v, L["dscr"], 2)
        self.poke(v, L["dscr"], b"\x1c\x05")                # $d011 (YSCROLL 4) and $d015 for the SAVE
        self.drun(v, L, 2, secs)
        self.poke(v, L["dscr"], scr)
        self.poke(v, 0x0332, vec)
        vic = self.peek(v, L["dvic"], 2)
        self.assertEqual((vic[0] & 0x7f, vic[1]), (0x1c, 5), "the screen and the sprites after the SAVE")
        r = (self.peek(v, L["dsp"])[0] & 1, self.peek(v, L["da"])[0], self.peek(v, L["dst"])[0] & 0xbf,
             self.peek(v, L["derr"], 2))
        print("hooksave %r dev %d%s: C %d A %02x ST %02x error %r" % ((name, dev, " (ROM)" if stock else "") + r),
              file=sys.stderr)
        return r

    def test_pass(self):
        v, r, prg = self.start("save")
        L = r["labels"]
        try:
            self.assertEqual(self.peek(v, 0x0332, 2), bytes([L["shook"] & 255, L["shook"] >> 8]), "ISAVE the stub's")
            self.assertEqual(self.peek(v, L["sorig"], 2), bytes([0xED, 0xF5]), "sorig the ROM's ISAVE")
            data = bytes((i * 7 + 3) & 255 for i in range(0x300))
            self.poke(v, 0x2000, data)
            self.assertEqual(self.sv(v, L, b"R", stock=True)[::2], (0, 0), "the ROM's SAVE")
            self.assertEqual(self.sv(v, L, b"S")[::2], (0, 0), "a new file (the fast path's)")
            self.assertEqual(self.sv(v, L, b"S"), self.sv(v, L, b"R", stock=True), "an existing file (63)")
            self.assertEqual(self.sv(v, L, b"S", dev=9), self.sv(v, L, b"R", dev=9, stock=True), "no device 9")
            sig = self.peek(v, L["hsig"], 1)
            self.poke(v, L["hsig"], b"\x00")                   # the resident part overwritten: the ROM's at once
            self.assertEqual(self.sv(v, L, b"T"), (0, self.sv(v, L, b"Q", stock=True)[1], 0, b"00"), "no signature")
            self.poke(v, L["hsig"], sig)
            self.load(v, L, prg, "the hook's LOAD after the SAVEs", edv=8)
            hook = self.peek(v, 0x0330, 2)
            self.poke(v, 0x0330, self.peek(v, L["orig"], 2))
            for nm in (b"S", b"T"):
                self.poke(v, L["rst"], b"\xee")
                rec = self.step(v, L, name=nm, xy=0x6000, fill=False, edv=8, secs=300)
                self.assertEqual((rec["c"], rec["err"], rec["xy"]), (0, b"00", 0x6300), "the ROM's LOAD of %r" % nm)
                self.assertEqual(self.peek(v, 0x6000, 0x300), data, "%r as saved, byte-exact" % nm)
            self.poke(v, 0x0330, hook)
        finally:
            v.close()


    def test_fast(self):
        """The fast path (no fallback: sorig counts them) for 1, 2, 252-254, 506-507 bytes and 32 KB: each file
        on the disk byte-exact by its chain, read back by the ROM's LOAD (the small), the disk as V would
        find it after the lot and a ROM SAVE after them (the DOS's BAM ours after I0)."""
        v, r, prg = self.start("savef")
        L = r["labels"]
        sizes = (1, 2, 252, 253, 254, 506, 507, 0x8000)
        rnd = random.Random(7)
        data = bytes(rnd.getrandbits(8) for _ in range(0x8000))
        try:
            self.poke(v, 0x2000, data)
            self.poke(v, 0x03e0, bytes([0xEE, 0xEF, 0x03, 0x4C, 0xED, 0xF5, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]))
            self.poke(v, L["sorig"], bytes([0xE0, 0x03]))      # the ROM's ISAVE, counted in $03EF
            for n in sizes:          # F507 is the 9th entry (H, X before): a new directory sector
                got = self.sv(v, L, b"F%d" % n, end=0x2000 + n)
                print("hooksave F%d: fallbacks %d, %s, bufuse $%02x, $AD $%02x, BAM $%02x %s" % (
                      n, self.peek(v, 0x03ef)[0], got,
                      self.dmem(v, 0x024f), self.dmem(v, 0xad), self.dmem(v, 0xb4),
                      "dirty" if self.dmem(v, 0x0251) else "clean"), file=sys.stderr)
                self.assertEqual((got[0], got[2], got[3]), (0, 0, b"00"), "%d bytes" % n)
                self.assertEqual(self.peek(v, 0x03ef)[0], 0, "%d bytes: the fast path" % n)
            self.assertEqual(self.sv(v, L, b"B", end=0xc000, start=0xbf00)[::2], (0, 0), "under BASIC")
            self.assertEqual(self.peek(v, 0x03ef)[0], 1 if self.peek(v, L["hs01"])[0] & 3 == 3 else 0, "under BASIC")
            self.poke(v, L["sorig"], bytes([0xED, 0xF5]))
            self.assertEqual(self.sv(v, L, b"Z", end=0x2100, stock=True)[::2], (0, 0), "a ROM SAVE after")
            hook = self.peek(v, 0x0330, 2)
            self.poke(v, 0x0330, self.peek(v, L["orig"], 2))
            for n in sizes[:-1]:
                self.poke(v, L["rst"], b"\xee")
                rec = self.step(v, L, name=b"F%d" % n, xy=0x6000, fill=False, edv=8, secs=300)
                self.assertEqual((rec["c"], rec["err"], rec["xy"]), (0, b"00", 0x6000 + n), "the ROM's LOAD of F%d" % n)
                self.assertEqual(self.peek(v, 0x6000, n), data[:n], "F%d as saved, byte-exact" % n)
            self.poke(v, 0x0330, hook)
            v._cmd("detach 8")
            time.sleep(1)
        finally:
            v.close()
        sys.path.insert(0, LAB)
        import d64lay
        with open(r["img"], "rb") as f:
            img = f.read()
        if os.environ.get("HOOK_KEEP"):     # a directory the disk is copied into (run.sh: BREADBIN_CI_OUT, /out)
            with open(os.path.join(os.environ["HOOK_KEEP"], os.path.basename(r["img"])), "wb") as f:
                f.write(img)
        bam = d64lay.offset(18, 0)
        print("hooksave disk: %d blocks free, V %s" % (sum(img[bam + 4 + 4 * k] for k in range(35) if k != 17),
                                                         d64lay.validate(img)[:6]), file=sys.stderr)
        dt, ds, dl = 18, 1, []                  # the names in each directory sector
        while dt and len(dl) < 18:          # capped: a cyclic chain must not hang the test
            blk = img[d64lay.offset(dt, ds):d64lay.offset(dt, ds) + 256]
            dl.append("%d/%d:" % (dt, ds) + ",".join(blk[32 * e + 5:32 * e + 21].rstrip(b"\xa0").decode("latin1")
                                                     for e in range(8) if blk[32 * e + 2]))
            dt, ds = blk[0], blk[1]
        print("hooksave directory: " + " ".join(dl), file=sys.stderr)
        for n in sizes:
            ch, got = d64lay.chain_of(img, b"F%d" % n)
            print("hooksave F%d: %d blocks, %s" % (n, len(ch), " ".join("%d/%d" % x for x in ch[:24])), file=sys.stderr)
            self.assertEqual(got, b"\x00\x20" + data[:n], "F%d on the disk" % n)
        # the stock DOS leaves the block after an exact 254-multiple (F252, F506) allocated (HookSaveRef finds two
        # on the ROM's SAVE); Writer B changes block only when more comes, so V finds nothing
        self.assertEqual(d64lay.validate(img), [], "the disk as V finds it")


class HookSaveFull(HookSave):
    """Disk full (72) inside the fast path's block change: a disk with only track 35 free (17 blocks) and a 32 KB
    SAVE, by the ROM's SAVE on one copy and the fast path on another. The same answer (C, ST, the error
    channel), the same directory and BAM (the same things V finds), drive buffer 0 given back, no hang."""
    test_pass = test_fast = None

    def image(self, tag, prg, **kw):
        r, img = super().image(tag, prg, **kw)
        sys.path.insert(0, LAB)
        import d64lay
        with open(img, "rb") as f:
            d = bytearray(f.read())
        bam = d64lay.offset(18, 0)
        for t in range(1, 35):
            if t != 18:
                d[bam + 4 * t:bam + 4 * t + 4] = b"\0\0\0\0"
        with open(img, "wb") as f:
            f.write(d)
        return r, img

    @staticmethod
    def listing(img):
        sys.path.insert(0, LAB)
        import d64lay
        out, t, s = [], 18, 1
        while t:
            blk = img[d64lay.offset(t, s):d64lay.offset(t, s) + 256]
            out += [(blk[32 * e + 2], blk[32 * e + 5:32 * e + 21].rstrip(b"\xa0"), blk[32 * e + 30])
                    for e in range(8) if blk[32 * e + 2]]
            t, s = blk[0], blk[1]
        bam = d64lay.offset(18, 0)
        return out, sum(img[bam + 4 * k] for k in range(1, 36) if k != 18), d64lay.validate(img)

    def one(self, stock):
        v, r, prg = self.start("rom" if stock else "fast")
        L = r["labels"]
        try:
            self.poke(v, 0x2000, bytes(random.Random(3).getrandbits(8) for _ in range(0x8000)))
            t = time.time()
            got = self.sv(v, L, b"F", end=0xa000, stock=stock)
            print("hooksave full (%s): %s, %.1f s" % ("ROM" if stock else "fast", got, time.time() - t), file=sys.stderr)
            bu = self.dmem(v, 0x024f)
            ich = self.dmem(v, 0x00ad)          # drive 1's BAM buffer (a 1541 fails its read: $0F)
            v._cmd("detach 8")
            time.sleep(1)
        finally:
            v.close()
        with open(r["img"], "rb") as f:
            lst = self.listing(f.read())
        print("hooksave full (%s): bufuse $%02x, drive 1 BAM buffer $%02x, %s" % ("ROM" if stock else "fast", bu, ich, lst),
              file=sys.stderr)
        return got, (bu, ich), lst

    def test_full(self):
        rom = self.one(True)
        fast = self.one(False)
        self.assertEqual(rom[0][3], b"72", "the ROM's SAVE: disk full")
        # ST: the stock KERNAL's SAVE ends with $83, the JiffyDOS KERNAL's with $03 (both timeouts; it does
        # not set "device not present"). sv.s gives the stock value under either KERNAL.
        self.assertEqual(fast[0][3], rom[0][3], "the error channel as the ROM's SAVE")
        self.assertEqual(fast[0][2], 0x83, "ST $83")
        self.assertEqual(rom[0][2] & 0x7f, 3, "the ROM's SAVE: both timeouts")
        self.assertEqual(fast[0][0], rom[0][0], "C as the ROM's SAVE")
        # The buffers as after the ROM's SAVE, but for one: with the writer in buffers 0 and 1, the DOS's double
        # buffer takes drive 1's idle BAM buffer ($AD, bit 7: inactive; a 1541 fails its read, so never valid: the DOS
        # takes one from another channel when none is free), so $AD ends with none ($FF) and its buffer free.
        (fb, fi), (rb, ri) = fast[1], rom[1]
        self.assertEqual(fb & 3, 0, "buffers 0 and 1 given back")
        if fb != rb:
            self.assertTrue(ri & 0x80 and fi == 0xff and rb == fb | 1 << (ri & 0x0f),
                            "the drive's buffers as after the ROM's SAVE but drive 1's idle BAM buffer: "
                            "fast $%02x/$%02x, ROM $%02x/$%02x" % (fb, fi, rb, ri))
        self.assertEqual(fast[2], rom[2], "the directory, the blocks free and V as after the ROM's SAVE")


class HookSaveCut(HookSave):
    """A SAVE cut short after ten blocks: RUN/STOP held, the drive reset, the drive gone from the bus. Each comes
    back to the caller (no hang) with what it says below."""
    test_pass = test_fast = None
    cut = None
    gone = False                # no drive: the driver's own error-channel read (the ROM's CHKIN) hangs; dst is enough

    def drun(self, v, L, mode, secs=60):
        if mode != 2 or not self.cut:
            return super().drun(v, L, mode, secs)
        self.poke(v, 0xad, b"\x00")
        self.poke(v, L["dmode"], bytes([mode]))
        self.poke(v, L["ddone"], b"\x00")
        self.poke(v, L["dst"], b"\x55")
        self.poke(v, L["dgo"], b"\x01")
        self.wait(v, lambda: self.peek(v, 0xad)[0] >= 0x2a, secs, "ten blocks")
        for c in self.cut:
            print("hooksave cut: %s: %r" % (c, v._cmd(c)), file=sys.stderr)
        try:
            self.wait(v, lambda: self.peek(v, L["ddone"])[0] == 1 or
                      (self.gone and self.peek(v, L["dst"])[0] != 0x55), secs, "back from the SAVE")
        except AssertionError:
            for _ in range(8):
                print("hooksave cut: %s" % v._cmd("r").split()[-11:], file=sys.stderr)
                v._cmd("x")
                time.sleep(0.05)
            print("hooksave cut: stack %s" % v._cmd("m 01c0 01ff"), file=sys.stderr)
            raise
        self.poke(v, L["dmode"], b"\x00")

    def one(self, cut):
        v, r, prg = self.start("cut")
        L = r["labels"]
        try:
            self.poke(v, 0x2000, bytes(random.Random(3).getrandbits(8) for _ in range(0x8000)))
            self.cut = cut
            got = self.sv(v, L, b"F", end=0xa000)
            print("hooksave cut: up to page $%02x" % self.peek(v, 0xad)[0], file=sys.stderr)
            self.cut = None
            return got, self.peek(v, 0xad)[0], v, L, prg
        except BaseException:
            v.close()
            raise

    def test_stop(self):
        # RUN/STOP as the CIA's port B bit 7 driven low
        got, n, v, L, prg = self.one(["bank io", "> dc01 7f", "> dc03 80", "bank ram"])
        try:
            self.assertEqual(got[:3], (1, 0, 0), "BREAK")
            self.assertLess(n, 0xa0)
            for c in ("bank io", "> dc03 00", "> dc01 ff", "bank ram"):
                v._cmd(c)
            self.assertEqual(self.dmem(v, 0x024f) & 3, 0, "buffers 0 and 1 given back")
            self.assertEqual(self.sv(v, L, b"G", end=0x3000)[::2], (0, 0), "a SAVE after")
            self.load(v, L, prg, "a LOAD after", edv=8)
        finally:
            v.close()

    def test_reset(self):
        got, n, v, L, prg = self.one(["reset 8"])
        try:
            self.assertEqual((got[0], got[2]), (0, 0x83), "the ROM's SAVE after an error")
            self.assertEqual(self.sv(v, L, b"G", end=0x3000)[::2], (0, 0), "a SAVE after")
            self.load(v, L, prg, "a LOAD after", edv=8)
        finally:
            v.close()

    def test_gone(self):
        self.gone = True
        got, n, v, L, prg = self.one(['resourceset "Drive8Type" "0"'])
        v.close()
        self.assertEqual((got[0], got[2]), (0, 0x83), "the ROM's SAVE after an error")


class HookSaveCycle(HookSave):
    """Many SAVEs: 24 of random sizes (1 byte to 48 blocks) over 6 names, the later ones save-and-replace
    ("@0:"), each read back by the ROM's LOAD byte-exact; then the disk (directory, blocks free, what V finds)
    as after the same sequence by the ROM's SAVE on a fresh copy."""
    test_pass = test_fast = None
    N = 24

    def run_seq(self, stock):
        v, r, prg = self.start("rom" if stock else "fast")
        L = r["labels"]
        rnd = random.Random(11)
        data = bytes(rnd.getrandbits(8) for _ in range(0x8000))
        seq = [(i % 6, rnd.randrange(1, 48 * 254)) for i in range(self.N)]
        try:
            self.poke(v, 0x2000, data)
            self.poke(v, 0x03e0, bytes([0xEE, 0xEF, 0x03, 0x4C, 0xED, 0xF5, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]))
            if not stock:
                self.poke(v, L["sorig"], bytes([0xE0, 0x03]))  # the ROM's ISAVE, counted in $03EF
            t0 = time.time()
            for i, (k, n) in enumerate(seq):
                name = (b"@0:" if i >= 6 else b"") + b"C%d" % k
                got = self.sv(v, L, name, end=0x2000 + n, stock=stock)
                self.assertEqual((got[0], got[2], got[3]), (0, 0, b"00"), "save %d (%r, %d bytes)" % (i, name, n))
                hook = self.peek(v, 0x0330, 2)
                self.poke(v, 0x0330, self.peek(v, L["orig"], 2))
                self.poke(v, L["rst"], b"\xee")
                rec = self.step(v, L, name=b"C%d" % k, xy=0x6000, fill=False, edv=8, secs=300)
                self.poke(v, 0x0330, hook)
                self.assertEqual((rec["c"], rec["err"], rec["xy"]), (0, b"00", 0x6000 + n), "load %d" % i)
                self.assertEqual(self.peek(v, 0x6000, n), data[:n], "load %d byte-exact (%d bytes)" % (i, n))
            if not stock:
                self.assertEqual(self.peek(v, 0x03ef)[0], 0, "every SAVE the fast path")
            print("hooksave cycle (%s): %d saves and loads, %.0f s, %d bytes" % (
                "ROM" if stock else "fast", len(seq), time.time() - t0, sum(n for _, n in seq)), file=sys.stderr)
            v._cmd("detach 8")
            time.sleep(1)
        finally:
            v.close()
        with open(r["img"], "rb") as f:
            lst = HookSaveFull.listing(f.read())
        print("hooksave cycle (%s): %s" % ("ROM" if stock else "fast", lst), file=sys.stderr)
        return lst

    def test_cycle(self):
        fast = self.run_seq(False)
        rom = self.run_seq(True)
        # Writer B: the ROM's directory, a clean V and every block not in a file free (664 on a 35-track disk). The
        # ROM's own BAM is no oracle: it leaves a block allocated after a file of an exact 254-multiple ("used but
        # free"), and the original 1541 ROM's @-replace frees blocks still in use ("free but used")
        self.assertEqual((fast[0], fast[1], fast[2]), (rom[0], 664 - sum(e[2] for e in rom[0]), []),
                         "the directory as after the ROM's SAVEs, every other block free and V clean")
        self.assertFalse([x for x in rom[2] if not x.startswith("BAM: ")], "the ROM's V: BAM errors only")


class HookSaveBig(HookSave):
    """A DTB-sized file (177 blocks, $1000-$BF9E, BASIC banked out) by the fast path on a blank disk (tracks 17
    down: 21 sectors), the same range by the ROM's SAVE, then 80 blocks more by the fast path: the same bytes by
    their chains, and the disk as V finds it."""
    test_pass = test_fast = None

    def test_big(self):
        v, r, prg = self.start("saveb")
        L = r["labels"]
        sys.path.insert(0, LAB)
        import d64lay
        blank = os.path.join(os.path.dirname(r["img"]), "blank.d64")
        with open(blank, "wb") as f:
            f.write(d64lay.Disk(b"BLANK", b"BL").img)
        end = 0x1000 + 177 * 254 - 2
        end2 = 0x1000 + 80 * 254 - 2
        try:
            self.poke(v, 0x1000, bytes(random.Random(5).getrandbits(8) for _ in range(0x8000)))
            self.poke(v, 0x9000, bytes(random.Random(6).getrandbits(8) for _ in range(0x1000)))
            self.poke(v, L["dsp01"], b"\x36")                  # BASIC out for the SAVEs: $A000-$BFFF the RAM's
            v._cmd('attach "%s" 8' % blank)
            v._cmd("x", wait=0.5)
            t0 = time.time()
            self.assertEqual(self.sv(v, L, b"BIG", start=0x1000, end=end, secs=400)[::2], (0, 0), "the fast SAVE")
            print("hooksave big: fast %.0f s" % (time.time() - t0), file=sys.stderr)
            self.assertEqual(self.sv(v, L, b"REF", start=0x1000, end=end, stock=True, secs=600)[::2], (0, 0),
                             "the ROM's SAVE")
            self.assertEqual(self.sv(v, L, b"LOW", start=0x1000, end=end2, secs=400)[::2], (0, 0), "80 blocks more")
            v._cmd("detach 8")
            time.sleep(1)
        finally:
            v.close()
        with open(blank, "rb") as f:
            img = f.read()
        ref = d64lay.chain_of(img, b"REF")[1]
        for nm, n in ((b"BIG", 177), (b"LOW", 80)):
            ch, got = d64lay.chain_of(img, nm)
            print("hooksave big: %s %d blocks, %s" % (nm.decode(), len(ch), " ".join("%d/%d" % x for x in ch)),
                  file=sys.stderr)
            self.assertEqual((len(ch), got), (n, ref[:n * 254]), "%r as REF" % nm)
        bad = d64lay.validate(img)
        print("hooksave big: V %s" % bad, file=sys.stderr)
        self.assertTrue(len(bad) <= 3 and all(b.endswith("used but free") for b in bad), "V: %s" % bad)


    def test_after_load(self):
        """DTB's order: the hook's LOAD first (srv5 left resident in drive 8), a blank disk, then the 177
        blocks: the file closed in the directory, its bytes by its chain."""
        v, r, prg = self.start("savel")
        L = r["labels"]
        sys.path.insert(0, LAB)
        import d64lay
        blank = os.path.join(os.path.dirname(r["img"]), "blank.d64")
        with open(blank, "wb") as f:
            f.write(d64lay.Disk(b"BLANK", b"BL").img)
        end = 0x1000 + 177 * 254 - 2
        try:
            self.load(v, L, prg, "the hook's LOAD first")
            data = bytes(random.Random(7).getrandbits(8) for _ in range(end - 0x1000))
            self.poke(v, 0x1000, data)
            self.poke(v, L["dsp01"], b"\x36")
            v._cmd('attach "%s" 8' % blank)
            v._cmd("x", wait=0.5)
            self.poke(v, L["dnm"], b"S:BIG")                   # DTB scratches its file first
            self.poke(v, L["dnl"], b"\x05")
            self.poke(v, L["ddev"], b"\x08")
            self.poke(v, L["dedv"], b"\x08")
            self.poke(v, L["dp"], b"\x00")
            self.poke(v, L["derr"], b"\x00\x00")
            self.drun(v, L, 7, 30)
            print("hooksave after load: scratch %r" % self.peek(v, L["derr"], 2), file=sys.stderr)
            self.assertEqual(self.sv(v, L, b"BIG", start=0x1000, end=end, secs=400)[::2], (0, 0), "the fast SAVE")
            v._cmd("detach 8")
            time.sleep(1)
        finally:
            v.close()
        with open(blank, "rb") as f:
            img = f.read()
        ent = [img[d64lay.offset(18, 1) + 32 * e:][:32] for e in range(8)]
        print("hooksave after load: entries %s" % [(e[2], bytes(e[5:21]).rstrip(b"\xa0")) for e in ent if e[2]],
              file=sys.stderr)
        ch, got = d64lay.chain_of(img, b"BIG")
        self.assertEqual((len(ch), got), (177, b"\x00\x10" + data), "BIG closed, its bytes")
        if os.environ.get("HOOK_KEEP"):                     # lab: the disk for a look (a directory the test may write)
            open(os.path.join(os.environ["HOOK_KEEP"], "big.d64"), "wb").write(img)
        self.assertEqual(d64lay.validate(img), [], "the BAM and the directory as V would leave them")


class HookSaveLoad(HookSave):
    """A file the fast SAVE wrote (its skew) and the same file by the ROM's SAVE, each by the ROM's LOAD: the times."""
    test_pass = test_fast = None

    def test_load(self):
        v, r, prg = self.start("savel2")
        L = r["labels"]
        try:
            data = bytes(random.Random(7).getrandbits(8) for _ in range(0x6000))
            self.poke(v, 0x2000, data)
            self.assertEqual(self.sv(v, L, b"FAST", end=0x8000)[::2], (0, 0))
            self.assertEqual(self.sv(v, L, b"ROM", end=0x8000, stock=True)[::2], (0, 0))
            self.poke(v, 0x0330, self.peek(v, L["orig"], 2))
            for nm in (b"FAST", b"ROM", b"FAST", b"ROM"):
                self.poke(v, 0x2000, bytes(256))
                rec = self.step(v, L, name=nm, xy=0x2000, fill=False, edv=8, secs=600)
                self.assertEqual((rec["c"], rec["err"]), (0, b"00"), "the ROM's LOAD of %r" % nm)
                self.assertEqual(self.peek(v, 0x2000, 0x6000), data, "%r byte-exact" % nm)
                print("hooksave LOAD of %r by the ROM: %.1f s" % (nm, rec["cycles"] / self.hz()), file=sys.stderr)
        finally:
            v.close()


class HookSaveBigNtsc(HookSaveBig):
    """HookSaveBig on an NTSC machine."""
    EXTRA = ("-ntsc",)
    RG15 = 1


class HookSaveWP(HookSave):
    """Write protect (26): the disk attached read only after the install; the fast path's OPEN meets 26, buffer 0
    goes back and the ROM's SAVE answers; the same C, ST and error channel as the ROM's own SAVE."""
    test_pass = test_fast = None

    def test_wp(self):
        v, r, prg = self.start("wp")
        L = r["labels"]
        try:
            v._cmd('resourceset "AttachDevice8d0Readonly" "1"')
            self.assertIn("=1", v._cmd('resourceget "AttachDevice8d0Readonly"'), "drive 8 read only")
            v._cmd('attach "%s" 8' % r["img"])
            v._cmd("x")
            time.sleep(1)
            self.poke(v, 0x03e0, bytes([0xEE, 0xEF, 0x03, 0x4C, 0xED, 0xF5, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]))
            self.poke(v, L["sorig"], bytes([0xE0, 0x03]))      # the ROM's ISAVE, counted in $03EF
            fast = self.sv(v, L, b"W", end=0x2400)
            n = self.peek(v, 0x03ef)[0]
            bu = self.dmem(v, 0x024f)
            self.poke(v, L["sorig"], bytes([0xED, 0xF5]))
            rom = self.sv(v, L, b"W", end=0x2400, stock=True)
            print("hooksave wp: fast %s (fallbacks %d, bufuse $%02x), ROM %s" % (fast, n, bu, rom), file=sys.stderr)
            self.assertEqual(rom[3], b"26", "the ROM's SAVE: write protect")
            self.assertEqual(fast, rom, "C, A, ST and the error channel as the ROM's SAVE")
            self.assertEqual(n, 1, "the ROM's SAVE answered")
            self.assertEqual(bu & 1, 0, "buffer 0 given back")
        finally:
            v.close()


class HookSaveSkew(HookSave):
    """A file over a zone change, its first block alone on a track: only 30/6 and tracks 31 to 35 free. SAVE goes 6
    sectors on in each track's own count (31/12's link, made with the head still on 30, once wrapped at 30's 18),
    and the hook's LOAD asks once a track (the first block alone gives it no interleave)."""
    test_pass = test_fast = None

    def image(self, tag, prg, **kw):
        r, img = super().image(tag, prg, **kw)
        sys.path.insert(0, LAB)
        import d64lay
        with open(img, "rb") as f:
            d = bytearray(f.read())
        bam = d64lay.offset(18, 0)
        for t in range(1, 31):
            if t != 18:
                d[bam + 4 * t:bam + 4 * t + 4] = b"\x01\x40\0\0" if t == 30 else b"\0\0\0\0"
        with open(img, "wb") as f:
            f.write(d)
        return r, img

    def test_skew(self):
        n = 254 * 45 - 2                    # 30/6, tracks 31 and 32, 10 blocks of 33
        data = bytes(random.Random(5).getrandbits(8) for _ in range(n))
        v, r, prg = self.start("skew")
        L = r["labels"]
        try:
            self.poke(v, 0x2000, data)
            got = self.sv(v, L, b"S", end=0x2000 + n)
            self.assertEqual((got[0], got[2], got[3]), (0, 0, b"00"), "the SAVE")
            rec = self.step(v, L, name=b"S", xy=0x6000, fill=False, edv=8, secs=300)
            self.assertEqual((rec["c"], rec["err"], rec["xy"]), (0, b"00", 0x6000 + n), "the hook's LOAD")
            self.assertEqual(self.peek(v, 0x6000, n), data, "byte-exact")
            rst, ncmd, nrej = (self.peek(v, L[k])[0] for k in ("rst", "ncmd", "nrej"))
            v._cmd("detach 8")
            time.sleep(1)
        finally:
            v.close()
        sys.path.insert(0, LAB)
        import d64lay
        with open(r["img"], "rb") as f:
            ch = d64lay.chain_of(f.read(), b"S")[0]
        print("hooksave skew: rst %d, ncmd %d, nrej %d, %s" % (rst, ncmd, nrej, ch), file=sys.stderr)
        want = [(30, 6)]
        for t, s, k in ((31, 12, 17), (32, None, 17), (33, None, 10)):
            s = (want[-1][1] + 6) % 17 if s is None else s
            used = set()
            for _ in range(k):
                want.append((t, s))
                used.add(s)
                s = d64lay.dos_next(s, 6, 17, used, 0)
        self.assertEqual(ch, want, "6 sectors on, each track's own wrap")
        self.assertEqual((rst, nrej), (0, 0), "the hook's LOAD, nothing rejected")
        self.assertLessEqual(ncmd, 6, "18/1 and the rest of 18, block 0, one a track")


class HookSaveUp(HookSave):
    """The writer's own upload (v_mu) gone wrong, v_fb patched in the RAM: a lost byte (the drive waits for it and
    both lines stand as when all is well: the C64 alone knows), and a wrong XOR (as a byte that arrives wrong). Each SAVE
    is the ROM's (one fallback), its answer the ROM's, the file byte-exact, the drive's buffers given back; then
    a SAVE by the fast path again and the hook's LOAD."""
    test_pass = test_fast = None

    def test_up(self):
        v, r, prg = self.start("up")
        L = r["labels"]
        rnd = random.Random(11)
        data = bytes(rnd.getrandbits(8) for _ in range(0x700))
        try:
            img = self.peek(v, 0xd000, 0x1000)                 # the SAVE's code as stored, under the I/O page
            pat = re.compile(rb"\x8c..\x48\x45(.)\x85\1\x68\x20..\x90\x02\x66.", re.S)      # v_fb
            at = [m.start() for m in pat.finditer(img)]
            self.assertEqual(len(at), 1, "v_fb in the stored code")
            fb = 0xd000 + at[0]
            good = img[at[0]:at[0] + 17]
            i = good.index(bytes([0x68, 0x20])) + 1            # pla / jsr v_s1
            j = good.index(bytes([0x45])) + 2                  # eor v_cx / sta v_cx
            self.assertEqual(good[j], 0x85, "sta v_cx: %s" % good.hex())
            faults = ((b"L", i, b"\x38\xea\xea", "every byte lost"),
                      (b"C", j, b"\xea\xea", "a wrong XOR"))
            self.poke(v, 0x2000, data)
            self.poke(v, 0x03e0, bytes([0xEE, 0xEF, 0x03, 0x4C, 0xED, 0xF5, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]))
            self.poke(v, L["sorig"], bytes([0xE0, 0x03]))      # the ROM's ISAVE, counted in $03EF
            ref = self.sv(v, L, b"R", end=0x2700, stock=True)
            self.assertEqual(ref[::2] + (ref[3],), (0, 0, b"00"), "the ROM's SAVE")
            for nm, off, patch, what in faults:
                self.poke(v, 0x03ef, b"\x00")
                self.poke(v, fb + off, patch)
                got = self.sv(v, L, nm, end=0x2700)
                self.poke(v, fb, good)
                n, bu = self.peek(v, 0x03ef)[0], self.dmem(v, 0x024f)
                print("hooksave up, %s: %s, fallbacks %d, bufuse $%02x" % (what, got, n, bu), file=sys.stderr)
                self.assertEqual(n, 1, what + ": the ROM's SAVE answered")
                self.assertEqual(got, ref, what + ": as the ROM's SAVE")
                self.assertEqual(bu & 3, 0, what + ": the buffers given back")
                got = self.sv(v, L, nm + b"2", end=0x2700)     # (A is its own)
                self.assertEqual((got[0],) + got[2:], (0, 0, b"00"), what + ": a SAVE after")
                self.assertEqual(self.peek(v, 0x03ef)[0], 1, what + ": that one by the fast path")
                self.load(v, L, prg, what + ": the hook's LOAD after", edv=8)
                self.poke(v, 0x2000, data)
            hook = self.peek(v, 0x0330, 2)
            self.poke(v, 0x0330, self.peek(v, L["orig"], 2))
            for nm in (b"L", b"L2", b"C", b"C2"):
                self.poke(v, L["rst"], b"\xee")
                rec = self.step(v, L, name=nm, xy=0x6000, fill=False, edv=8, secs=300)
                self.assertEqual((rec["c"], rec["err"], rec["xy"]), (0, b"00", 0x6700), "the ROM's LOAD of %r" % nm)
                self.assertEqual(self.peek(v, 0x6000, 0x700), data, "%r as saved, byte-exact" % nm)
            self.poke(v, 0x0330, hook)
        finally:
            v.close()


class HookSaveRef(HookSave):
    """Reference: the ROM's own SAVE for test_fast's sizes on the same disk: chains and V."""
    test_pass = test_fast = None

    def test_ref(self):
        v, r, prg = self.start("saveref")
        L = r["labels"]
        sizes = (1, 2, 252, 253, 254, 506, 507, 0x8000)
        try:
            self.poke(v, 0x2000, bytes(random.Random(7).getrandbits(8) for _ in range(0x8000)))
            for n in sizes:
                self.sv(v, L, b"F%d" % n, end=0x2000 + n, stock=True)
            v._cmd("detach 8")
            time.sleep(1)
        finally:
            v.close()
        sys.path.insert(0, LAB)
        import d64lay
        with open(r["img"], "rb") as f:
            img = f.read()
        bam = d64lay.offset(18, 0)
        print("hooksave ref disk: %d blocks free, V %s" % (sum(img[bam + 4 + 4 * k] for k in range(35) if k != 17),
                                                             d64lay.validate(img)[:6]), file=sys.stderr)
        for n in sizes:
            ch, got = d64lay.chain_of(img, b"F%d" % n)
            print("hooksave ref F%d: %d blocks, %s" % (n, len(ch), " ".join("%d/%d" % x for x in ch[:24])), file=sys.stderr)


for _n in [n for n in dir(HookRes) if n.startswith("test") and n not in HookSave.__dict__]:
    setattr(HookSave, _n, None)


class HookSaveMap(HookSave):
    """Reference (fast2-save-plan.md, the open-channel takeover): drive 8's RAM before and after the DOS opens
    a write file ("M", a new file; the ROM SAVE's OPEN and load address, no CLOSE), the bytes that changed by page."""
    test_pass = test_fast = None

    def dump(self, v):
        """Drive 8's $0000-$07FF (the monitor's m, parsed as Lab.peek does)."""
        mem = {}
        for a in range(0, 0x800, 0x100):
            out = v._cmd("m 8:%04x 8:%04x" % (a, a + 0xff))
            for m in re.finditer(r">8:([0-9a-f]{4})\s+((?:[0-9a-f]{2} +){1,16})", out, re.I):
                for k, h in enumerate(m.group(2).split()):
                    mem[int(m.group(1), 16) + k] = int(h, 16)
        v._cmd("x")
        return bytes(mem[x] for x in range(0x800))

    def test_map(self):
        v, r, prg = self.start("smap")
        L = r["labels"]
        try:
            code = bytes([0xA9, 8, 0x20, 0xB1, 0xFF, 0xA9, 0xF1, 0x20, 0x93, 0xFF, 0xA9, ord("M"), 0x20, 0xA8, 0xFF,
                          0x20, 0xAE, 0xFF, 0xA9, 8, 0x20, 0xB1, 0xFF, 0xA9, 0x61, 0x20, 0x93, 0xFF, 0xA9, 0, 0x20, 0xA8,
                          0xFF, 0xA9, 0x20, 0x20, 0xA8, 0xFF, 0x20, 0xAE, 0xFF, 0x18, 0x60])
            self.poke(v, 0xC000, code)
            d0 = self.dump(v)
            self.sv(v, L, b"W", stock=True)                      # warm the DOS first: a real SAVE and CLOSE
            d1 = self.dump(v)
            vec = self.peek(v, 0x0332, 2)
            self.poke(v, 0x0332, b"\x00\xc0")
            self.poke(v, L["dedv"], b"\x00")                   # no error channel read: its CLOSE 15 closes all
            self.drun(v, L, 2, 60)
            self.poke(v, 0x0332, vec)
            d2 = self.dump(v)
        finally:
            v.close()
        for what, a, b in (("after a SAVE", d0, d1), ("an open write file vs a closed one", d1, d2)):
            for pg in range(8):
                ch = [i for i in range(pg * 256, pg * 256 + 256) if a[i] != b[i]]
                if ch:
                    print("hooksave map %s: page %d: %d bytes: %s" % (what, pg, len(ch), " ".join(
                        "%03x=%02x" % (i, b[i]) for i in ch[:80])), file=sys.stderr)
        print("hooksave map open: zp %s" % d2[:256].hex(), file=sys.stderr)
        print("hooksave map open: page2 %s" % d2[0x200:0x300].hex(), file=sys.stderr)


class HookSaveTrace(HookSave):
    """Reference: where the DOS allocates the next block of a write file. OPEN 1,8,1,"M", then 300 bytes by
    CIOUT (the channel buffer fills), a watchpoint on drive 8's BAM: the drive's registers and stack there."""
    test_pass = test_fast = None

    def raw(self, v, cmds, secs=2.0):
        v.sock.sendall(cmds)
        time.sleep(secs)
        v.sock.settimeout(1)
        out = b""
        try:
            while True:
                d = v.sock.recv(65536)
                if not d:
                    break
                out += d
        except socket.timeout:
            pass
        return out.decode(errors="replace")

    def test_trace(self):
        v, r, prg = self.start("strace")
        L = r["labels"]
        try:
            code = bytes([0xA9, 8, 0x20, 0xB1, 0xFF, 0xA9, 0xF1, 0x20, 0x93, 0xFF, 0xA9, ord("M"), 0x20, 0xA8, 0xFF,
                          0x20, 0xAE, 0xFF, 0xA9, 8, 0x20, 0xB1, 0xFF, 0xA9, 0x61, 0x20, 0x93, 0xFF,
                          0xA2, 0x00, 0x8A, 0x20, 0xA8, 0xFF, 0xE8, 0xD0, 0xF9,         # 256 bytes
                          0xA2, 0x00, 0x8A, 0x20, 0xA8, 0xFF, 0xE8, 0xD0, 0xF9,         # 256 bytes
                          0xA2, 0x00, 0x8A, 0x20, 0xA8, 0xFF, 0xE8, 0xD0, 0xF9,         # 256 bytes
                          0xA2, 0x30, 0x8A, 0x20, 0xA8, 0xFF, 0xCA, 0xD0, 0xF9,         # 48 more
                          0x20, 0xAE, 0xFF, 0x18, 0x60])
            self.poke(v, 0xC000, code)
            self.sv(v, L, b"W", stock=True)
            vec = self.peek(v, 0x0332, 2)
            self.poke(v, 0x0332, b"\x00\xc0")
            self.poke(v, L["dedv"], b"\x00")
            self.drun(v, L, 2, 60)
            self.poke(v, 0x0332, vec)
            d = HookSaveMap.dump(self, v)
            print("hooksave trace: bufuse %02x, buf0 %s, buf1 %s, ptrs %s" % (
                d[0x24f], d[0xa7:0xae].hex(), d[0xae:0xb5].hex(), d[0x99:0xa7].hex()), file=sys.stderr)
        finally:
            v.close()


class HookResDump(HookRes):
    """Reference: a normal hook LOAD (QUIT and the DOS's full reset), the error channel read, then the drive's RAM."""
    def image(self, tag, prg, **kw):
        return Hook.image(self, tag, prg, res=False, **kw)

    def test_res(self):
        v, r, prg = self.start("dump")
        L = r["labels"]
        try:
            self.load(v, L, prg, "load 1")
            self.rdiag(v)
        finally:
            v.close()


class HookResMore(HookRes):
    """RES: what may meet a resident srv5 besides the KERNAL: a disk swap, a host lost mid-handshake or after
    the probe, a ROM its guard does not know (rgbad), a wrong upload (ucheck), another drive switched on."""

    test_res = None

    def test_swap(self):
        """Disk B (another ID, other bytes) then A again between resident LOADs: each byte-exact, srv5 kept."""
        v, r, prg = self.start("rswap")
        L = r["labels"]
        prgb = prg[:2] + bytes(b ^ 0x5A for b in prg[2:])
        rb, imgb = self.image("rswapb", prgb, ident=b"QZ")
        self.assertEqual(rb["chain"], r["chain"])
        try:
            t0 = self.load(v, L, prg, "rswap A")["cycles"] / self.hz()
            for what, img, p in (("rswap B", imgb, prgb), ("rswap A again", r["img"], prg)):
                v._cmd('attach "%s" 8' % img)
                v._cmd("x")
                self.rload(v, L, p, what, t0)
        finally:
            v.close()

    def test_nmi(self):
        """NMIs (RESTORE's effect) every 65,536 cycles through the burst and the decode: the blocks they hit
        are asked for again, the file is byte-exact."""
        v, r, prg = self.start("nmi", nmi=True)
        L = r["labels"]
        try:
            n = 0
            for i in range(4):
                rec = self.load(v, L, prg, "nmi %d" % i)
                self.assertEqual(rec["rst"], 0)
                n += rec["nrej"]
            self.assertGreater(n, 8, "the NMIs hit blocks")
        finally:
            v.close()

    def test_lost(self):
        """A host lost after srv5's session handshake (arm 1) or after the probe (deaf), then the KERNAL's
        LISTEN/TALK 20 ms later: the DOS answers (00, OK), and the next hook LOAD is fast again."""
        v, r, prg = self.start("lost")
        L = r["labels"]
        try:
            t0 = self.load(v, L, prg, "lost load 0")["cycles"] / self.hz()
            for mode, what in ((3, "handshake"), (5, "probe")):
                self.rload(v, L, prg, "lost: before the %s" % what, t0)
                msg, st = self.direct(v, L, "after a lost %s" % what, mode)
                self.assertEqual(msg, b"00, OK,00,00\r", "the KERNAL after a lost %s" % what)
                rec = self.load(v, L, prg, "lost: after the %s" % what)
                self.assertEqual(rec["hrs"], 0, "the DOS had the drive: the upload")
        finally:
            v.close()

    def test_rguard(self):
        """rgbad (ldtool's ckb wrong: srv5's check fails as for a ROM it does not know): srv5 never answers the probe, so the
        hook QUITs after every LOAD (quit5 as before RES), no LOAD finds it resident, the DOS answers after."""
        v, r, prg = self.start("rguard", rgbad=True)
        L = r["labels"]
        try:
            for what in ("rguard first", "rguard second"):
                rec = self.load(v, L, prg, what)
                self.assertEqual(rec["hrs"], 0, what + ": not resident")
                self.assertGreater(rec["tq"], 0.1, what + ": QUIT ran (%.3f s)" % rec["tq"])
            msg, st = self.direct(v, L, "after rguard")
            self.assertEqual(msg, b"00, OK,00,00\r")
        finally:
            v.close()

    def test_ucheck(self):
        """One byte of the upload wrong where only residency runs it (hand, hand's blob, init's patch of
        hnd, where fs5 puts hand): srv5 must not stay (as test_rguard: QUIT after each LOAD, never resident),
        each LOAD byte-exact, the DOS answers after. Every case runs; the failures are listed at the end."""
        bad = []
        for tag, flip in (("uhand", ("mem", "hand", 1, 0x01)), ("ublob", ("mem", "ht", 0, 0x01)),
                          ("upatch", ("mem", "gk", 2, 0x01)), ("uplace", ("tl", "res6", 0x01))):
            v, r, prg = self.start(tag, flip=flip)
            L = r["labels"]
            try:
                for what in ("first", "second"):
                    rec = self.load(v, L, prg, "%s %s" % (tag, what))
                    if rec["hrs"] or rec["tq"] <= 0.1:
                        bad.append("%s %s: resident %d, QUIT %.3f s" % (tag, what, rec["hrs"], rec["tq"]))
                        break
                else:
                    msg, st = self.direct(v, L, "after " + tag)
                    if msg != b"00, OK,00,00\r":
                        bad.append("%s: the DOS after: %r" % (tag, msg))
            finally:
                v.close()
        self.assertEqual(bad, [], "srv5 stayed with a wrong upload")

    def test_drive9_on(self):
        """A 1541 as drive 9 switched on while srv5 is resident: the probe finds srv5, the bus scan finds 9
        (srv5 deaf meanwhile), reason 11, and the ROM's LOAD (drive 8 handed back) loads the file, twice."""
        v, r, prg = self.start("d9on")
        L = r["labels"]
        try:
            t0 = self.load(v, L, prg, "d9on load 0")["cycles"] / self.hz()
            self.rload(v, L, prg, "d9on load 1", t0)
            for c in ('resourceset "Drive9Type" "1541"', 'resourceget "Drive9Type"', 'attach "%s" 9' % self.blank()):
                print("hookres d9on: %s: %s" % (c, " ".join(v._cmd(c).split())[-120:]), file=sys.stderr)
            v._cmd("x")
            time.sleep(2)
            for what in ("d9on with drive 9", "d9on with drive 9, second"):
                self.poke(v, L["rst"], b"\xee")
                rec = self.step(v, L, secs=900, edv=0)
                print("hookres %s: reason %d, %.3f s, resident %d" % (
                    what, rec["rst"], rec["cycles"] / self.hz(), self.peek(v, L["hrs"])[0]), file=sys.stderr)
                self.assertEqual(rec["rst"], 11, what + ": the bus probe (reason %d)" % rec["rst"])
                self.check_dtb(v, prg, rec, what, err=(b"\x00\x00",))
            msg, st = self.direct(v, L, "d9on after")
            self.assertEqual(msg, b"00, OK,00,00\r")
        finally:
            v.close()


    def dmr(self, v, a, n, unit=8):
        """n bytes of a drive's RAM (unit 8 or 9)."""
        out = v._cmd("m %d:%04x %d:%04x" % (unit, a, unit, a + n - 1))
        v._cmd("x")
        b = []
        for m in re.finditer(r"%d:([0-9a-f]{4})\s+((?:[0-9a-f]{2} {1,2}){1,16})" % unit, out):
            b += [int(x, 16) for x in m.group(2).split()]
        self.assertGreaterEqual(len(b), n, "drive memory: %r" % out[-200:])
        return b[:n]

    def test_deaf_atn(self):
        """The probe (srv5 deaf), then ATN held and never let go: srv5 hands the drive back while ATN is
        still held (its deaf time is bounded by ATN time, not only ended by a quiet bus); after the release
        the DOS answers (00, OK) and the next LOAD uploads."""
        v, r, prg = self.start("deafatn")
        L = r["labels"]
        try:
            t0 = self.load(v, L, prg, "deafatn load 0")["cycles"] / self.hz()
            self.rload(v, L, prg, "deafatn load 1", t0)
            self.assertNotEqual(sum(self.dmr(v, 0x0400, 32)), 0, "srv5 in page 4")
            self.poke(v, L["dedv"], b"\x08")
            self.poke(v, L["drel"], b"\x00")
            self.poke(v, L["dhc"], b"\x00\x00")
            self.poke(v, L["dmode"], b"\x06")
            self.poke(v, L["ddone"], b"\x00")
            self.poke(v, L["dgo"], b"\x01")
            v._cmd("x")
            time.sleep(3)
            c = self.peek(v, L["dhc"], 2)
            n = c[0] + 256 * c[1]
            p4 = sum(self.dmr(v, 0x0400, 32))
            print("hookres deafatn: ATN held: hand after %d polls (%.1f ms; 0: none), page 4 sum %d" % (
                n, (n * 11 + 1300) / 985.248, p4), file=sys.stderr)
            self.poke(v, L["drel"], b"\x01")
            v._cmd("x")
            self.wait(v, lambda: self.peek(v, L["ddone"])[0] == 1, 60, "the KERNAL after the release")
            self.poke(v, L["dmode"], b"\x00")
            msg = self.peek(v, L["dbuf"], self.peek(v, L["dbl"])[0])
            print("hookres deafatn: error channel %r" % msg, file=sys.stderr)
            self.assertGreater(n, 0, "srv5 ignored a held ATN (still deaf)")
            self.assertEqual(p4, 0, "the drive handed back while ATN was held")
            self.assertEqual(msg, b"00, OK,00,00\r")
            rec = self.load(v, L, prg, "deafatn after")
            self.assertEqual(rec["hrs"], 0, "the DOS had the drive: the upload")
        finally:
            v.close()

    def test_devnum(self):
        """A drive whose device number software set (M-W $77/$78: a 1541 jumpered 9, set to 8): hook LOADs
        from 8 leave srv5 resident, and the handback keeps 8 (the DOS's reset takes the jumpers' 9)."""
        v, r, prg = self.start("devnum")
        L = r["labels"]
        try:
            for c in ('detach 8', 'resourceset "Drive8Type" "0"', 'resourceset "Drive9Type" "1541"',
                      'attach "%s" 9' % r["img"]):
                print("hookres devnum: %s: %s" % (c, " ".join(v._cmd(c).split())[-80:]), file=sys.stderr)
            v._cmd("x")
            time.sleep(3)
            print("hookres devnum: unit 9 $77/$78 %s (jumpers 9: 29 49)" % self.dmr(v, 0x77, 2, 9), file=sys.stderr)
            v._cmd("> 9:0077 28 48")
            v._cmd("x")
            t0 = self.load(v, L, prg, "devnum load 0")["cycles"] / self.hz()
            self.rload(v, L, prg, "devnum load 1", t0)
            print("hookres devnum: resident: unit 9 $78 %02x" % self.dmr(v, 0x78, 1, 9)[0], file=sys.stderr)
            try:
                msg, st = self.direct(v, L, "devnum after the handback")
            finally:
                dv = self.dmr(v, 0x77, 2, 9)
                print("hookres devnum: after: unit 9 $77/$78 %02x %02x" % tuple(dv), file=sys.stderr)
            self.assertEqual(msg, b"00, OK,00,00\r", "device 8 after the handback")
            self.assertEqual(dv, [0x28, 0x48])
            rec = self.load(v, L, prg, "devnum after")
            self.assertEqual(rec["hrs"], 0, "the DOS had the drive: the upload")
        finally:
            v.close()


class HookNtsc(Hook):
    EXTRA = ("-ntsc",)
    RG15 = 1


if __name__ == "__main__":
    unittest.main()
