"""The hardware kit's C64 program (hwkit.s) in VICE, before it meets the machine: it passes on a good disk and
fails on a damaged file, on swapped blocks and on a forced fallback. The kit is started as on hardware (a PRG
at $0801, SYS 2061) and its records are read by the harness's own parser (tools/hw/loadkit.py).

    tools/ci/run.sh test-only T="experiments.gcr.test_hwkit"
"""
import os
import sys
import time
import unittest

LAB = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(LAB))
for p in (LAB, os.path.join(ROOT, "tools"), os.path.join(ROOT, "tools", "hw")):
    sys.path.insert(0, p)

import loadkit  # noqa: E402
from d64lay import offset  # noqa: E402
from vicetest import Vice  # noqa: E402

NTSC = "-ntsc" in os.environ.get("BREADBIN_VICE_ARGS", "")


class HwKit(unittest.TestCase):
    def go(self, tag, soak=0, badid=False, damage=None, extra=(), secs=420):
        """Build, write the (damaged) disk, type SYS 2061, wait for the end; -> the parsed records."""
        kit = loadkit.build(soak, badid=badid)
        d64 = bytearray(kit["d64"])
        if damage:
            damage(d64, kit["chain"])
        out = os.path.join(ROOT, "build", "loadkit")
        os.makedirs(out, exist_ok=True)
        img = os.path.join(out, "vice_%s.d64" % tag)
        with open(img, "wb") as f:
            f.write(d64)
        v = Vice(img, warp=True, extra=tuple(extra), boot_device=None)
        try:
            v.wait_for("ready.", timeout=60)
            body = kit["prg"][2:]
            for i in range(0, len(body), 32):
                v._cmd("> %04x %s" % (0x0801 + i, " ".join("%02x" % b for b in body[i:i + 32])))
            v._cmd("x")
            v.type("sys2061\n")
            end = time.time() + secs
            while True:                     # polling is harmless here; on hardware it is not
                time.sleep(5)
                head = bytes(v.mem(loadkit.RES, loadkit.RES + 11))
                if head[:4] == b"HWK1" and head[4] == 0x0D:
                    break
                if time.time() > end:
                    self.fail("%s: the kit did not finish:\n%s" % (tag, v.screen()))
                v._cmd("x")
            res = loadkit.parse(bytes(v.mem(loadkit.RES, loadkit.RES + loadkit.RESN - 1)), soak, kit["runid"])
            screen = v.screen()
        finally:
            v.close()
        print("\n--- %s ---\n%s" % (tag, screen), file=sys.stderr)
        for s in res["steps"]:
            print(loadkit.step_line(s, time.time()), file=sys.stderr)
        res["screen"] = screen
        return res

    def test_good(self):
        r = self.go("good", soak=2)
        self.assertTrue(r["passed"], r)
        self.assertEqual(r["video"], "NTSC" if NTSC else "PAL")
        self.assertEqual([s["step"] for s in r["steps"]],
                         ["COLD", "WARM", "WARM", "ROM", "AFTROM", "AFTROM", "MISSING", "AFTMISS", "SOAK", "SOAK"])
        for s in r["steps"]:
            if s["step"] == "MISSING":
                self.assertEqual((s["reason"], s["errch"], s["errch2"]), (6, "62", "00"), s)
            elif s["step"] == "ROM":
                self.assertEqual((s["reason"], s["errch"]), (0xEE, "00"), s)
            else:
                ec = "--" if s["n"] in (1, 9) else "00"          # a quiet step: the next finds the drive side
                self.assertEqual((s["reason"], s["errch"], s["blocks"]), (0, ec, 177), s)
        self.assertEqual([s["n"] for s in r["steps"] if s["resident"]], [2, 10])
        self.assertEqual(loadkit.resident_steps(2), [2, 10])
        by = {s["step"]: s["seconds"] for s in r["steps"]}
        # stock ROMs: the ROM's LOAD takes 113 s; JiffyDOS: 19 s; the hook 9 s
        self.assertLess(by["COLD"] * 1.5, by["ROM"], "the times are the LOADs' own")
        self.assertIn("pass, failed steps 00", r["screen"].lower())

    def check_bad_data(self, r):
        self.assertTrue(r["complete"], r)
        self.assertFalse(r["passed"], r)
        self.assertEqual(r["install"], "ok")
        first, last = r["steps"][0], r["steps"][-1]
        self.assertIn("file bytes", first["failed"], first)
        # the CONTROL step reads the same damage with the ROM's LOAD: the disk, not the loader
        self.assertEqual((len(r["steps"]), last["step"], last["reason"]), (2, "CONTROL", 0xEE), r["steps"])
        self.assertIn("file bytes", last["failed"], last)
        self.assertIn("fail, failed steps 02", r["screen"].lower())

    def test_corrupt_byte(self):
        """One byte of one block of X: a good GCR sector with the wrong contents."""
        def damage(d64, chain):
            d64[offset(*chain[90]) + 100] ^= 0x01
        self.check_bad_data(self.go("byte", damage=damage))

    def test_swapped_blocks(self):
        """The data of two blocks exchanged, the chain intact: every byte present, the same sum, wrong order."""
        def damage(d64, chain):
            a, b = offset(*chain[40]), offset(*chain[41])
            d64[a + 2:a + 256], d64[b + 2:b + 256] = d64[b + 2:b + 256], d64[a + 2:a + 256]
        self.check_bad_data(self.go("swap", damage=damage))

    def check_fallback(self, r, reason, steps=10):
        self.assertTrue(r["complete"], r)
        self.assertFalse(r["passed"], r)
        self.assertEqual(len(r["steps"]), steps - 2, "a fallback does not end the run")
        for s in r["steps"]:
            if s["step"] == "ROM":
                self.assertEqual(s["failed"], [], s)
            else:
                self.assertEqual((s["failed"], s["reason"]), (["path (fallback)"], reason), s)

    def test_forced_fallback(self):
        """ldtool's badid: the hook takes the disk for another one (reason 10) and hands every LOAD to the ROM.
        The bytes are right, so only the path says so. MISSING's reason is then 10, not 6."""
        r = self.go("badid", badid=True)
        self.check_fallback(r, 10)
        self.assertIn("fail, failed steps 07", r["screen"].lower())

    def test_other_device(self):
        """A second drive on the bus (the owner forgot one): reason 11 everywhere."""
        blank = os.path.join(ROOT, "build", "loadkit", "blank9.d64")
        os.makedirs(os.path.dirname(blank), exist_ok=True)
        with open(blank, "wb") as f:
            f.write(bytes(174848))
        r = self.go("drive9", extra=("-drive9type", "1541", "-9", blank))
        self.check_fallback(r, 11)

    def test_stale_disk(self):
        """H on the disk is not this build's: refuse before running it."""
        def damage_h(d64, chain):
            t, s = d64[offset(18, 1) + 3], d64[offset(18, 1) + 4]
            d64[offset(t, s) + 200] ^= 0x01
        r = self.go("stale", damage=damage_h)
        self.assertTrue(r["complete"], r)
        self.assertFalse(r["passed"], r)
        self.assertIn("differ", r["install"])
        self.assertEqual(r["steps"], [])


if __name__ == "__main__":
    unittest.main()
