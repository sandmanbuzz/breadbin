"""The fast module (src/mod/fast.s): whole-block transfer with code uploaded to a stock 1541.

With a stock drive ROM the module must install its drive code (checked in the drive's RAM), carry
the blocks of a copy in both directions (the copies are compared byte for byte on the host) and
let go again on unload. With a JiffyDOS drive ROM it may refuse the drive; the copies must be
exact either way. BREADBIN_FAST_BENCH=1 runs at real speed and prints emulated times, with the
module and without.
"""
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from vicetest import Vice  # noqa: E402
import mkimage  # noqa: E402

IMAGE = os.path.join(ROOT, "build", "breadbin.d64")
MOD = os.path.join(ROOT, "build", "mod")
JIFFY_DRIVE = "JiffyDOS_1541" in os.environ.get("BREADBIN_VICE_ARGS", "")
BENCH = bool(os.environ.get("BREADBIN_FAST_BENCH"))
PAL_HZ = 985248
DRV = 0x0300


def blob():
    """The drive code as the module holds it (None when the module is not built)."""
    try:
        with open(os.path.join(MOD, "fast.lbl")) as f:
            lbl = {m.group(2): int(m.group(1), 16)
                   for m in (re.match(r"al ([0-9A-F]{6}) \.(\S+)", ln) for ln in f) if m}
        with open(os.path.join(MOD, "fast.0"), "rb") as f:
            img = f.read()
    except OSError:
        return None
    return img[lbl["blob"]:lbl["blob"] + lbl["d_end"] - DRV]


def labels():
    with open(os.path.join(MOD, "fast.lbl")) as f:
        return {m.group(2): int(m.group(1), 16)
                for m in (re.match(r"al ([0-9A-F]{6}) \.(\S+)", ln) for ln in f) if m}


def cycles(v):
    out = v._cmd("sw")
    v._cmd("x")
    return int(re.search(r"Stopwatch:\s*(\d+)", out).group(1))


def drive_mem(v, start, end, dev=8):
    out = v._cmd("m %d:%04x %d:%04x" % (dev, start, dev, end), wait=0.3)
    v._cmd("x")
    mem = {}
    for m in re.finditer(r">%d:([0-9a-f]{4})\s+((?:[0-9a-f]{2} +){1,16})" % dev, out):
        for i, h in enumerate(m.group(2).split()):
            mem[int(m.group(1), 16) + i] = int(h, 16)
    if len(mem) <= end - start:
        print("drive_mem: no parse of", repr(out[:400]), file=sys.stderr)
    return bytes(mem.get(a, 0x100) & 0xff for a in range(start, end + 1)) if len(mem) > end - start else None


