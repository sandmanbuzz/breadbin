"""fast2 (src/mod/fast2.s) on an emulated 1581 (drive 9): one block per M-E, Krill's wire (no test_ prefix: not in the shards).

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


@unittest.skipUnless(rom_1581(), "no 1581 drive ROM (dos1581*) in VICE's DRIVES directory")
class Fast2D81(unittest.TestCase):
    def test_read_through_fast2(self):
        root9 = os.path.join(ROOT, "build", "t_f2root")
        os.makedirs(root9, exist_ok=True)
        with open(os.path.join(ROOT, "build", "root", "bin", "as"), "rb") as f:
            want = f.read()
        with open(os.path.join(root9, "as"), "wb") as f:
            f.write(want)
        img9 = os.path.join(ROOT, "build", "t_f2.d81")
        subprocess.run([sys.executable, MK, "d81", img9, "--root", root9], check=True, capture_output=True)
        with Vice(IMAGE, warp=not BENCH, extra=["-drive9type", "1581", "-9", img9]) as v:
            v.wait_shell()
            self.assertEqual(v.run("mod load /lib/km/d81"), "")
            self.assertEqual(v.run("mount 9 /mnt"), "")
            ref = v.run("wc /mnt/as", timeout=900).split()[:1]
            if True:
                print("\n" + v._cmd("m 9:0060 9:006f", wait=0.5), file=sys.stderr)
                v._cmd("x")
            if BENCH:
                t0 = cycles(v)
                v.run("wc /mnt/as", timeout=900)
                print(f"\nwithout fast2: {(cycles(v) - t0) / PAL_HZ:.2f} emulated s", file=sys.stderr)
            self.assertEqual(v.run("mod load /lib/km/fast2"), "")
            t0 = cycles(v) if BENCH else 0
            got_wc = v.run("wc /mnt/as", timeout=900).split()[:1]
            if BENCH:
                print(f"with fast2: {(cycles(v) - t0) / PAL_HZ:.2f} emulated s", file=sys.stderr)
            self.assertEqual(v.run("cp /mnt/as /mnt/b", timeout=900), "")
            ls = v.run("mod ls")
            m = re.search(r"slot (\d+) \(fast2\): page (\d+)", ls)
            self.assertIsNotNone(m, ls)
            lbl, base = labels(), int(m.group(2)) << 8
            st = v.mem(base + lbl["state"], base + lbl["state"] + 3)
            ng = v.mem(base + lbl["f2_ng"], base + lbl["f2_ng"] + 1)
            nf = v.mem(base + lbl["f2_nf"], base + lbl["f2_nf"] + 1)
            ng, nf = ng[0] | ng[1] << 8, nf[0] | nf[1] << 8
            print(f"\nfast2: dbg {v.mem(base + lbl['dbg'], base + lbl['dbg'])[0]} state {list(st)}, blocks carried {ng}, fallen back {nf}", file=sys.stderr)
            if "dbgr" in lbl:
                r = v.mem(base + lbl["dbgr"], base + lbl["dbgr"] + 255)
                print("ring (trk sct secw hk):", " ".join("%d/%d:%d:%x" % tuple(r[i:i + 4]) for i in range(0, 256, 4)),
                      file=sys.stderr)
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
