"""fast2 (src/mod/fast2.s) on an emulated 1581 (drive 9): one block per M-E, the CLK/DATA window (no test_ prefix: not in the shards).

    LAB=1 tools/ci/run.sh test-only T="tests.fast2_vice"     (LAB=1: the bench on the disk)

A c64fs volume holding /bin/as is read with the module loaded and copied back onto the volume (the writes take the
kernel's path); the copy is compared on the host and the module's counters must show every block carried, none fallen
back. BREADBIN_FAST_BENCH=1 runs at real speed and prints emulated times with and without the module.
"""
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
from vicetest import Vice  # noqa: E402
from tests.test_d81_vice import rom_1581  # noqa: E402

IMAGE = os.path.join(ROOT, "build", "breadbin.d64")
MK = os.path.join(ROOT, "tools", "mkimage.py")
BENCH = bool(os.environ.get("BREADBIN_FAST_BENCH"))
PAL_HZ = 985248


def labels():
    with open(os.path.join(ROOT, "build", "mod", "fast2.lbl")) as f:
        return {m.group(2): int(m.group(1), 16)
                for m in (re.match(r"al ([0-9A-F]{6}) \.(\S+)", ln) for ln in f) if m}


def cycles(v):
    out = v._cmd("sw")
    v._cmd("x")
    return int(re.search(r"Stopwatch:\s*(\d+)", out).group(1))



def make_d81():
    """build/t_f2.d81 holding /as (a copy of /bin/as): (its path, the bytes)."""
    root9 = os.path.join(ROOT, "build", "t_f2root")
    os.makedirs(root9, exist_ok=True)
    with open(os.path.join(ROOT, "build", "root", "bin", "as"), "rb") as f:
        want = f.read()
    with open(os.path.join(root9, "as"), "wb") as f:
        f.write(want)
    img9 = os.path.join(ROOT, "build", "t_f2.d81")
    subprocess.run([sys.executable, MK, "d81", img9, "--root", root9], check=True, capture_output=True)
    return img9, want

