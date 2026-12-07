"""The first stage (loader lane D; fast2.md, "First stage (lane D)") under VICE: time from the KERNAL's LOAD
to the file's program running, the two-stage loader (ldboot.py: LD of 2 blocks, LD2 = ld.s's PRG) against
the one-stage LD (ldtool.py), on the same file, PAL and NTSC, stock ROMs, screen on.

Timing: emulated cycles by the monitor's stopwatch, from BASIC's call of the KERNAL's LOAD ($FFD5, VICE's
autostart typed LOAD"*",8,1) to the store of $A5 to $03FC by X's program (its RUN, typed by the autostart
after READY): the second store to $03FC after the LOAD (LD2 or LD clears it first). The emulator starts
without warp so the breakpoint is set before the autostart's LOAD; warp is switched on from there.

  tools/ci/run.sh test-only T="experiments.gcr.test_ldboot.LdBoot experiments.gcr.test_ldboot.LdBootNtsc"
Diagnostics: LdBootProbe (send against read per block), LdBootDrive (the DOS's job loop per read),
LdBootIl<k> (LD2 at interleave k; run.sh passes no environment, so the sweep is by class)."""
import os
import re
import shlex
import socket
import subprocess
import sys
import tempfile
import time
import unittest

LAB = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(LAB))
sys.path.insert(0, LAB)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import vicetest  # noqa: E402

PROMPT = re.compile(r"\([C0-9]+:\$([0-9a-f]{4})\) $")


class Mon:
    """VICE started by us (no warp, the autostart), its remote monitor driven line by line."""

    def __init__(self, img, extra=()):
        self.port = vicetest._free_port()
        args = [vicetest.X64, "-default", "+sound", "-minimized", "-remotemonitor",
                "-remotemonitoraddress", "ip4://127.0.0.1:%d" % self.port] + list(extra)
        args += shlex.split(os.environ.get("BREADBIN_VICE_ARGS", ""))     # run.sh: BREADBIN_CI_JIFFY
        args += ["-autostart", img]
        self.log = tempfile.NamedTemporaryFile(prefix="vice", suffix=".log", delete=False)
        self.proc = subprocess.Popen(args, stdout=self.log, stderr=subprocess.STDOUT)
        self.s = None
        end = time.time() + 20
        while time.time() < end:
            try:
                self.s = socket.create_connection(("127.0.0.1", self.port), timeout=2)
                break
            except OSError:
                time.sleep(0.1)
        if not self.s:
            raise RuntimeError("no VICE monitor")
        self.buf = ""

    def read(self, timeout):
        """Until the output ends in a prompt and stays quiet for a moment."""
        end = time.time() + timeout
        out = ""
        while time.time() < end:
            self.s.settimeout(0.1)
            try:
                d = self.s.recv(65536)
            except socket.timeout:
                if PROMPT.search(out):
                    return out
                continue
            if not d:
                raise RuntimeError("monitor closed")
            out += d.decode(errors="replace")
        raise TimeoutError("no prompt: %r" % out[-300:])

    def cmd(self, c, timeout=30):
        self.s.sendall((c + "\n").encode())
        return self.read(timeout)

    def go(self, timeout):
        """x, then the next stop (a breakpoint): its output."""
        self.s.sendall(b"x\n")
        return self.read(timeout)

    def sw(self):
        out = self.cmd("sw")
        m = re.search(r"(\d{4,})", out.split("(C:")[0] if "(C:" in out else out)
        if not m:
            m = re.search(r"(\d{4,})", out)
        assert m, "no stopwatch in %r" % out
        return int(m.group(1))

    def mem(self, a, n):
        out = self.cmd("m %04x %04x" % (a, a + n - 1))
        data = []
        for ln in out.splitlines():
            m = re.search(r">[C0-9]+:([0-9a-f]{4})  ", ln)
            if m:
                data += [int(t, 16) for t in ln[m.end():].split()[:16] if re.fullmatch(r"[0-9a-f]{2}", t)]
        return bytes(data[:n])

    def close(self):
        try:
            self.s.sendall(b"quit\n")
            time.sleep(0.3)
            self.s.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()


