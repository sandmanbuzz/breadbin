"""The OS IO benchmark (LP0, docs/design/transition-0.2.md section 4; numbers in docs/design/io-bench.md).

One cell per run (no test_ prefix: not in the shards; tools/iobench.py runs the whole table):

    LAB=1 BREADBIN_IOBENCH="drive=1581 mods=d81,fast2" tools/ci/run.sh test-only T="tests.iobench_vice"
    LAB=1 tools/ci/run.sh JIFFY=0 test-only T="tests.iobench_vice"      (the standard-IEC kernel)

The volume under test is on drive 9 (type 1541, 1571 or 1581), mounted at /mnt; drive 8 is the boot disk. With
drive=boot the file set is in /bench on the boot disk itself (a 1541 on drive 8, nothing on drive 9). The
fixed file set (built on the host): /big (8,192 bytes, a fixed pseudo-random stream), /e (empty), /d holding 16
files of 200 bytes. Operations, in this order (cold after the mount; the kernel's six block buffers are the only
cache, no REU):
  null      cat /mnt/e                      exec and open only (the programs load from drive 8)
  walk      ls -l /mnt/d                    directory walk, a stat per entry
  read      cat /mnt/big > /dev/null        sequential read
  write     cp /mnt/big /mnt/c;sync         read plus write, flushed
  readback  cat /mnt/c > /dev/null          read of what was written
Time is emulated: the monitor's stopwatch from RETURN to the command's last process exit (a breakpoint on the
kernel's proc_exit), so warp does not change it. Counters per operation: the kernel's block reads, retries and
failures (IOSTAT), the JiffyDOS probe's answer of the last session (jif), and each loaded fast module's blocks
carried and fallen back. /mnt/c is compared with /big on the host (bad=0 or the test fails).
One line per operation on stderr: `IOBENCH {json}`.
"""
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from vicetest import Vice, command_end_row  # noqa: E402
import mkimage  # noqa: E402

IMAGE = os.path.join(ROOT, "build", "breadbin.d64")
PAL_HZ = 985248
CFG = dict(kv.split("=", 1) for kv in os.environ.get("BREADBIN_IOBENCH", "").split())
DRIVE = CFG.get("drive", "1541")
BOOT = DRIVE == "boot"
D = "/bench" if BOOT else "/mnt"
MODS = [m for m in CFG.get("mods", "d81" if DRIVE == "1581" else "").split(",") if m]
WARP = CFG.get("warp", "1") == "1"
OPS = [("null", f"cat {D}/e", 1),
       ("walk", f"ls -l {D}/d", 1),
       ("read", f"cat {D}/big > /dev/null", 1),
       ("write", f"cp {D}/big {D}/c;sync", 2),
       ("readback", f"cat {D}/c > /dev/null", 1)]
BIG = 8192
NSMALL = 16


def big_data():
    x, out = 0x2545F491, bytearray()
    while len(out) < BIG:            # xorshift32: fixed, incompressible, no runs
        x ^= (x << 13) & 0xFFFFFFFF
        x ^= x >> 17
        x ^= (x << 5) & 0xFFFFFFFF
        out.append(x & 0xFF)
    return bytes(out)


def make_volume(kind, work):
    root = os.path.join(work, "root")
    shutil.rmtree(root, ignore_errors=True)
    os.makedirs(os.path.join(root, "d"))
    with open(os.path.join(root, "big"), "wb") as f:
        f.write(big_data())
    open(os.path.join(root, "e"), "wb").close()
    for i in range(NSMALL):
        with open(os.path.join(root, "d", f"f{i:02d}"), "wb") as f:
            f.write(bytes((i + j) & 0xFF for j in range(200)))
    if kind == "boot":               # the boot disk, the set under /bench
        out = os.path.join(work, "boot.d64")
        img = mkimage.load(IMAGE)
        fs = mkimage.FS(img)
        fs.add_tree(root, fs.mkdir(mkimage.ROOT_INO, b"bench"))
        with open(out, "wb") as f:
            f.write(img.data)
    elif kind == "1581":
        out = os.path.join(work, "vol.d81")
        mkimage.build_d81(out, root)
    else:                            # a 1541-format volume (a 1571 reads it in its 1541 mode)
        out = os.path.join(work, "vol.d64")
        boot = os.path.join(work, "boot.prg")
        with open(boot, "wb") as f:
            f.write(b"\x01\x08\x00\x00")
        mkimage.build(out, boot, root, [])
    return out