@unittest.skipUnless(rom_1581(), "no 1581 drive ROM (dos1581*) in VICE's DRIVES directory")
class Fast2D81(unittest.TestCase):
    def test_read_through_fast2(self):
        img9, want = make_d81()
        with Vice(IMAGE, warp=not BENCH, extra=["-drive9type", "1581", "-9", img9]) as v:
            v.wait_shell()
            self.assertEqual(v.run("mod load /lib/km/d81"), "")
            self.assertEqual(v.run("mount 9 /mnt"), "")
            ref = v.run("wc /mnt/as", timeout=900).split()[:1]
            if BENCH:
                t0 = cycles(v)
                v.run("cp /mnt/as /dev/null", timeout=900)
                print(f"\nwithout fast2, cp to null: {(cycles(v) - t0) / PAL_HZ:.2f} emulated s", file=sys.stderr)
            self.assertEqual(v.run("mod load /lib/km/fast2"), "")
            t0 = cycles(v) if BENCH else 0
            try:
                got_wc = v.run("wc /mnt/as", timeout=900 if BENCH else 150).split()[:1]
            except Exception:
                print("\nHANG c64:", v._cmd("r", wait=0.5), file=sys.stderr)
                print("drive9:", v._cmd("r 9:", wait=0.5), v._cmd("m 9:0500 9:0623", wait=0.5), v._cmd("m 9:0000 9:002f", wait=0.5), file=sys.stderr)
                print("mods:", v._cmd("m 0400 0427", wait=0.5), file=sys.stderr)
                raise
            if BENCH:
                t0 = cycles(v)
                v.run("cp /mnt/as /dev/null", timeout=900)
                print(f"with fast2, cp to null: {(cycles(v) - t0) / PAL_HZ:.2f} emulated s ({len(want) / 254:.1f} data blocks)", file=sys.stderr)
            t0 = cycles(v) if BENCH else 0
            self.assertEqual(v.run("cp /mnt/as /mnt/b", timeout=900), "")
            if BENCH:
                print(f"with fast2, cp to the 1581: {(cycles(v) - t0) / PAL_HZ:.2f} emulated s", file=sys.stderr)
            for i in range(int(os.environ.get("BREADBIN_F2_STRESS", "0"))):   # rounds of write then read (hf26's)
                self.assertEqual(v.run("rm /mnt/c", timeout=300) if i else "", "")
                self.assertEqual(v.run("cp /mnt/as /mnt/c", timeout=900), "")
                self.assertEqual(v.run("wc /mnt/c", timeout=900).split()[:1], ref)
                v.run("cp /mnt/b /dev/null", timeout=900)
            ls = v.run("mod ls")
            m = re.search(r"slot (\d+) \(fast2\): page (\d+)", ls)
            self.assertIsNotNone(m, ls)
            lbl, base = labels(), int(m.group(2)) << 8
            st = v.mem(base + lbl["state"], base + lbl["state"] + 3)
            ng = v.mem(base + lbl["f2_ng"], base + lbl["f2_ng"] + 1)
            nf = v.mem(base + lbl["f2_nf"], base + lbl["f2_nf"] + 1)
            ng, nf = ng[0] | ng[1] << 8, nf[0] | nf[1] << 8
            print(f"\nfast2: state {list(st)}, blocks carried {ng}, fallen back {nf}", file=sys.stderr)
            fl = v.mem(base + lbl["f2_fl"], base + lbl["f2_fl"] + 9)
            print(f"why {list(v.mem(base + lbl['f2_why'], base + lbl['f2_why'] + 4))}, last failure {list(fl)}", file=sys.stderr)
            self.assertEqual(v.run("umount /mnt"), "")
            self.assertEqual(v.run("mod unload " + m.group(1)), "")
            self.assertNotIn("fast2", v.run("mod ls"))
        got = subprocess.run([sys.executable, MK, "cat", img9, "/b"], capture_output=True, check=True).stdout
        bad = [i for i in range(min(len(got), len(want))) if got[i] != want[i]]
        print(f"b: {len(got)} of {len(want)} bytes, {len(bad)} differ", file=sys.stderr)
        for blk in sorted({i // 254 for i in bad})[:12]:
            d = [i for i in bad if i // 254 == blk]
            print(f"  block {blk}: {len(d)} differ, xor bits {sum(got[i] ^ want[i] for i in d) and '%02x' % (__import__('functools').reduce(lambda a, b: a | b, (got[i] ^ want[i] for i in d)))}, first at {d[0] % 254}: got {got[d[0]]:02x} want {want[d[0]]:02x}", file=sys.stderr)
        self.assertEqual(got_wc, ref)
        self.assertEqual(got, want)
        self.assertEqual(st[1], 1)                  # drive 9
        self.assertEqual(nf, 0)
        self.assertGreaterEqual(ng, 2 * (len(want) // 254))

    def test_power_off_after_write(self):
        """Writes through fast2 leave the drive as the kernel's own (U2) leave it: the 1581's DIRTY ($87, bit 7: its track
        cache holds what the disk lacks) the same after a one-block echo, and every copy on the image once VICE has gone
        (no umount). A 1581 writes a dirty track back when the head leaves it (hardware-notes, 2026-12-02). After a cp
        the two can differ (vs13: std 80, fast2 00, the same track and side): fast2's reads move the cache more, and
        a cleaner cache is no regression, so the cp's state is only printed."""
        img9, want = make_d81()
        with Vice(IMAGE, warp=False, extra=["-drive9type", "1581", "-9", img9]) as v:
            v.wait_shell()
            self.assertEqual(v.run("mod load /lib/km/d81"), "")
            self.assertEqual(v.run("mount 9 /mnt"), "")
            dirty = []

            def drive():
                out = v._cmd("m 9:0087 9:0097", wait=0.5)
                b = [int(x, 16) for ln in re.findall(r"(?im)>9:00[89][0-9a-f]\s+((?:[0-9a-f]{2}\s{1,2})+)", out)
                     for x in ln.split()]
                self.assertEqual(len(b), 17, out)
                print(f"  DIRTY {b[0]:02x} CTRK {b[0x95 - 0x87]:02x} side {b[0x97 - 0x87]:02x}", file=sys.stderr)
                return b[0] & 0x80
            for name in ("e", "d"):
                if name == "d":
                    self.assertEqual(v.run("mod load /lib/km/fast2"), "")   # (Fast2D81 above: these go through fast2)
                self.assertEqual(v.run(f"cp /mnt/as /mnt/{name}", timeout=900), "")
                print(f"\ncp /mnt/as /mnt/{name}:", file=sys.stderr)
                drive()
                self.assertEqual(v.run(f"echo x >/mnt/{name}2", timeout=300), "")
                print(f"echo x >/mnt/{name}2:", file=sys.stderr)
                dirty.append(drive())
            print(f"\nDIRTY after the std echo, the fast2 echo: {dirty}", file=sys.stderr)
            self.assertEqual(dirty[1], dirty[0])
        cat = lambda f: subprocess.run([sys.executable, MK, "cat", img9, f], capture_output=True).stdout
        for f, w in (("/e", want), ("/d", want), ("/e2", b"x\n")):
            self.assertEqual(cat(f), w, f)
        # /d2's last write was still dirty in the drive's cache when VICE quit (no track change after it): lost, as a
        # power-off loses a U2 write (vs14: b"x"). /e2's was flushed by the later cp.
        self.assertIn(cat("/d2"), (b"", b"x", b"x\n"))

    def test_write_protected(self):
        """A write-protected disk: a write through fast2 fails as the kernel's does (an error, no hang), the drive's
        cache does not keep the refused block, and reads still give the disk's bytes."""
        img9, want = make_d81()
        with Vice(IMAGE, warp=True, extra=["-drive9type", "1581", "-attach9ro", "-9", img9]) as v:
            v.wait_shell()
            self.assertEqual(v.run("mod load /lib/km/d81"), "")
            self.assertEqual(v.run("mount 9 /mnt"), "")
            std = v.run("cp /mnt/as /mnt/e", timeout=300)
            self.assertEqual(v.run("mod load /lib/km/fast2"), "")
            ref = v.run("wc /mnt/as", timeout=300)
            got = v.run("cp /mnt/as /mnt/d", timeout=300)
            print(f"\nstd cp: {std!r}; fast2 cp: {got!r}", file=sys.stderr)
            self.assertNotEqual(std, "")                   # the kernel's own write is refused
            self.assertNotEqual(got, "")                   # and so is fast2's
            self.assertEqual(v.run("wc /mnt/as", timeout=300), ref)
            self.assertEqual(v.run("echo ok"), "ok")
        self.assertEqual(subprocess.run([sys.executable, MK, "cat", img9, "/as"], capture_output=True).stdout, want)


@unittest.skipUnless(rom_1581() and os.environ.get("BREADBIN_FAST_BENCH") in ("2", "2s"), "BREADBIN_FAST_BENCH=2 (2s: a one-block file): the profile")
class Fast2Prof(unittest.TestCase):
    def test_profile(self):
        import json
        from vprof import profile, load_labels
        st = load_labels(os.path.join(ROOT, "build", "mod", "fast2.lbl"))["state"]   # state[4], f2_i, f2_ng, f2_nf
        img9, _ = make_d81()
        f = "s" if os.environ["BREADBIN_FAST_BENCH"] == "2s" else "as"    # s: one block, written in the setup
        pts = os.environ.get("BREADBIN_FAST_POINTS", "bread iec_read fast2:f2_read fast2:ready fast2:install fast2:one fast2:rx").split()
        r = profile(IMAGE, f"cp /mnt/{f} /dev/null", pts,
                    os.environ.get("BREADBIN_FAST_ANCHOR", "bread"),
                    setup=["mod load /lib/km/d81", "mount 9 /mnt", "zeros 1 >/mnt/s", "mod load /lib/km/fast2",
                           f"cp /mnt/{f} /dev/null"],
                    extra=["-drive9type", "1581", "-9", img9],
                    peek=lambda v, b: list(v.mem(b("fast2") + st, b("fast2") + st + 8)))
        print("\n" + json.dumps(r, indent=1), file=sys.stderr)
        if "fast2:rx" in pts:
            self.assertTrue(any(p["to"] == "fast2:rx" for p in r["phases"]), "the fast path never ran")


@unittest.skipUnless(rom_1581() and os.environ.get("BREADBIN_FAST_BENCH", "")[:1] == "3", "BREADBIN_FAST_BENCH=3 (3:N, N blocks in /z): fast2_hw in VICE")
class Fast2HwDry(unittest.TestCase):
    def test_dry(self):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import fast2_hw
        img, _ = make_d81()
        v = Vice(IMAGE, warp=False, extra=["-drive10type", "1581", "-10", img])
        self.assertEqual(fast2_hw.main(["--quiet", "20", "--reps", "1", "--blocks", os.environ.get("BREADBIN_FAST_BENCH")[2:] or "6", "--sparse", "5"], v), 0)


@unittest.skipUnless(rom_1581() and os.environ.get("BREADBIN_FAST_BENCH") == "4", "BREADBIN_FAST_BENCH=4: zeros")
class ZerosDry(unittest.TestCase):
    def test_zeros(self):
        img, _ = make_d81()
        with Vice(IMAGE, extra=["-drive10type", "1581", "-10", img]) as v:
            v.wait_shell()
            for c in ["zeros", "zeros 2 | wc", "zeros 2 >/z", "ls -l /z", "mod load /lib/km/d81", "mount 10 /mnt",
                      "zeros 2 >/mnt/z", "ls -l /mnt"]:
                try:
                    print(f"\n{c!r}: {v.run(c, timeout=120)!r}", file=sys.stderr)
                except TimeoutError as e:
                    print(f"\n{c!r}: TIMEOUT {str(e)[-400:]!r}", file=sys.stderr)
                    break



@unittest.skipUnless(os.environ.get("BREADBIN_FAST_BENCH") == "5", "BREADBIN_FAST_BENCH=5: sum")
class SumCheck(unittest.TestCase):
    def test_sum(self):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from fast2_hw import bsd_sum
        want = bsd_sum(open(os.path.join(ROOT, "build", "root", "bin", "as"), "rb").read())
        with Vice(IMAGE) as v:
            v.wait_shell()
            self.assertEqual(v.run("sum /bin/as", timeout=300), str(want))
            self.assertEqual(v.run("echo hi | sum"), str(bsd_sum(b"hi\n")))