class LdBoot(unittest.TestCase):
    BLOCKS = 120
    EXTRA = ()
    HZ = 985248.0
    IL = 13                 # ldboot.IL: see fast2.md, the job loop's lookahead
    RESERVE = ()

    def setUp(self):
        import ldtool
        import ldboot
        self.ldtool, self.ldboot = ldtool, ldboot
        self.il = self.IL

    IDLE = False            # 5.3 s between the stage's start and its work: the drive's motor is off
    # (a delay loop at $CF00, then the stage again), as when RUN is typed a while after the LOAD

    def timed(self, d64, tag, labels, rcv=None, ld2=None):
        """LOAD to X's RUN: {t_stage (the first stage's start at 2061), t_ld (LD/LD2 clears $03FC), t_x}.
        With rcv (the two-stage): t_rcv (unless the prologue fell back), LD2's bytes at its entry (checked
        against ld2) and flag (the stage's fallback flag)."""
        img = os.path.join(ROOT, "build", "ldb_%s.d64" % tag)
        os.makedirs(os.path.dirname(img), exist_ok=True)
        with open(img, "wb") as f:
            f.write(d64)
        m = Mon(img, self.EXTRA)
        try:
            m.cmd("break exec ffd5")
            out = m.go(120)
            self.assertIn("ffd5", out.lower(), "not stopped at the LOAD: %r" % out[-200:])
            m.cmd("del")
            m.cmd("sw reset")
            m.cmd("resourceset WarpMode 1")
            m.cmd("break exec 080d")
            self.step(m, 120, "the stage's start")
            t = {"t_stage": m.sw()}
            m.cmd("del")
            if self.IDLE:
                m.cmd("> cf00 a0 00 a2 00 ca d0 fd 88 d0 f8 ce 20 cf d0 f1 4c 0d 08")
                m.cmd("> cf20 10")
                m.cmd("r pc = cf00")
                m.cmd("break exec 080d")
                self.step(m, 60, "the stage again")
                t["t_idle"] = m.sw()
                m.cmd("del")
            if rcv is not None:     # the receiver's start (the M-W and M-E are done), then LD2's entry
                m.cmd("break exec %04x" % rcv)
                m.cmd("break exec 080d")
                out = self.step(m, 60, "the receiver or LD2")
                if int(PROMPT.search(out).group(1), 16) == rcv:
                    t["t_rcv"] = m.sw()
                    out = self.step(m, 60, "LD2's entry")
                self.assertEqual(int(PROMPT.search(out).group(1), 16), 0x080d, "not at LD2's entry")
                self.assertEqual(m.mem(0x0801, len(ld2) - 2), ld2[2:], "LD2 at its entry")
                t["flag"] = m.mem(0x02a7, 1)[0]
                m.cmd("del")
            print("ldboot watch: %r" % m.cmd("watch store 03fc")[-100:], file=sys.stderr)
            self.step(m, self.WAIT, "LD's start")
            t["t_ld"] = m.sw()
            out = self.step(m, self.WAIT, "X's RUN")
            t["t_x"] = m.sw()
            a = m.mem(0x03fc, 1)
            m.cmd("del")
            m.cmd("bank ram")
            st = {k: m.mem(labels[k], 1)[0] for k in ("rst", "rg15", "ncmd", "nacc", "nrej", "nres")}
            t.update(st)
            t["mem"] = m.mem(0x0801, self.end - 0x0801)
            m.cmd("bank cpu")
            t["after"] = out[-120:]
            t["a"] = a
            return t
        finally:
            m.close()

    WAIT = 90

    def step(self, m, secs, what):
        try:
            return m.go(secs)
        except TimeoutError:
            pass
        try:
            print("ldboot diag (%s): c64 %s" % (what, " ".join(m.cmd("r").split()[-14:])), file=sys.stderr)
            for a, b in ((0xc000, 0xc0ff), (0x0801, 0x0840), (0x00f8, 0x00ff), (0x0002, 0x0002), (0x02a7, 0x02a7)):
                print("ldboot diag: c64 %04x: %s" % (a, m.mem(a, b - a + 1).hex()), file=sys.stderr)
            m.cmd("device 8:")
            print("ldboot diag: drive %s" % " ".join(m.cmd("r").split()[-14:]), file=sys.stderr)
            for a, b in ((0x0000, 0x002f), (0x0500, 0x0580), (0x1800, 0x180f), (0x0300, 0x0310)):
                print("ldboot diag: drive %04x: %s" % (a, m.mem(a, b - a + 1).hex()), file=sys.stderr)
            m.cmd("device c:")
        except Exception as e:     # diagnostics only
            print("ldboot diag failed: %r" % e, file=sys.stderr)
        self.fail("timed out: " + what)

    ONLY_NEW = False        # the two-stage alone (a fault or a path, not a timing against LD)
    FAULT = {}              # ldboot.build's faults
    FLAG = 0                # the stage's fallback flag expected

    def test_vs_ld(self):
        prg = self.ldtool.test_file(self.BLOCKS)
        old = self.ldtool.build(prg, b"X", reserve=self.RESERVE)
        new = self.ldboot.build(prg, b"X", il=self.il, reserve=self.RESERVE, **self.FAULT)
        self.end = old["file_end"]
        self.assertEqual(old["prg"], new["ld2"], "LD2 is LD")
        sec = lambda c: c / self.HZ  # noqa: E731
        res = {}
        for tag, r in (("new", new),) + (() if self.ONLY_NEW else (("old", old),)):
            t = self.timed(r["d64"], "%s%s" % (tag, self.__class__.__name__.lower()), r["labels"],
                           r["stage_labels"]["rcv"] if tag == "new" else None, r.get("ld2"))
            mem = t.pop("mem")
            print("ldboot %s %s: %s" % (self.__class__.__name__, tag, {k: v for k, v in t.items() if k != "a"}),
                  file=sys.stderr)
            self.assertEqual(t["a"], b"\xa5", "%s: X did not run" % tag)
            self.assertEqual(t["rst"], 0, "%s: LD fell back (reason %d)" % (tag, t["rst"]))
            self.assertEqual(mem, prg[2:], "%s: the loaded memory" % tag)
            if tag == "new":
                self.assertEqual(t["flag"], self.FLAG, "the stage's fallback flag")
            res[tag] = t
        n = res["new"]
        if self.ONLY_NEW:
            print("ldboot %s: LD %d blocks (%d B); LOAD to stage %.3f s, to LD2 %.3f s, to X running %.3f s%s" % (
                self.__class__.__name__, new["stage_blocks"], len(new["stage"]), sec(n["t_stage"]), sec(n["t_ld"]),
                sec(n["t_x"]), ", idle to X %.3f s" % sec(n["t_x"] - n["t_idle"]) if self.IDLE else ""),
                file=sys.stderr)
            return
        o = res["old"]
        print("ldboot %s: LD %d blocks (%d B), LD2 %d blocks at interleave %d, X %d blocks" % (
            self.__class__.__name__, new["stage_blocks"], len(new["stage"]), len(new["ld2_chain"]), self.il,
            self.BLOCKS), file=sys.stderr)
        print("ldboot %s two-stage: stage start to receiver (M-W, M-E) %.3f s, receiver to LD2 %.3f s (%.1f ms a block)" % (
            self.__class__.__name__, sec(n["t_rcv"] - n["t_stage"]), sec(n["t_ld"] - n["t_rcv"]),
            sec(n["t_ld"] - n["t_rcv"]) * 1000 / len(new["ld2_chain"])), file=sys.stderr)
        for tag, t in (("two-stage", n), ("one-stage", o)):
            print("ldboot %s %s: LOAD to stage %.3f s, to LD(2) %.3f s, to X running %.3f s" % (
                self.__class__.__name__, tag, sec(t["t_stage"]), sec(t["t_ld"]), sec(t["t_x"])), file=sys.stderr)
        print("ldboot %s: saved %.3f s (%.2fx)" % (self.__class__.__name__, sec(o["t_x"] - n["t_x"]),
                                                  o["t_x"] / n["t_x"]), file=sys.stderr)
        if "jiffy" not in os.environ.get("BREADBIN_VICE_ARGS", "").lower():
            self.assertLess(n["t_x"], o["t_x"])     # a JiffyDOS KERNAL loads LD fast itself: timed only