@unittest.skipIf(blob() is None, "the fast module is not built (JIFFY=0)")
class Fast(unittest.TestCase):
    EXTRA = ()          # emulator options, e.g. the drive type
    PRE = None          # a DOS command BASIC sends drive 8 before the system boots
    INSTALL = True      # with a stock drive ROM, the module must take the drive
    @classmethod
    def setUpClass(cls):
        cls.img = os.path.join(ROOT, "build", "test_fast.d64")
        with open(IMAGE, "rb") as f, open(cls.img, "wb") as g:
            g.write(f.read())
        if cls.PRE:     # boot by hand: the drive gets a DOS command from BASIC first
            cls.v = Vice(cls.img, warp=not BENCH, extra=cls.EXTRA, boot_device=None)
            cls.v.wait_for("ready.", timeout=30)
            cls.v.type('open1,8,15,"%s":close1\n' % cls.PRE)
            cls.v.wait_for("ready.", timeout=30, after="close1")
            cls.v.type('load"*",8,1\n')
            cls.v.wait_for("ready.", timeout=120, after="load")
            cls.v.type("run\n")
        else:
            cls.v = Vice(cls.img, warp=not BENCH, extra=cls.EXTRA)
        cls.v.wait_shell()

    @classmethod
    def tearDownClass(cls):
        cls.v.close()

    def timed(self, what, cmd):
        t0 = cycles(self.v)
        out = self.v.run(cmd, timeout=900)
        if BENCH:
            print(f"\n{what}: {cmd}: {(cycles(self.v) - t0) / PAL_HZ:.1f} emulated s", file=sys.stderr)
        return out

    def test_1_copies_are_exact_and_the_drive_code_is_used(self):
        v = self.v
        if self.PRE:    # VIA1 port A bit 5: the 1571's 2 MHz
            print(f"\nfast: drive VIA1 port A before ${drive_mem(v, 0x180f, 0x180f)[0]:02x}", file=sys.stderr)
        if BENCH:
            self.timed("standard", "wc /bin/as")
            self.timed("standard", "cp /bin/basic /home/f0")
        self.assertEqual(v.run("mod load /lib/km/fast"), "")
        self.assertEqual(self.timed("fast", "wc /bin/as").split()[:1], v.run("wc /bin/as").split()[:1])
        code = blob()
        got = drive_mem(v, DRV, DRV + len(code) - 1)
        self.assertIsNotNone(got, "drive memory dump")
        # the self-modified operands and the variables differ; the first 32 bytes hold neither
        installed = got[:6] == code[:6]
        if not JIFFY_DRIVE:
            self.assertEqual(installed, self.INSTALL, "the drive code in the stock drive's RAM")
        if self.PRE:
            print(f"\nfast: drive VIA1 port A ${drive_mem(v, 0x180f, 0x180f)[0]:02x}", file=sys.stderr)
        print(f"\nfast: drive code installed: {installed} (JiffyDOS drive ROM: {JIFFY_DRIVE})", file=sys.stderr)
        self.assertEqual(self.timed("fast", "cp /bin/basic /home/f1"), "")
        self.assertEqual(v.run("cp /home/f1 /home/f2", timeout=900), "")
        self.assertEqual(v.run("rm /home/f1"), "")              # frees and rewrites metadata
        self.assertEqual(v.run("cp /home/f2 /home/f3", timeout=900), "")
        ls = v.run("mod ls")
        self.assertIn("fast", ls)
        # the module's counters: every block went the fast way, none fell back
        lbl, base = labels(), int(re.search(r"page (\d+)", ls).group(1)) << 8
        nf = v.mem(base + lbl["ft_nf"], base + lbl["ft_nf"])[0]
        ng = v.mem(base + lbl["ft_ng"], base + lbl["ft_ng"] + 1)
        ng = ng[0] | ng[1] << 8
        state = v.mem(base + lbl["state"], base + lbl["state"])[0]
        print(f"fast: state {state:#x}, blocks carried {ng}, fallen back {nf}", file=sys.stderr)
        if installed:
            self.assertEqual((state, nf), (1, 0))
            self.assertGreater(ng, 300)
        else:
            self.assertEqual((state, ng), (0x80, 0))
        slot = re.search(r"slot (\d+) \(fast\)", ls).group(1)
        self.assertEqual(v.run("mod unload " + slot), "")
        self.assertNotIn("fast", v.run("mod ls"))
        self.assertEqual(v.run("cp /home/f3 /home/f4", timeout=900), "")     # the standard path again
        v.close()
        fs = mkimage.FS(mkimage.load(self.img))
        want = fs.read_file(fs.lookup("/bin/basic"))
        for name in ("f2", "f3", "f4"):
            self.assertEqual(fs.read_file(fs.lookup("/home/" + name)), want, name)
        with self.assertRaises(FileNotFoundError):
            fs.lookup("/home/f1")


class Fast71(Fast):
    """Fast with a 1571 as drive 8, in the 1541 mode it powers up in (1 MHz): the module takes it."""
    EXTRA = ("-drive8type", "1571")


class Fast71Native(Fast71):
    """Fast71 with the drive put in 1571 mode first (U0>M1: 2 MHz, as a 128 user or a program may have
    left it). The drive code's timing assumes 1 MHz: before the probe looked at the clock, the module
    took the drive and every block fell back (state $80 after 3, the copies exact by the standard path).
    The probe now stays out of a 157x at 2 MHz."""
    PRE = "u0>m1"
    INSTALL = False


