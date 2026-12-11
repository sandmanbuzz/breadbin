"""tools/hw/loadkit.py against the fake Ultimate (no emulator, no hardware). The C64 program itself runs in
experiments/gcr/test_hwkit.py (VICE)."""
import os
import shutil
import signal
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "hw"))
sys.path.insert(0, HERE)

import loadkit  # noqa: E402
import ultimate  # noqa: E402

KIT = {"prg": bytes([1, 8, 0]), "soak": 2, "nblk": 177, "runid": 4660}


class Harness(unittest.TestCase):
    def go(self, failed=(), tamper=None, writer=None, soak=2):
        kit = dict(KIT, soak=soak)
        fake = loadkit.fake_server(kit, failed)
        self.addCleanup(fake.stop)
        self.fake = fake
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
        self.assertIn("reboot", " ".join(r[1] for r in fake.requests[:at]), "the software IEC takes a reboot")
        self.assertEqual(sum("readmem" in r[1] for r in fake.requests), 2, "results and screen, once")

    def test_fail(self):
        _, code, res = self.go(failed=(2,))
        self.assertEqual((code, res["passed"]), (1, False), self.log)
        self.assertTrue(any("disk ID" in line and "FAIL" in line for line in self.log), self.log)

    def test_incomplete_and_garbage(self):
        def hung(f):
            def on(a, n):
                if a == loadkit.RES:
                    b = bytearray(loadkit.fake_block(2, runid=KIT["runid"]))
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
        self.assertTrue(loadkit.parse(loadkit.fake_block(2), 2, 0)["passed"])
        b = bytearray(loadkit.fake_block(2))
        b[5] -= 1
        self.assertFalse(loadkit.parse(bytes(b), 2, 0)["passed"])

    def test_a_repeat_load_that_uploaded_again_is_not_a_pass(self):
        """The C64 says P, but a step that follows a quiet LOAD did not find the drive side resident."""
        self.assertEqual(loadkit.resident_steps(4), [2, 10, 12])
        b = bytearray(loadkit.fake_block(2))
        b[32 + 32 * 1 + 30] = 0
        self.assertFalse(loadkit.parse(bytes(b), 2, 0)["passed"])

    def test_an_older_runs_results_are_no_result(self):
        """run_prg can answer ok and load nothing; RAM keeps the last run's PASS."""
        for old in (loadkit.fake_block(0, runid=KIT["runid"]), loadkit.fake_block(2, runid=1)):
            def stale(f, old=old):
                f.on_readmem = lambda a, n: f.poke(loadkit.RES, old) if a == loadkit.RES else None
            _, code, res = self.go(tamper=stale)
            self.assertEqual((code, res["passed"]), (2, False), self.log)
            self.assertIn("older run", res["error"])

    def test_refusals(self):
        """Before anything is written or run, and with nothing changed."""
        for item, value in ((loadkit.KERNALROM, "stock.bin"), (loadkit.CPUSPEED, "48"), (loadkit.SOFTIEC, None)):
            def tamper(f, item=item, value=value):
                if value is None:
                    del f.configs[item]
                else:
                    f.configs[item] = value
            with self.assertRaises(loadkit.Refused):
                self.go(tamper=tamper, writer=lambda k, lg: self.fail("wrote the disk"))
            self.assertEqual((self.fake.runs, self.fake.config_puts), ([], []))

        def printer(f):
            f.drive_enabled["printer"] = True
        with self.assertRaises(loadkit.Refused):
            self.go(tamper=printer)
        self.assertFalse(self.fake.runs)

    def test_the_writer_leaves_the_stock_kernal(self):
        def writer(kit, log):
            self.fake.configs[loadkit.KERNALROM] = ""
        with self.assertRaises(loadkit.Refused):
            self.go(writer=writer)
        self.assertFalse(self.fake.runs)
        self.assertEqual(self.fake.configs[loadkit.KERNALROM], "JiffyDOS-C64.bin")

    def test_restore_only_what_changed(self):
        def off(f):
            f.drive_enabled["a"] = False
            f.configs[loadkit.SOFTIEC] = "Disabled"
        fake, code, _ = self.go(tamper=off)
        self.assertEqual(code, 0, self.log)
        self.assertEqual(fake.config_puts, [])
        self.assertFalse(any(r[1].endswith((":on", ":off", ":reboot")) for r in fake.requests), fake.requests)

    def test_an_interrupt_waits_for_the_disk_write(self):
        """A SIGTERM to the harness during the write: the script and its EXIT trap still finish."""
        with tempfile.TemporaryDirectory() as tmp:
            script, done = os.path.join(tmp, "w.sh"), os.path.join(tmp, "restored")
            with open(script, "w") as f:
                f.write("#!/bin/sh\ntrap 'echo x > %s' EXIT\nkill -TERM %d\nsleep 1\n" % (done, os.getpid()))
            os.chmod(script, 0o755)
            before = signal.getsignal(signal.SIGTERM)
            with self.assertRaises(SystemExit):
                loadkit.write_disk({"sha256": "0", "paths": {"d64": "x"}}, lambda m: None, script)
            self.assertTrue(os.path.exists(done))
            self.assertEqual(signal.getsignal(signal.SIGTERM), before)
            with open(script, "w") as f:
                f.write("#!/bin/sh\nexit 2\n")
            with self.assertRaises(loadkit.Refused):
                loadkit.write_disk({"sha256": "0", "paths": {"d64": "x"}}, lambda m: None, script)

    def test_failed_disk_write_restores(self):
        """write-physical.sh leaves the drives and the software IEC otherwise; a failure still puts them back."""
        def writer(kit, log):
            self.fake.configs[loadkit.SOFTIEC] = "Enabled"
            raise OSError("no nibbler")
        with self.assertRaises(OSError):
            self.go(writer=writer)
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
