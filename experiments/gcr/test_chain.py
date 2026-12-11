"""Chain read, loader lane A (fast2.md, "Chain read (loader lane A, 2026-12-06)"): a whole file, a T/S
chain, loaded through srv5's set read by the host's prediction (chainload.py) on disks laid out by the
DOS's rule at interleave K (d64lay.py).

Host only (no emulator): D64LayC1541 (the layout against VICE's c1541, skipped without it), ChainUnit
(the algorithm against chainload.FakeDrive). Under VICE, one class an interleave (ChainK3, ChainK4,
ChainK5, ChainK10): run with tools/ci/run.sh test-only T="experiments.gcr.test_chain.ChainK4"."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

LAB = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(LAB))
sys.path.insert(0, LAB)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import gcr  # noqa: E402
import d64lay  # noqa: E402
import chainload as cl  # noqa: E402

FILES = (("BIG", 177, 1), ("SMALL", 40, 2), ("MIX", 60, 3))    # MIX lands on SMALL's last track: shared


def lab_disk(k):
    """The lab's disk at interleave k: a one-block BASIC stub first in the directory (VICE autostarts
    it; it sits at 35/16, out of the way), then FILES as the DOS lays them out. MIX's last block is
    short (100 bytes less)."""
    d = d64lay.Disk()
    d.add(b"STUB", bytes([0x01, 0x08, 0, 0]), k, at=(35, 16))
    data = {}
    for nm, b, seed in FILES:
        data[nm] = d64lay.rand_prg(b, seed)
        if nm == "MIX":
            data[nm] = data[nm][:-100]
        d.add(nm.encode(), data[nm], k)
    return d, data


def dir_entry(blk, name):
    """(t, s, blocks) of name in one directory block."""
    for e in range(8):
        ent = blk[32 * e:32 * e + 32]
        if ent[2] & 0x80 and ent[5:21].rstrip(b"\xa0") == name:
            return ent[3], ent[4], ent[30] | ent[31] << 8
    return None


@unittest.skipUnless(shutil.which("c1541"), "VICE's c1541 is not installed")
class D64LayC1541(unittest.TestCase):
    """d64lay's allocation (interleave 10) is c1541's, chain for chain, across track and side changes,
    shared tracks and a full disk."""
    CASES = ([177, 40], [40, 394], [300, 300], [5, 3, 177, 1, 250], [664], [400, 264], [100, 500],
             [30] * 7 + [400], [3, 2, 1, 600, 20])

    def test_same_as_c1541(self):
        with tempfile.TemporaryDirectory() as tmp:
            for case in self.CASES:
                img = os.path.join(tmp, "c.d64")
                cmd = ["c1541", "-format", "lab,l9", "d64", img]
                files = []
                for i, b in enumerate(case):
                    p = os.path.join(tmp, "f%d" % i)
                    with open(p, "wb") as f:
                        f.write(d64lay.rand_prg(b, i))
                    files.append(p)
                    cmd += ["-write", p, "f%d" % i]
                if os.path.exists(img):
                    os.remove(img)
                subprocess.run(cmd, capture_output=True, check=True)
                with open(img, "rb") as f:
                    ref = f.read()
                d = d64lay.Disk()
                for i, p in enumerate(files):
                    with open(p, "rb") as f:
                        mine = d.add(b"F%d" % i, f.read(), 10)
                    theirs, _ = d64lay.chain_of(ref, b"F%d" % i)
                    self.assertEqual(mine, theirs, "case %s, file %d" % (case, i))


class ChainUnit(unittest.TestCase):
    """chainload against FakeDrive: byte-exact at every interleave, the guards."""

    def load(self, img, name, mem=None, fd=None, n=None):
        ch, data = d64lay.chain_of(img, name)
        fd = fd or cl.FakeDrive(img)
        mem = mem if mem is not None else bytearray(65536)
        L = cl.ChainLoad(ch[0][0], ch[0][1], n or len(ch), mem=mem)
        a, e = L.load(fd.get)
        return L, fd, a, e, data, ch

    def test_every_interleave(self):
        for k in range(1, 12):
            d, data = lab_disk(k)
            for nm, _, _ in FILES:
                L, fd, a, e, _, ch = self.load(d.img, nm.encode())
                self.assertEqual(bytes(L.mem[a:e]), data[nm][2:], "k %d %s" % (k, nm))
                self.assertEqual(L.K, k if k < gcr.sectors(ch[0][0]) else L.K)
                tracks = len({t for t, _ in ch})
                if nm != "MIX":     # alone on its tracks: one command a track and the learning one
                    # (block 0). k 6 under the stock DOS costs one more: 6 is taken for JiffyDOS's
                    self.assertEqual(L.cmds, tracks + 1 + (k == 6), "k %d %s: %s" % (k, nm, L.log))

    def test_shared_track_learns_the_other_file(self):
        """MIX on SMALL's last track at k 10: the DOS skipped SMALL's sectors; the walk marks them (FOR)
        and the re-plan asks only for what is missing."""
        d, data = lab_disk(10)
        L, fd, a, e, _, ch = self.load(d.img, b"MIX")
        self.assertEqual(bytes(L.mem[a:e]), data["MIX"][2:])
        self.assertLessEqual(L.cmds, len({t for t, _ in ch}) + 3, L.log)

    def test_full_first_track_hides_the_interleave(self):
        """Nine 2-block files at k 4 fill track 17 but 17-19: the file's first pair (17 -> 18) fits K 1.
        Learnt again on the next track, the file costs one command a track, the learning ones and the
        last block's."""
        d = d64lay.Disk()
        for i in range(9):
            d.add(b"F%d" % i, d64lay.rand_prg(2, 7 + i), 4)
        data = d64lay.rand_prg(120, 1)
        d.add(b"X", data, 4)
        L, fd, a, e, _, ch = self.load(d.img, b"X")
        self.assertEqual([s for t, s in ch if t == 17], [17, 18, 19])
        self.assertEqual(bytes(L.mem[a:e]), data[2:])
        self.assertEqual(L.K, 4)
        self.assertLessEqual(L.cmds, len({t for t, _ in ch}) + 3, L.log)

    def test_jiffydos_layout(self):
        """JiffyDOS's 1541 writes at interleave 6 and takes nothing off on a wrap: one command a track
        and the interleave tells the rule before the first wrap does."""
        d = d64lay.Disk()
        data = d64lay.rand_prg(177, 1)
        d.add(b"X", data, 6, dec=0)
        L, fd, a, e, _, ch = self.load(d.img, b"X")
        self.assertEqual(bytes(L.mem[a:e]), data[2:])
        self.assertLessEqual(L.cmds, len({t for t, _ in ch}) + 2, L.log)

    def test_rescued_mislabel_is_never_accepted(self):
        """A rescued block that is really another sector (the window off by one): dropped by its link,
        asked again, the file exact."""
        d, data = lab_disk(4)
        ch, _ = d64lay.chain_of(d.img, b"BIG")
        fd = cl.FakeDrive(d.img)
        for i in (5, 30, 31, 100, 176):     # (t, s) delivered with (t, s + 1)'s bytes, marked rescued
            t, s = ch[i]
            fd.mislabel[(t, s)] = (s + 1) % gcr.sectors(t)
        once = dict(fd.mislabel)
        get0 = fd.get

        def get(t, want):                   # mislabelled on the first read only
            ok, out = get0(t, want)
            for key in [k for k in fd.mislabel if k[0] == t]:
                del fd.mislabel[key]
            return ok, out
        L = cl.ChainLoad(ch[0][0], ch[0][1], len(ch))
        a, e = L.load(get)
        self.assertTrue(once)
        self.assertEqual(bytes(L.mem[a:e]), data["BIG"][2:])

    def test_rescued_good_block_is_placed(self):
        """Every block but the first rescued whenever the drive sends more than one (a rescue is a late
        send after another block's): rescued blocks inside a track are taken, a track's last and the
        file's last are asked again alone (header-proven)."""
        d, data = lab_disk(3)
        ch, _ = d64lay.chain_of(d.img, b"BIG")
        fd = cl.FakeDrive(d.img)
        got = []

        def get(t, want):
            fd.rescue = set(ch[1:]) if len(want) > 1 else set()
            ok, out = fd.get(t, want)
            got.extend(r for _, _, r in out)
            return ok, out
        L = cl.ChainLoad(ch[0][0], ch[0][1], len(ch))
        a, e = L.load(get)
        self.assertEqual(bytes(L.mem[a:e]), data["BIG"][2:])
        tracks = len({t for t, _ in ch})
        self.assertGreater(sum(got), 100)
        self.assertLessEqual(L.cmds, 2 * tracks + 2, L.log)

    def test_nothing_written_past_the_file(self):
        """The directory's count right: not a byte written outside the file, on a shared track too. Wrong
        either way: a failure (the DOS loads it); too short, nothing outside the file; too long (only a
        damaged directory), nothing past the extent the count claims but its last block's place."""
        for k in (3, 10):
            d, data = lab_disk(k)
            for nm, _, _ in FILES:
                ch, _ = d64lay.chain_of(d.img, nm.encode())
                a = data[nm][0] | data[nm][1] << 8
                e = a + len(data[nm]) - 2
                for n in (len(ch) - 30, len(ch) - 1, len(ch), len(ch) + 1, len(ch) + 40):
                    mem = bytearray(b"\xee" * 65536)
                    if n == len(ch):
                        self.assertEqual(self.load(d.img, nm.encode(), mem=mem, n=n)[2:4], (a, e))
                        self.assertEqual(bytes(mem[a:e]), data[nm][2:])
                    else:
                        with self.assertRaises(cl.Fail, msg="k %d %s n %d" % (k, nm, n)):
                            self.load(d.img, nm.encode(), mem=mem, n=n)
                    top = max(e, a - 2 + 254 * (n - 1))   # a count too long (a damaged directory): the
                    #                                       blocks predicted inside it, never its last
                    self.assertEqual(bytes(mem[top:]), b"\xee" * (65536 - top), "k %d %s n %d: past" % (k, nm, n))
                    self.assertEqual(bytes(mem[:a]), b"\xee" * a, "k %d %s n %d: before the start" % (k, nm, n))

    def test_stash_holds_anothers_last_block(self):
        """Block N - 1's predicted sector holds another file's last block, a full one (ours, shorter, was
        moved and N - 2 relinked): the load exact, not a byte past the file's end. The mutation (N - 1 to
        its place at once, no stash) does write past it."""
        class Direct(cl.ChainLoad):
            def take(self, s, d, rescued=False):
                r = super().take(s, d, rescued)
                if r == "placed" and self.stash:
                    _, at, body = self.stash
                    self.mem[at:at + len(body)] = body
                return r
        for blocks in (24, 30, 45):
            d = d64lay.Disk()
            data = d64lay.rand_prg(blocks, 1)[:-200]
            d.add(b"X", data, 10)
            ch, _ = d64lay.chain_of(d.img, b"X")
            (t, s), (pt, ps) = ch[-1], ch[-2]
            self.assertEqual(t, pt)
            to = next(x for x in range(gcr.sectors(t)) if (t, x) not in ch)
            img = bytearray(d.img)
            o, n = d64lay.offset(t, s), d64lay.offset(t, to)
            img[n:n + 256] = img[o:o + 256]
            img[o:o + 256] = bytes([0, 255]) + bytes([0x55]) * 254
            img[d64lay.offset(pt, ps) + 1] = to
            a = data[0] | data[1] << 8
            e = a + len(data) - 2
            for cls in (cl.ChainLoad, Direct):
                mem = bytearray(b"\xee" * 65536)
                L = cls(ch[0][0], ch[0][1], len(ch), mem=mem)
                self.assertEqual(L.load(cl.FakeDrive(img).get), (a, e))
                self.assertEqual(bytes(mem[a:e]), data[2:])
                self.assertEqual(any(x != 0xEE for x in mem[e:]), cls is Direct)

    def test_mislabel_never_loads_a_wrong_byte(self):
        """Every sector of each file's tracks delivered once, rescued, with a neighbour's bytes (the window off by one
        either way), at every interleave: the load is exact or fails (to the DOS); never a wrong program,
        and never a byte written outside the file."""
        bad, runs, fails = [], 0, 0
        for k in range(1, 12):
            d, data = lab_disk(k)
            for nm, _, _ in FILES:
                ch, _ = d64lay.chain_of(d.img, nm.encode())
                for t, s in sorted({(t, x) for t, _ in ch for x in range(gcr.sectors(t))}):
                    for dv in (1, -1):
                        fd = cl.FakeDrive(d.img)
                        fd.mislabel[(t, s)] = (s + dv) % gcr.sectors(t)
                        get0 = fd.get

                        def get(tt, want, fd=fd, get0=get0):
                            ok, out = get0(tt, want)
                            for key in [x for x in fd.mislabel if x[0] == tt]:
                                del fd.mislabel[key]
                            return ok, out
                        mem = bytearray(b"\xee" * 65536)
                        L = cl.ChainLoad(ch[0][0], ch[0][1], len(ch), mem=mem)
                        a = data[nm][0] | data[nm][1] << 8
                        e = a + len(data[nm]) - 2
                        runs += 1
                        try:
                            L.load(get)
                        except cl.Fail:
                            fails += 1
                        else:
                            if bytes(mem[a:e]) != data[nm][2:]:
                                bad.append((k, nm, t, s, dv, "wrong bytes"))
                        if mem[:a] != b"\xee" * a or mem[e:] != b"\xee" * (65536 - e):
                            bad.append((k, nm, t, s, dv, "outside"))
        self.assertEqual(bad, [])
        self.assertLess(fails, runs // 20, "the mislabel is re-asked, not a fallback, nearly always")

    def test_loop_fails(self):
        d, _ = lab_disk(10)
        ch, _ = d64lay.chain_of(d.img, b"SMALL")
        img = bytearray(d.img)
        t, s = ch[10]
        o = d64lay.offset(t, s)
        img[o:o + 2] = bytes(ch[3])         # block 10 links back to block 3
        for n in (len(ch), 5):              # the loop on one track, and in grow mode
            L = cl.ChainLoad(ch[0][0], ch[0][1], n)
            with self.assertRaises(cl.Fail):
                L.load(cl.FakeDrive(img).get)
        t2, s2 = ch[-1]                     # the last block links back to the first: across tracks
        img = bytearray(d.img)
        o = d64lay.offset(t2, s2)
        img[o:o + 2] = bytes(ch[0])
        for n in (len(ch), len(ch) + 1):
            L = cl.ChainLoad(ch[0][0], ch[0][1], n)
            with self.assertRaises(cl.Fail):
                L.load(cl.FakeDrive(img).get)


try:
    import test_gcr_write as tgw     # a module, not its classes: unittest would run Srv5's tests here
    from vicetest import Vice
except ImportError:         # the host tests above still run
    tgw = None


if tgw is not None:
    class LabDisk(tgw.Lab):
        """Lab on a disk of our own (no Breadbox boot): VICE autostarts the disk's first file (a BASIC
        stub that ends at READY.), then the monitor is switched to the drive."""
        def __init__(self, tag, img):
            self.img = os.path.join(ROOT, "build", "lab_%s.d64" % tag)
            with open(self.img, "wb") as f:
                f.write(img)
            self.v = Vice(self.img, warp=True)
            self.v.wait_for("ready.", timeout=120, after="run")
            self.v.type('load"$",8\n')          # the real drive reads the disk: the DOS knows its ID
            self.v.wait_for("ready.", timeout=120, after="loading")
            self.s = self.v.sock
            self.v._cmd("m 0 1")
            vs = self.mon('resourceget "MachineVideoStandard"')
            print("lab %s: %s" % (tag, " ".join(vs.split()[:1])), file=sys.stderr)
            self.mon("device 8:")

    class ChainVice(tgw.Srv5):
        """Each lab file loaded through srv5 by chainload, under VICE (PAL, stock ROMs, screen on), timed
        in emulated cycles by the monitor's stopwatch: from h4's prd entry (the session start, the
        command) to its end (dn, a breakpoint), for every command; the emulator stands still between
        commands, so the host's own work between them counts as nothing (the head keeps its phase).
        First the directory block (18/1) by one command, then the file. Every byte compared."""
        K = 10
        PAL = 985248.0
        test_boot_and_read = test_write = test_probe = test_up = None

        def h4(self, lab, c, entry, secs=30):
            if not getattr(self, "timed", False):
                return super().h4(lab, c, entry, secs)
            hl = c["hl"]
            lab.mon("device c:")
            lab.mon("r pc=%04x" % hl[entry])
            lab.mon("sw reset")
            lab.s.sendall(b"x\n")
            out = lab._read(timeout=max(secs, 60))
            sw = lab.mon("sw")
            m = re.search(r"(\d{3,})", sw.split("(C:")[0])
            if not getattr(self, "said", False):
                print("break: %r; sw: %r" % (out[-160:], sw[-160:]), file=sys.stderr)
                self.said = True
            self.assertTrue(m, "no stopwatch in %r" % sw)
            self.cyc += int(m.group(1))
            pc = re.search(r"\.;([0-9a-f]{4}) ", lab.mon("r"))
            self.assertTrue(pc and int(pc.group(1), 16) == hl["dn"], "h4 not stopped at dn: %r" % out[-200:])
            return True, lab.peek(hl["res"], hl["res"], "c")[0]

        def test_chain(self):
            d, data = lab_disk(self.K)
            c = self.build()
            g, hl = c["gen_tabs"], c["hl"]
            lab = LabDisk("chain%d" % self.K, bytes(d.img))
            rows = []
            try:
                self.boot(lab, c)
                lab.mon("device c:")
                print("break:", lab.mon("break %04x" % hl["dn"]).strip()[-80:], file=sys.stderr)
                self.timed = True
                sk = tgw.Seeker(g, lambda cm, n: self.read(lab, c, cm, n), d.ident)
                cmds = []

                def get(t, want):
                    c0 = self.cyc
                    ok, res, recs, n = sk.get(t, want)
                    cmds.append((t, len(want), len(recs), n, self.cyc - c0))
                    return ok and res == 0, [(r[0], r[2], r[3] is None) for r in recs]
                for nm, _, _ in FILES:
                    self.cyc, cmds[:] = 0, []
                    ok, blks = get(18, [1])
                    self.assertTrue(ok and len(blks) == 1, "the directory block")
                    t0, s0, n = dir_entry(blks[0][1], nm.encode())
                    dcyc = self.cyc
                    self.cyc, cmds[:] = 0, []
                    L = cl.ChainLoad(t0, s0, n)
                    a, e = L.load(get)
                    self.assertEqual(bytes(L.mem[a:e]), data[nm][2:], "%s: the file" % nm)
                    ms = self.cyc / self.PAL * 1000
                    rows.append((nm, n, len(data[nm]), L.cmds, sum(x[3] for x in cmds), ms, dcyc / self.PAL * 1000))
                    print("K %d %s: %d blocks, %d bytes, %d loader commands (%d srv5 commands), %.0f ms, "
                          "%.1f ms a block, %.0f bytes/s; directory block %.0f ms; per command (t, want, got, srv5 cmds, ms): %s"
                          % (self.K, nm, n, len(data[nm]), L.cmds, sum(x[3] for x in cmds), ms, ms / n,
                             len(data[nm]) / ms * 1000, dcyc / self.PAL * 1000,
                             [(x[0], x[1], x[2], x[3], round(x[4] / self.PAL * 1000, 1)) for x in cmds]),
                          file=sys.stderr)
            finally:
                lab.close()
            print("chain K %d: %s" % (self.K, rows), file=sys.stderr)

    class ChainK3(ChainVice):
        K = 3

    class ChainK4(ChainVice):
        K = 4

    class ChainK5(ChainVice):
        K = 5

    class ChainK10(ChainVice):
        K = 10

    del ChainVice           # a base, not a test of its own (ChainK10 is K 10)


if __name__ == "__main__":
    unittest.main()