class Fast9(unittest.TestCase):
    """A second 1541 (drive 9, mounted at /mnt): the kernel's "#" channel there holds drive buffer 3, not 2
    (the boot drive's LOAD leaves buffer 3 taken). The module reserves buffer 2 itself, takes the drive, and
    the drive's DOS is whole afterwards: writes read back, a remount works, the standard path still works."""
    @unittest.skipIf(blob() is None, "the fast module is not built (JIFFY=0)")
    def test_second_1541(self):
        import shutil
        import tempfile
        work = tempfile.mkdtemp()
        root = os.path.join(work, "root")
        os.makedirs(root)
        want = bytes((i * 7 + (i >> 8)) & 0xff for i in range(6000))
        with open(os.path.join(root, "x"), "wb") as f:
            f.write(want)
        vol = os.path.join(work, "vol.d64")
        boot = os.path.join(work, "boot.prg")
        with open(boot, "wb") as f:
            f.write(b"\x01\x08\x00\x00")
        mkimage.build(vol, boot, root, [])
        img = os.path.join(work, "boot.d64")
        shutil.copy(IMAGE, img)
        with Vice(img, warp=not BENCH, extra=["-drive9type", "1541", "-9", vol]) as v:
            v.wait_shell()
            self.assertEqual(v.run("mod load /lib/km/fast"), "")
            self.assertEqual(v.run("mount 9 /mnt"), "")
            ls = v.run("mod ls")
            lbl, base = labels(), int(re.search(r"page (\d+)", ls).group(1)) << 8
            nf0 = v.mem(base + lbl["ft_nf"], base + lbl["ft_nf"])[0]              # the boot drive's own, so far
            nfm = lambda: v.mem(base + lbl["ft_nf"], base + lbl["ft_nf"])[0]      # noqa: E731
            self.assertEqual(v.run("cat /mnt/x > /dev/null", timeout=900), "")    # read, fast
            print(f"fast9: nf after cat {nfm()}", file=sys.stderr)
            self.assertEqual(v.run("cp /mnt/x /mnt/y", timeout=900), "")          # read and write, fast
            print(f"fast9: nf after cp {nfm()}", file=sys.stderr)
            self.assertEqual(v.run("sync"), "")
            print(f"fast9: nf after sync {nfm()}", file=sys.stderr)
            st = v.mem(base + lbl["state"], base + lbl["state"] + 1)
            nf = v.mem(base + lbl["ft_nf"], base + lbl["ft_nf"])[0]
            ng = v.mem(base + lbl["ft_ng"], base + lbl["ft_ng"] + 1)
            ng = ng[0] | ng[1] << 8
            print(f"fast9: state {st}, blocks carried {ng}, fallen back {nf}", file=sys.stderr)
            self.assertEqual(st[1], 1, "drive 9 taken by the module")
            print(f"fast9: fallen back before the copy {nf0}", file=sys.stderr)
            self.assertEqual(nf, nf0, "no block of drive 9 fell back")
            self.assertGreater(ng, 2 * 24)                  # 6000 bytes: 24 blocks read, 24 written, plus metadata
            # the drive's channels: the kernel's "#" (slot 0) on buffer 3, ours (secondaries 4, 5, 6) on 0, 1, 2
            bufs = drive_mem(v, 0xa7, 0xab, dev=9)
            self.assertIsNotNone(bufs)
            print(f"fast9: drive 9 channel buffers {bufs.hex()}", file=sys.stderr)
            self.assertEqual({b for b in bufs[:5] if b < 5}, {0, 1, 2, 3})       # the kernel's on 3, ours on 0-2
            # the drive's own DOS: remount (command channel closed and opened again), read the copy, the standard path
            self.assertEqual(v.run("umount /mnt"), "")
            self.assertEqual(v.run("mount 9 /mnt"), "")
            self.assertEqual(v.run("cp /mnt/y /mnt/z", timeout=900), "")
            slot = re.search(r"slot (\d+) \(fast\)", v.run("mod ls")).group(1)
            self.assertEqual(v.run("mod unload " + slot), "")
            self.assertEqual(v.run("cp /mnt/z /mnt/w", timeout=900), "")          # the DOS's own channel, no module
            self.assertEqual(v.run("umount /mnt"), "")
        fs = mkimage.FS(mkimage.load(vol))
        for name in ("x", "y", "z", "w"):
            self.assertEqual(fs.read_file(fs.lookup("/" + name)), want, name)
        shutil.rmtree(work, ignore_errors=True)

    @unittest.skipIf(blob() is None, "the fast module is not built (JIFFY=0)")
    def test_read_fallback(self):
        """Read blocks that fall back on drive 9 (the single-block answer is patched to count as wrong, the
        give-up threshold is left alone): the standard block overwrites the held second sector, so the module
        must not serve it afterwards. Fallbacks may come in twos; they must not give the drive up, and every
        byte must still be right."""
        import shutil
        import tempfile
        work = tempfile.mkdtemp()
        root = os.path.join(work, "root")
        os.makedirs(root)
        want = bytes((i * 13 + (i >> 8)) & 0xff for i in range(5000))
        with open(os.path.join(root, "x"), "wb") as f:
            f.write(want)
        vol = os.path.join(work, "vol.d64")
        boot = os.path.join(work, "boot.prg")
        with open(boot, "wb") as f:
            f.write(b"\x01\x08\x00\x00")
        mkimage.build(vol, boot, root, [])
        img = os.path.join(work, "boot.d64")
        shutil.copy(IMAGE, img)
        lbl = labels()
        with open(os.path.join(MOD, "fast.0"), "rb") as f:
            image = f.read()
        at = image.index(b"\xc9\x02\xf0", lbl["ft_read"])
        at = image.index(b"\xc9\x01\xd0", at)                 # ft_read's "cmp #1": the answer "one plain block"
        self.assertLess(at - lbl["ft_read"], 0x30)
        with Vice(img, warp=not BENCH, extra=["-drive9type", "1541", "-9", vol]) as v:
            v.wait_shell()
            self.assertEqual(v.run("mod load /lib/km/fast"), "")
            self.assertEqual(v.run("mount 9 /mnt"), "")
            base = int(re.search(r"page (\d+)", v.run("mod ls")).group(1)) << 8
            nf = lambda: v.mem(base + lbl["ft_nf"], base + lbl["ft_nf"])[0]       # noqa: E731
            state = lambda: v.mem(base + lbl["state"] + 1, base + lbl["state"] + 1)[0]   # noqa: E731
            self.assertEqual(v.run("cat /mnt/x > /dev/null", timeout=900), "")    # drive 9 taken, the programs loaded
            n0 = nf()
            s0 = v.mem(base + lbl["state"], base + lbl["state"])[0]
            v._cmd(">%04x 80" % (base + lbl["state"]))                            # the boot drive is left alone (its own
            v._cmd(">%04x 00" % (base + at + 1))                                  # reads would fail too, three in a row)
            self.assertEqual(v.run("ls /mnt", timeout=900).split()[:1], ["x"])    # two reads of drive 9 fall back
            v._cmd(">%04x 01" % (base + at + 1))
            v._cmd(">%04x %02x" % (base + lbl["state"], s0))
            n1 = nf()
            print(f"fast9: read fallbacks {n1 - n0}, state {state()}", file=sys.stderr)
            self.assertEqual(n1 - n0, 2, "two reads fell back")
            self.assertEqual(state(), 3, "drive 9 not given up (two failures)")
            self.assertEqual(v.run("cp /mnt/x /mnt/a", timeout=900), "")
            self.assertEqual(v.run("sync"), "")
            n1 = nf()
            self.assertEqual(v.run("cp /mnt/a /mnt/b", timeout=900), "")          # fast again
            self.assertEqual(v.run("sync"), "")
            self.assertEqual(state(), 1)
            self.assertEqual(nf(), n1, "no fallback once the patch is out")
            self.assertEqual(v.run("umount /mnt"), "")
        fs = mkimage.FS(mkimage.load(vol))
        for name in ("x", "a", "b"):
            self.assertEqual(fs.read_file(fs.lookup("/" + name)), want, name)
        shutil.rmtree(work, ignore_errors=True)

    @unittest.skipIf(blob() is None, "the fast module is not built (JIFFY=0)")
    def test_fallback_then_write(self):
        """On drive 9 the kernel's "#" holds buffer 3 ($0600-$06FF): a block that goes the standard way
        overwrites the write overlay and the held second sector there. One write is made to fail (the module's
        result check is patched for it), the standard path takes it, and the next fast writes and reads must
        still be whole; the fallback counter must have seen it."""
        import shutil
        import tempfile
        work = tempfile.mkdtemp()
        root = os.path.join(work, "root")
        os.makedirs(root)
        want = bytes((i * 11 + (i >> 8)) & 0xff for i in range(5000))
        with open(os.path.join(root, "x"), "wb") as f:
            f.write(want)
        vol = os.path.join(work, "vol.d64")
        boot = os.path.join(work, "boot.prg")
        with open(boot, "wb") as f:
            f.write(b"\x01\x08\x00\x00")
        mkimage.build(vol, boot, root, [])
        img = os.path.join(work, "boot.d64")
        shutil.copy(IMAGE, img)
        lbl = labels()
        with open(os.path.join(MOD, "fast.0"), "rb") as f:
            image = f.read()
        at = image.index(b"\xc9\x01\xd0", lbl["ft_write"])         # ft_write's "cmp #1" on the drive's result
        self.assertLess(at - lbl["ft_write"], 0x80)
        at4 = image.index(b"\xc9\x04\x90", lbl["ft_fail"])        # ft_fail's "cmp #4" (three in a row and the drive is left alone)
        self.assertLess(at4 - lbl["ft_fail"], 0x20)
        with Vice(img, warp=not BENCH, extra=["-drive9type", "1541", "-9", vol]) as v:
            v.wait_shell()
            self.assertEqual(v.run("mod load /lib/km/fast"), "")
            self.assertEqual(v.run("mount 9 /mnt"), "")
            base = int(re.search(r"page (\d+)", v.run("mod ls")).group(1)) << 8
            nf = lambda: v.mem(base + lbl["ft_nf"], base + lbl["ft_nf"])[0]       # noqa: E731
            self.assertEqual(v.run("cp /mnt/x /mnt/a", timeout=900), "")          # fast, the overlay is up
            # (the first run of a program on the boot drive can fall back once there: block 319 of the boot image
            # under VICE, a fast block on drive 8, not drive 9; n0 is taken after it)
            n0 = nf()
            v._cmd(">%04x 7f" % (base + at4 + 1))                                 # (and the drive is never given up)
            v._cmd(">%04x 00" % (base + at + 1))                                  # every write result is "wrong"
            self.assertEqual(v.run("cp /mnt/a /mnt/b", timeout=900), "")          # reads fast, writes fall back
            self.assertEqual(v.run("sync"), "")
            v._cmd(">%04x 01" % (base + at + 1))
            v._cmd(">%04x 04" % (base + at4 + 1))
            n1 = nf()
            print(f"fast9: fallen back {n0} -> {n1}", file=sys.stderr)
            self.assertGreater(n1, n0, "the patched writes fell back")
            self.assertEqual(v.run("cp /mnt/x /mnt/c", timeout=900), "")          # fast writes again (and one good block settles the count)
            self.assertEqual(v.run("cp /mnt/c /mnt/d", timeout=900), "")
            self.assertEqual(v.run("sync"), "")
            st = v.mem(base + lbl["state"], base + lbl["state"] + 1)
            self.assertEqual(st[1], 1, "drive 9 still taken by the module")
            self.assertEqual(v.run("umount /mnt"), "")
        fs = mkimage.FS(mkimage.load(vol))
        for name in ("x", "a", "b", "c", "d"):
            self.assertEqual(fs.read_file(fs.lookup("/" + name)), want, name)
        shutil.rmtree(work, ignore_errors=True)