def drive_rom():
    """jiffy when the ROM VICE is given for drive 9's type is a JiffyDOS image (BREADBIN_CI_JIFFY), else stock."""
    a = shlex.split(os.environ.get("BREADBIN_VICE_ARGS", ""))
    for i, x in enumerate(a[:-1]):
        if x == "-dos" + ("1541" if BOOT else DRIVE):
            return "jiffy" if "jiffy" in a[i + 1].lower() else os.path.basename(a[i + 1])
    return "stock"


def labels(path):
    with open(path) as f:
        return {m.group(2): int(m.group(1), 16)
                for m in (re.match(r"al ([0-9A-F]{6}) \.(\S+)", ln) for ln in f) if m}


def word(v, a):
    b = v.mem(a, a + 1)
    return b[0] | b[1] << 8


class Bench:
    def __init__(self, v):
        self.v = v
        self.k = labels(os.path.join(ROOT, "build", "kernel.lbl"))
        self.mods = {}

    def find_mods(self):
        ls = self.v.run("mod ls")
        for name in MODS:
            m = re.search(r"\((%s)\): page (\d+)" % re.escape(name), ls)
            if m and name in ("fast", "fast2"):
                self.mods[name] = (int(m.group(2)) << 8, labels(os.path.join(ROOT, "build", "mod", name + ".lbl")))

    def counters(self):
        v, k = self.v, self.k
        c = {}
        if "io_nread" in k:
            c.update(kread=word(v, k["io_nread"]), kretry=word(v, k["io_nretry"]), kfail=word(v, k["io_nfail"]))
        for name, (base, lbl) in self.mods.items():
            if name == "fast":
                c.update(carried=word(v, base + lbl["ft_ng"]), fell=v.mem(base + lbl["ft_nf"], base + lbl["ft_nf"])[0])
            else:
                c.update(carried=word(v, base + lbl["f2_ng"]), fell=word(v, base + lbl["f2_nf"]))
        return c

    def wait_break(self, timeout):
        """Block until the monitor reports a stop (the breakpoint), with the emulator halted."""
        v, buf = self.v, ""
        deadline = time.time() + timeout
        while not v._MON_PROMPT.search(buf):
            left = deadline - time.time()
            if left <= 0:
                raise TimeoutError("no proc_exit within %ds:\n%s" % (timeout, v.screen()))
            v.sock.settimeout(min(left, 5))
            try:
                d = v.sock.recv(65536)
            except socket.timeout:
                continue
            buf += d.decode(errors="replace")
        v._running = False
        return buf

    def timed(self, cmd, exits, timeout=1200):
        v = self.v
        v.type("clear\n")
        v._wait(lambda ls: v.PROMPT.match(ls[0]) is not None and not any(ls[1:]), 30, what="clear")
        v.type(cmd)
        v._wait(lambda ls: command_end_row(ls, "$ " + cmd) is not None, 30, what="echo of " + cmd)
        v._cmd("break exec %04x" % self.k["proc_exit"])
        v._cmd("sw reset")
        v._cmd("keybuf \\x0d")
        v._cmd("x")
        for i in range(exits):
            self.wait_break(timeout)
            cyc = int(re.search(r"Stopwatch:\s*(\d+)", v._cmd("sw")).group(1))
            if i + 1 < exits:
                v._cmd("x")
        v._cmd("del")
        v._cmd("x")
        out = []

        def done(lines):
            idx = command_end_row(lines, "$ " + cmd)
            if idx is None:
                return False
            for j in range(idx + 1, len(lines)):
                if v.PROMPT.match(lines[j]):
                    out[:] = lines[idx + 1:j]
                    return True
            return False
        v._wait(done, 120, what=cmd)
        return cyc, "\n".join(out)