class LdBootNtsc(LdBoot):
    EXTRA = ("-ntsc",)
    HZ = 1022727.0


class LdBootDrean(LdBoot):
    """PAL-N (65 cycles a line, 312 lines, 1.023 MHz): NTSC's read timing, by the frame's cycle count."""
    EXTRA = ("-model", "drean")
    HZ = 1023440.0
    ONLY_NEW = True


class LdBootIdle(LdBoot):
    """RUN 5.3 s after the LOAD: the drive's motor is off, the first block waits for its spin-up."""
    IDLE = True
    ONLY_NEW = True


class LdBootBadCk(LdBoot):
    """The data's XOR is not CK: the KERNAL's LOAD of LD2, X loads as before."""
    FAULT = {"ck_xor": 1}
    FLAG = 1
    ONLY_NEW = True


class LdBootSig(LdBoot):
    """The drive's ROM at $D586 is not the expected one: the KERNAL's LOAD of LD2 before any M-W."""
    FAULT = {"sig": b"\xa9\x80\xd1"}
    FLAG = 1
    ONLY_NEW = True


class LdBootProbe(LdBoot):
    """Where a block's time goes: the stopwatch after a block's link byte (blk + 5: the drive's read is done)
    and at its end (b2), 8 blocks."""

    def test_vs_ld(self):
        r = self.ldboot.build(self.ldtool.test_file(self.BLOCKS), b"X", il=self.il)
        img = os.path.join(ROOT, "build", "ldb_probe.d64")
        with open(img, "wb") as f:
            f.write(r["d64"])
        lb = r["stage_labels"]
        m = Mon(img, self.EXTRA)
        try:
            m.cmd("break exec %04x" % lb["rcv"])
            self.step(m, 120, "the receiver")
            m.cmd("del")
            m.cmd("sw reset")
            m.cmd("break exec %04x" % (lb["blk"] + 5))
            m.cmd("break exec %04x" % lb["b2"])
            ts = []
            for _ in range(16):
                self.step(m, 30, "a block")
                ts.append(m.sw())
            ms = lambda c: c * 1000 / self.HZ  # noqa: E731
            print("ldboot probe: per block (254 bytes sent ms, the next read ms): %s" % " ".join(
                "%.1f/%.1f" % (ms(ts[i + 1] - ts[i]), ms(ts[i + 2] - ts[i + 1])) for i in range(0, 14, 2)),
                file=sys.stderr)
        finally:
            m.close()


