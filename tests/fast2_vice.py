"""fast2 (src/mod/fast2.s) on an emulated 1581 (drive 9): one block per M-E, the CLK/DATA window (no test_ prefix: not in the shards).

    tools/ci/run.sh test-only T="tests.test_fast2_vice"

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
            self.assertEqual(v.run("cp /mnt/as /mnt/b", timeout=900), "")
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
        """A copy written through fast2 is on the disk when cp returns, as the kernel's own (U2) is: the machine is
        switched off right after it (no umount: the 1581's RAM, and any dirty track cache in it, is lost). The
        kernel's own copy first, as the control for what the kernel itself leaves unwritten."""
        img9, want = make_d81()
        with Vice(IMAGE, warp=False, extra=["-drive9type", "1581", "-9", img9]) as v:     # no warp: off soon after
            v.wait_shell()
            self.assertEqual(v.run("mod load /lib/km/d81"), "")
            self.assertEqual(v.run("mount 9 /mnt"), "")
            self.assertEqual(v.run("cp /mnt/as /mnt/e", timeout=900), "")
            self.assertEqual(v.run("mod load /lib/km/fast2"), "")
            self.assertEqual(v.run("cp /mnt/as /mnt/d", timeout=900), "")   # (Fast2D81 above: these go through fast2)
            dirty = v._cmd("m 9:0087 9:0087", wait=0.5)                    # the 1581's DIRTY ($87, bit 7: track cache unwritten)
            print(f"\nDIRTY after cp: {dirty.strip()[:80]!r}", file=sys.stderr)
            m = re.search(r"(?i)0087\s+([0-9a-f]{2})\b", dirty)
            self.assertIsNotNone(m, dirty)
            self.assertFalse(int(m.group(1), 16) & 0x80, "a write left in the 1581's cache")
        for f in ("/e", "/d"):
            got = subprocess.run([sys.executable, MK, "cat", img9, f], capture_output=True).stdout
            self.assertEqual(got, want, f)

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
        r = profile(IMAGE, f"cp /mnt/{f} /dev/null",
                    os.environ.get("BREADBIN_FAST_POINTS", "bread iec_read fast2:f2_read fast2:ready fast2:install fast2:one fast2:rx").split(), "bread",
                    setup=["mod load /lib/km/d81", "mount 9 /mnt", "zeros 1 >/mnt/s", "mod load /lib/km/fast2",
                           f"cp /mnt/{f} /dev/null"],
                    extra=["-drive9type", "1581", "-9", img9],
                    peek=lambda v, b: list(v.mem(b("fast2") + st, b("fast2") + st + 8)))
        print("\n" + json.dumps(r, indent=1), file=sys.stderr)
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