class IOBench(unittest.TestCase):
    def test_bench(self):
        work = os.path.join(ROOT, "build", "iobench")
        os.makedirs(work, exist_ok=True)
        vol = make_volume(DRIVE, work)
        img = vol if BOOT else shutil.copy(IMAGE, os.path.join(work, "boot.d64"))
        rom = drive_rom()
        b = None
        with Vice(img, warp=WARP, extra=[] if BOOT else ["-drive9type", DRIVE, "-9", vol]) as v:
            v.wait_shell()
            b = Bench(v)
            for m in MODS:
                self.assertEqual(v.run("mod load /lib/km/" + m), "", m)
            if not BOOT:
                self.assertEqual(v.run("mount 9 /mnt"), "")
            b.find_mods()
            cell = dict(drive=DRIVE, rom=rom, kernel="jiffy" if "io_jif" in b.k else "std",
                        mods="+".join(m for m in MODS if m != "d81") or "-", warp=int(WARP))
            for name, cmd, exits in OPS:
                c0 = b.counters()
                cyc, out = b.timed(cmd, exits)
                c1 = b.counters()
                row = dict(cell, op=name, s=round(cyc / PAL_HZ, 3))
                row.update({key: c1[key] - c0[key] for key in c1})
                for name_, (base, lbl) in b.mods.items():     # the module's per-drive state after the op (drive 8: [0], 9: [1])
                    row["state"] = "%02x" % v.mem(base + lbl["state"] + (0 if BOOT else 1), base + lbl["state"] + (0 if BOOT else 1))[0]
                if "io_jif" in b.k:
                    row["jif"] = int(not v.mem(b.k["io_jif"], b.k["io_jif"])[0] & 0x80)
                if name == "read":
                    row["Bps"] = round(BIG / row["s"])
                print("IOBENCH " + json.dumps(row), file=sys.stderr, flush=True)
                self.assertNotIn("rror", out, cmd)
                if name == "walk":
                    self.assertEqual(len([ln for ln in out.splitlines() if ln.strip()]), NSMALL, out)
            if not BOOT:
                self.assertEqual(v.run("umount /mnt"), "")
        fs = mkimage.FS(mkimage.load(vol))
        got = fs.read_file(fs.lookup(("/bench" if BOOT else "") + "/c"))
        bad = sum(1 for x, y in zip(got, big_data()) if x != y) + abs(len(got) - BIG)
        print("IOBENCH " + json.dumps(dict(cell, op="verify", bad=bad)), file=sys.stderr, flush=True)
        self.assertEqual(bad, 0)


class OpProf(unittest.TestCase):
    """LP5: where one operation's time goes (tools/vprof.py, at real speed), cold after the mount as in the bench.
    BREADBIN_IOBENCH as above, plus op=NAME (default null); BREADBIN_FAST_POINTS overrides the points (the
    defaults: every block request with its device and block in A/X/Y, the bus reads, exec, name lookups,
    inode reads, process exits). One line on stderr: `OPPROF {json}`.

        LAB=1 BREADBIN_VPROF_SEQ=1 BREADBIN_VPROF_REGS=1 tools/ci/run.sh test-only T="tests.iobench_vice.OpProf"
    """
    def test_prof(self):
        from vprof import profile
        work = os.path.join(ROOT, "build", "iobench")
        os.makedirs(work, exist_ok=True)
        vol = make_volume(DRIVE, work)
        img = vol if BOOT else shutil.copy(IMAGE, os.path.join(work, "boot.d64"))
        cmd = {n: c for n, c, _ in OPS}[CFG.get("op", "null")]
        pts = os.environ.get("BREADBIN_FAST_POINTS", "bread iec_read sys_spawn cx_load namei iget proc_exit").split()
        setup = ["mod load /lib/km/" + m for m in MODS] + ([] if BOOT else ["mount 9 /mnt"])
        r = profile(img, cmd, pts, anchor=None, setup=setup, extra=[] if BOOT else ["-drive9type", DRIVE, "-9", vol])
        print("OPPROF " + json.dumps(r), file=sys.stderr, flush=True)
        self.assertGreater(r["events"], 0)


if __name__ == "__main__":
    unittest.main()