class LdBootDrive(LdBoot):
    """The drive's job loop per read: the drive part posts the job (jq), the controller decides on a
    header it has read ($F423: $19 the header's sector), leaves with no job near ($F48A), the job returns
    (jd). Drive cycles (1 MHz), for a few blocks."""
    IL = 10
    EVENTS = 60

    def test_vs_ld(self):
        r = self.ldboot.build(self.ldtool.test_file(self.BLOCKS), b"X", il=self.il)
        img = os.path.join(ROOT, "build", "ldb_drive.d64")
        with open(img, "wb") as f:
            f.write(r["d64"])
        m = Mon(img, self.EXTRA)
        lb = r["stage_labels"]
        names = {lb["jq"]: "post", 0xf423: "hdr", 0xf48a: "none", lb["jd"]: "done"}
        try:
            m.cmd("break exec %04x" % r["stage_labels"]["rcv"])
            self.step(m, 120, "the receiver")
            m.cmd("del")
            m.cmd("device 8:")
            m.cmd("sw reset")
            for a in names:
                m.cmd("break exec %04x" % a)
            ev = []
            for _ in range(self.EVENTS):
                out = self.step(m, 30, "the drive")
                pc = int(PROMPT.search(out).group(1), 16)
                z = m.mem(0x0006, 2) + m.mem(0x0019, 1)
                ev.append("%s@%d(t%d s%d h%d)" % (names.get(pc, "%04x" % pc), m.sw() // 1000, z[0], z[1], z[2]))
            print("ldboot drive IL %d (ms): %s" % (self.il, " ".join(ev)), file=sys.stderr)
        finally:
            m.close()


class LdBootDrive4(LdBootDrive):
    IL = 4


class LdBootDrive12(LdBootDrive):
    IL = 12
    EVENTS = 100


# The interleave sweep (run.sh passes no environment through): LD2's blocks at 4 .. 15.
for _k in (4, 5, 6, 7, 8, 10, 11, 12, 14, 15):
    globals()["LdBootIl%d" % _k] = type("LdBootIl%d" % _k, (LdBoot,), {"IL": _k})


if __name__ == "__main__":
    unittest.main()
