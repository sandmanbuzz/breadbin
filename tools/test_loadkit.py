"""tools/hw/loadkit.py against the fake Ultimate (no emulator, no hardware). The C64 program itself runs in
experiments/gcr/test_hwkit.py (VICE)."""
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "hw"))
sys.path.insert(0, HERE)

import loadkit  # noqa: E402
import ultimate  # noqa: E402

KIT = {"prg": bytes([1, 8, 0]), "soak": 2, "nblk": 177}


class Harness(unittest.TestCase):
    def go(self, failed=(), tamper=None, writer=None, soak=2):
        kit = dict(KIT, soak=soak)
        fake = loadkit.fake_server(kit, failed)
        self.addCleanup(fake.stop)
        if tamper:
            tamper(fake)
        self.log, self.slept = [], []

        def sleep(s):
            self.slept.append((s, len(fake.requests)))
        u = ultimate.Ultimate(fake.host, port=fake.port)
        code, res = loadkit.run(u, kit, 600, self.log.append, writer, sleep=sleep)
        return fake, code, res

    def test_pass_and_restore(self):
        fake, code, res = self.go()
        self.assertEqual((code, res["passed"], len(res["steps"])), (0, True, 10), self.log)
        self.assertEqual(fake.configs[loadkit.SOFTIEC], "UCI Only", "put back")
        paths = [r[1] for r in fake.requests]
        self.assertTrue(any("drives/a:off" in p for p in paths))
        self.assertTrue(any("drives/a:on" in p for p in paths))
        self.assertFalse(any("flash" in p for p in paths))

    def test_no_contact_during_the_run(self):
        """Nothing between run_prg and the end of the fixed wait; then one read of the results."""
        fake, _, _ = self.go()
        at = [n for s, n in self.slept if s == 600][0]
        self.assertIn("runners:run_prg", fake.requests[at - 1][1])
        self.assertIn("readmem", fake.requests[at][1])
        self.assertEqual(sum("readmem" in r[1] for r in fake.requests), 2, "results and screen, once")

    def test_fail(self):
        _, code, res = self.go(failed=(2,))
        self.assertEqual((code, res["passed"]), (1, False), self.log)
        self.assertTrue(any("disk ID" in line and "FAIL" in line for line in self.log), self.log)

    def test_incomplete_and_garbage(self):
        def hung(f):
            def on(a, n):
                if a == loadkit.RES:
                    b = bytearray(loadkit.fake_block(2))
                    b[4] = 0
                    f.poke(loadkit.RES, bytes(b))
            f.on_readmem = on
        _, code, res = self.go(tamper=hung)
        self.assertEqual((code, res["passed"]), (2, False), self.log)

        def nothing(f):
            f.on_readmem = None
        fake, code, res = self.go(tamper=nothing)
        self.assertEqual((code, res["passed"]), (2, False), self.log)
        self.assertEqual(fake.configs[loadkit.SOFTIEC], "UCI Only")

    def test_a_missing_step_is_not_a_pass(self):
        """The C64 says P, but the soak asked for is not all there."""
        kit = dict(KIT, soak=2)
        self.assertTrue(loadkit.parse(loadkit.fake_block(2))["passed"])
        b = bytearray(loadkit.fake_block(2))
        b[5] -= 1
        self.assertFalse(loadkit.parse(bytes(b), kit["nblk"])["passed"])

    def test_failed_disk_write_restores(self):
        """write-physical.sh leaves the drives and the software IEC otherwise; a failure still puts them back."""
        def writer(kit, log):
            f = self.fake
            f.configs[loadkit.SOFTIEC] = "Enabled"
            raise OSError("no nibbler")

        def keep(f):
            self.fake = f
        with self.assertRaises(OSError):
            self.go(writer=writer, tamper=keep)
        self.assertEqual(self.fake.configs[loadkit.SOFTIEC], "UCI Only", self.log)
        self.assertFalse(self.fake.runs, "no run after a failed write")

    @unittest.skipUnless(shutil.which("ca65"), "no ca65")
    def test_cli_dry_run_never_uses_the_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("BREADBIN_ULTIMATE")
            os.environ["BREADBIN_ULTIMATE"] = "192.0.2.1:9"   # TEST-NET: a use of it would fail
            try:
                self.assertEqual(loadkit.main(["run", "--dry-run", "--soak", "1", "--out", tmp]), 0)
            finally:
                if old is None:
                    del os.environ["BREADBIN_ULTIMATE"]
                else:
                    os.environ["BREADBIN_ULTIMATE"] = old

    def test_pattern(self):
        """No two 254-byte blocks alike, so swapped blocks cannot pass."""
        p = loadkit.pattern(loadkit.FLEN)
        blocks = [p[i:i + 254] for i in range(0, len(p), 254)]
        self.assertEqual(len(set(blocks)), 177)


if __name__ == "__main__":
    unittest.main()
