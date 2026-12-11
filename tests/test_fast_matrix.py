"""The head-to-head matrix (docs/design/fast-io.md 18.17): emulated seconds for three operations,
one configuration per run. The configuration is chosen by the container (its drive and KERNAL ROMs,
via BREADBIN_CI_JIFFY) and by BREADBIN_MATRIX:
  plain  no module: the kernel's own path
  fast   `mod load /lib/km/fast` first, and the module's counters are printed after

Time is the emulated stopwatch (cycles / PAL clock), so the run may use warp; wall time is not
measured. The REU is not attached, so the block cache is off.
Run one configuration: tools/ci/run.sh test-only T="tests.test_fast_matrix.Matrix.test_matrix"
"""
import os
import re
import shutil
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from vicetest import Vice  # noqa: E402

IMAGE = os.path.join(ROOT, "build", "breadbin.d64")
MOD = os.path.join(ROOT, "build", "mod")
PAL_HZ = 985248
MODE = os.environ.get("BREADBIN_MATRIX", "plain")
OPS = ["wc /bin/as", "cp /bin/basic /home/mx", "wc /home/mx"]


def labels():
    with open(os.path.join(MOD, "fast.lbl")) as f:
        return {m.group(2): int(m.group(1), 16)
                for m in (re.match(r"al ([0-9A-F]{6}) \.(\S+)", ln) for ln in f) if m}


def cycles(v):
    out = v._cmd("sw")
    v._cmd("x")
    return int(re.search(r"Stopwatch:\s*(\d+)", out).group(1))


class Matrix(unittest.TestCase):
    def test_matrix(self):
        self.assertIn(MODE, ("plain", "fast"))
        img = os.path.join(ROOT, "build", "test_fast_matrix.d64")
        shutil.copy(IMAGE, img)
        v = Vice(img, warp=True)
        try:
            v.wait_shell()
            if MODE == "fast":
                self.assertEqual(v.run("mod load /lib/km/fast"), "")
            for op in OPS:
                t0 = cycles(v)
                out = v.run(op, timeout=900)
                secs = (cycles(v) - t0) / PAL_HZ
                self.assertNotIn("rror", out, op)
                print(f"MATRIX mode={MODE} op={op!r} emulated_s={secs:.2f}", file=sys.stderr)
            if MODE == "fast":
                ls = v.run("mod ls")
                base = int(re.search(r"\(fast\): page (\d+)", ls).group(1)) << 8
                lbl = labels()
                st = v.mem(base + lbl["state"], base + lbl["state"])[0]
                nf = v.mem(base + lbl["ft_nf"], base + lbl["ft_nf"])[0]
                ng = v.mem(base + lbl["ft_ng"], base + lbl["ft_ng"] + 1)
                print(f"MATRIX counters state={st:#x} carried={ng[0] | ng[1] << 8} fallen={nf}", file=sys.stderr)
        finally:
            v.close()


if __name__ == "__main__":
    unittest.main()
