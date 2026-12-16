#!/usr/bin/env python3
"""LP0 on the real machine: the IO benchmark (tests/iobench_vice.py) on the Ultimate, the physical 1541 as drive 9.

    make LAB=1 && tests/iobench_hw.py [--reps 2] [--no-stream]     hardware: takes the ultimate lock, puts the config back
    LAB=1 tools/ci/run.sh test-only T=tests.iobench_hw               the same flow under VICE (drive 9 a blank 1541): the dry run

Boot: drive A on bus 8 holds the LAB=1 image with the file set under /bench (iobench_vice.make_volume("boot")). The
Ultimate's reset undoes a software renumber (tools/hw/renum81.py in the loader repo), so after the reset and before the
load, with drive A off, BASIC tells the physical 1541 (device 8) `M-W $77 2 41 73`: it answers as 9 until the next
reset. Then drive A goes on and boots. Drive 9 gets formatted (c64fs) and given the file set by the OS (cp from /bench)
when its mount fails or the set is not there; the bench's media is ours. `cache off` first (the REU cache would serve
/bench's blocks). Per phase (none; then fast loaded first thing), each on a fresh boot, the five ops on /bench (cell `a`: the Ultimate's drive A) and on
/mnt (cell `1541`), --reps times, each typed as `zeros;OP;zeros` and left alone while it runs: no REST request for
--quiet seconds, then only once the debug stream shows the bus cold. Time: the cycle stamps of zeros' $D020 writes on
the debug stream, at the stream's own measured word rate (true time); the jiffy clock alongside, a cross-check only (it
loses ticks while bus code holds IRQs off). After each write /mnt/c is checked by size and BSD sum. The 1541's ROM is
read off the kernel's JiffyDOS probe (jif) after its reads. One line per op on stderr, `IOBENCH {json}` as in the VICE
bench (s, Bps, the counters); one JSON summary on stdout; exit 0 when every check held.
"""
import argparse
import json
import os
import re
import signal
import sys
import time
import unittest
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
from vicetest import Vice, command_end_row  # noqa: E402
from iobench_vice import BIG, NSMALL, IMAGE, big_data, labels, make_volume, word  # noqa: E402

OPS = [("null", "cat {d}/e"), ("walk", "ls -l {d}/d"), ("read", "cat {d}/big > /dev/null"),
       ("write", "cp {d}/big {d}/c;sync"), ("readback", "cat {d}/c > /dev/null")]
RENUM = 'open15,8,15,"m-w"+chr$(119)+chr$(0)+chr$(2)+chr$(41)+chr$(73):close15\n'   # 8 -> 9: $77 = 32+9, $78 = 64+9
BUSID = ("Drive A Settings", "Drive Bus ID")
SOFTIEC = ("SoftIEC Drive Settings", "IEC Drive")
SYSMODE = ("U64 Specific Settings", "System Mode")
REBOOT = 15
PHASES = ([], ["fast"])     # each on a fresh boot


def bsd_sum(b):
    s = 0
    for c in b:
        s = ((s >> 1) | (s & 1) << 15) + c & 0xFFFF
    return s


def cfg_path(item):
    return "/v1/configs/" + "/".join(urllib.parse.quote(p, safe="") for p in item)


def cfg_get(u, item):
    try:
        return u.call("GET", cfg_path(item))[item[0]][item[1]]["current"]
    except Exception:
        return None


def cfg_put(u, item, value):
    u.call("PUT", cfg_path(item) + "?value=" + urllib.parse.quote(str(value), safe=""))


def drives_on(u):
    out = {}
    for d in u.drives()["drives"]:
        for n, x in d.items():
            out[n] = bool(x.get("enabled"))
    return out


def hw_target(image, log):
    """UltimateTarget whose boot renumbers the physical 1541 to 9 between the reset and the load."""
    from ultimatetest import UltimateTarget, BUS_IDLE_KERNAL, BUS_IDLE_OWN

    class Bench9(UltimateTarget):
        def boot(self, image, persist=False):
            with open(image, "rb") as f:
                data = f.read()
            u = self.u
            self._bus_idle_values = BUS_IDLE_KERNAL
            try:
                u.call("PUT", "/v1/drives/a:off")
                u.resume()
                u.reset()
                self._pause(self.settle)
                self.wait_for("ready.", timeout=60)
                log("renumber: the 1541 (8) to 9")
                self.type(RENUM)
                self._pause(3)
                u.mount("a", data, type="d64", mode="unlinked", name=os.path.basename(image))
                u.call("PUT", "/v1/drives/a:on")
                self._pause(2)
                self.type('load"*",8,1\n')
                self.wait_ready_quiet(self.load_quiet)
                self.verify_loaded(data)
                self.type("run\n")
            finally:
                self._bus_idle_values = BUS_IDLE_OWN
    return Bench9(image)


class Run:
    def __init__(self, v, a, log, W=None, hw=False, mkW=None):
        self.v, self.a, self.log, self.W, self.hw = v, a, log, W, hw
        # mkW: a debug stream per cell. Held open for a whole bench (fw 1.2.1, 2026-12-15) the REST stopped
        # answering for over 30 s at the same step of every run (rep 1's first cell); without it, no stall.
        self.mkW, self.gaps, self.last_rate = mkW, 0, None
        self.k = labels(os.path.join(ROOT, "build", "kernel.lbl"))
        self.fast = None
        self.ok, self.rows, self.notes = True, [], []

    def note(self, what, good=True):
        self.ok = self.ok and good
        self.notes.append({"what": what[-300:], "ok": good})
        self.log(("" if good else "FAIL ") + what[-300:])

    def lines(self, pred, timeout):
        """The screen once pred holds: read only when the stream shows the bus cold (hardware), every --gap s."""
        v, t0 = self.v, time.monotonic()
        while True:
            if self.W:
                self.W.cold(ms=3000, tmo=max(5, timeout - (time.monotonic() - t0)))
            ls = v.screen_lines()
            if pred(ls):
                return ls
            if time.monotonic() - t0 > timeout:
                raise TimeoutError("%s" % ls)
            v._pause(self.a.gap if self.hw else 0.5)

    def cmd(self, c, timeout=600):
        """v.run, with screen reads only on a cold bus."""
        v = self.v
        v.type("clear\n")
        v._pause(1.0)
        v.type(c + "\n")
        v._pause(self.a.first if self.hw else 0.2)
        want, out = "$ " + c.strip(), []

        def done(ls):
            i = command_end_row(ls, want)
            if i is None:
                return False
            for j in range(i + 1, len(ls)):
                if v.PROMPT.match(ls[j]):
                    out[:] = ls[i + 1:j]
                    return True
            return False
        self.lines(done, timeout)
        return "\n".join(out)

    def timed(self, op, c, label):
        """(true s or None, jiffy s) for c, typed between two zeros on one line."""
        v, W = self.v, self.W
        line = "zeros;%s;zeros" % c
        v.type("clear\n")
        v._pause(1.0)
        self.log("%s: %s" % (label, c))
        v.type("echo %s\n" % label)
        v._pause(1.0)
        n0 = W.mark() if W else 0
        v.type(line + "\n")
        if self.hw:
            v._pause(self.a.quiet)

        def nums(ls):
            at = next((i for i in range(len(ls) - 1, -1, -1) if "$ zeros;" in ls[i]), None)
            return [] if at is None else [int(x) for x in ls[at + 1:] if re.fullmatch(r"\d+", x)][:2]
        n = nums(self.lines(lambda ls: len(nums(ls)) >= 2, 1800))
        jif = round(((n[1] - n[0]) & 0xFFFF) / 60.0, 3)
        true = None
        if W:
            W.wait(lambda: len(W.writes(0xD020, after=n0)) >= 2, 5)
            mk = [i for i, _ in W.writes(0xD020, after=n0)][:2]
            if len(mk) == 2:
                true = round((mk[1] - mk[0]) / self.rate(), 3)
        return true, jif

    def stop_w(self):
        W, self.W = self.W, None
        if W:
            if hasattr(W, "r0") and W.n > W.r0[0]:
                self.last_rate = self.rate(W)
            self.gaps += W.gaps
            W.stop()

    def rate(self, W=None):
        """Stream words (6510 cycles) a second, measured over the run so far."""
        W = W or self.W
        (n0, t0), (n1, t1) = W.r0, (W.n, W.pkt_t)
        return (n1 - n0) / (t1 - t0)

    def counters(self, drv):
        if self.W:
            self.W.cold(ms=500, tmo=60)
        v, k, c = self.v, self.k, {}
        if "io_nread" in k:
            c.update(kread=word(v, k["io_nread"]), kretry=word(v, k["io_nretry"]), kfail=word(v, k["io_nfail"]))
        if self.fast:
            base, lbl = self.fast
            c.update(carried=word(v, base + lbl["ft_ng"]), fell=v.mem(base + lbl["ft_nf"], base + lbl["ft_nf"])[0])
            c["state"] = "%02x" % v.mem(base + lbl["state"] + drv, base + lbl["state"] + drv)[0]
        if "io_jif" in k:
            c["jif"] = int(not v.mem(k["io_jif"], k["io_jif"])[0] & 0x80)
        return c

    def populate(self):
        r = self.cmd("mount 9 /mnt")
        have = self.cmd("ls -l /mnt") if r == "" else ""
        if r != "" or not re.search(r"\b%d big\b" % BIG, have):
            if r == "":
                self.cmd("umount /mnt")
            self.note("drive 9: mount %r; formatting" % r)
            v = self.v
            v.type("clear\nformat 9 c64fs bench\n")
            v._pause(2.0)
            self.lines(lambda ls: any("(y/n)" in x for x in ls), 120)
            v.type("y\n")
            v._pause(self.a.first if self.hw else 0.5)
            self.lines(lambda ls: any("done" in x for x in ls), 3600)
            r = self.cmd("mount 9 /mnt")
            if r != "":
                self.note("mount 9 after format: " + r, False)
                return False
            for c in ["cp /bench/big /mnt/big", "cp /bench/e /mnt/e", "mkdir /mnt/d"] + \
                     ["cp /bench/d/f%02d /mnt/d/f%02d" % (i, i) for i in range(NSMALL)]:
                r = self.cmd(c)
                if r != "":
                    self.note("%s: %s" % (c, r), False)
                    return False
        s = self.cmd("sum /mnt/big")
        good = s.split()[:1] == [str(bsd_sum(big_data()))]
        self.note("sum /mnt/big: " + s, good)
        r = self.cmd("umount /mnt")
        return good and r == ""

    def phase(self, mods):
        for m in mods:
            r = self.cmd("mod load /lib/km/" + m)
            self.note("mod load %s: %r" % (m, r), r == "")
            ls = self.cmd("mod ls")
            mm = re.search(r"\((%s)\): page (\d+)" % m, ls)
            if m == "fast" and mm:
                self.fast = (int(mm.group(2)) << 8, labels(os.path.join(ROOT, "build", "mod", "fast.lbl")))
        tag = "+".join(mods) or "-"
        for cell, d, drv in (("a", "/bench", 0), ("1541", "/mnt", 1)):
            if d == "/mnt":
                r = self.cmd("mount 9 /mnt")
                if r != "":
                    self.note("mount 9: " + r, False)
                    continue
            for rep in range(self.a.reps):
                self.cmd("rm %s/c" % d)
                for op, c in OPS:
                    c = c.format(d=d)
                    if self.mkW:
                        self.W = self.mkW()
                        self.W.cold(ms=500, tmo=60)
                        self.W.r0 = (self.W.n, self.W.pkt_t)
                    try:
                        c0 = self.counters(drv)
                        true, jif = self.timed(op, c, "%s %s %s r%d" % (cell, tag, op, rep))
                        c1 = self.counters(drv)
                    finally:
                        if self.mkW:
                            self.stop_w()
                    row = dict(drive=cell, mods=tag, kernel="jiffy" if "io_jif" in self.k else "std", op=op, rep=rep,
                               s=true, jif_s=jif)
                    row.update({x: c1[x] - c0[x] for x in c1 if isinstance(c1[x], int) and x != "jif"})
                    for x in ("state", "jif"):
                        if x in c1:
                            row[x] = c1[x]
                    t = true if true is not None else jif
                    if op == "read" and t:
                        row["Bps"] = round(BIG / t)
                    print("IOBENCH " + json.dumps(row), file=sys.stderr, flush=True)
                    self.rows.append(row)
                    if op == "write":
                        s = self.cmd("sum %s/c" % d)
                        good = s.split()[:1] == [str(bsd_sum(big_data()))]
                        self.note("%s %s r%d sum %s/c: %s" % (cell, tag, rep, d, s), good)
            if d == "/mnt":
                self.cmd("umount /mnt")

    def go(self, mods, first):
        """One phase on a fresh boot (the module installs as in the VICE bench, before any other IO)."""
        self.v.wait_shell()
        self.fast = None
        if self.W and not hasattr(self.W, "r0"):
            self.W.cold(ms=500, tmo=60)
            self.W.r0 = (self.W.n, self.W.pkt_t)
        r = self.cmd("cache off")
        self.note("cache off: %r" % r)
        if first and not self.populate():
            return False
        self.phase(mods)
        return True


def summary(rows):
    out = {}
    for r in rows:
        key = "%s/%s" % (r["drive"], r["mods"])
        out.setdefault(key, {}).setdefault(r["op"], []).append(r["s"] if r["s"] is not None else r["jif_s"])
    for key, ops in out.items():
        nl, rd = ops.get("null"), ops.get("read")
        if nl and rd:
            ops["net_Bps"] = [round(BIG / (b - a)) for a, b in zip(nl, rd) if b > a]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--quiet", type=float, default=15.0, help="s left alone after a timed command is typed")
    ap.add_argument("--first", type=float, default=4.0, help="s left alone after any other command")
    ap.add_argument("--gap", type=float, default=3.0, help="s between screen reads after that")
    ap.add_argument("--no-stream", action="store_true", help="time by the jiffy clock only")
    ap.add_argument("--vice", action="store_true", help="the dry run: VICE, drive 9 a blank 1541 image")
    ap.add_argument("--out", default=os.path.join(ROOT, "build", "iobench_hw"))
    a = ap.parse_args(argv)
    hw = not a.vice
    if hw and " ultimate=" not in " " + os.environ.get("BREADBIN_LOCK_HELD", ""):
        lock = os.path.join(ROOT, "tools", "with-lock")
        os.execv(lock, [lock, "-r", "ultimate", "--", sys.executable, os.path.abspath(__file__)]
                 + (argv if argv is not None else sys.argv[1:]))
    os.makedirs(a.out, exist_ok=True)
    img = make_volume("boot", a.out)
    logf = open(os.path.join(a.out, ("vice-" if a.vice else "hw-") + time.strftime("%Y%m%d-%H%M%S") + ".log"), "w")

    def log(msg):
        text = "%s %s" % (time.strftime("%H:%M:%S"), msg)
        print(text, file=sys.stderr, flush=True)
        logf.write(text + "\n")
        logf.flush()
    res = {"ok": False}
    if a.vice:
        blank = os.path.join(a.out, "vol9.d64")
        with open(blank, "wb") as f:
            f.write(bytes(174848))
        R = Run(None, a, log)
        for i, mods in enumerate(PHASES):
            with Vice(img, warp=True, extra=["-drive9type", "1541", "-9", blank]) as v:
                R.v = v
                if not R.go(mods, i == 0):
                    break
        res = {"ok": R.ok, "cells": summary(R.rows), "notes": [n for n in R.notes if not n["ok"]]}
        print(json.dumps(res))
        return 0 if R.ok else 1
    from ultimate import Ultimate
    u = Ultimate.from_env()
    u.resume()
    saved = {"drives": drives_on(u), "cfg": {i: cfg_get(u, i) for i in (BUSID, SOFTIEC)}}
    log("before: %s; System Mode %r" % (saved, cfg_get(u, SYSMODE)))
    old = {}
    R = None
    try:
        for s in (signal.SIGTERM, signal.SIGHUP):
            old[s] = signal.signal(s, lambda *_: (_ for _ in ()).throw(SystemExit(2)))
        reboot = False
        if saved["cfg"][SOFTIEC] not in (None, "Disabled"):
            cfg_put(u, SOFTIEC, "Disabled")
            reboot = True
        if str(saved["cfg"][BUSID]) != "8":
            cfg_put(u, BUSID, 8)
            reboot = True
        if reboot:
            log("config changed (software IEC off, drive A on 8): reboot")
            u.reboot()
            time.sleep(REBOOT)
        if drives_on(u).get("b"):
            u.call("PUT", "/v1/drives/b:off")
        mkW = None
        if not a.no_stream:
            from debugstream import Watch

            def mkW():
                return Watch(u, watch=(0xD020,)).start()
        R = Run(None, a, log, hw=True, mkW=mkW)
        try:
            for i, mods in enumerate(PHASES):
                with hw_target(img, log) as v:
                    R.v = v
                    if not R.go(mods, i == 0):
                        break
        except Exception as e:     # keep what was measured
            R.note("stopped: %r" % e, False)
        R.stop_w()
        res = {"ok": R.ok, "rate": round(R.last_rate) if R.last_rate else None, "cells": summary(R.rows),
               "notes": [n for n in R.notes if not n["ok"]]}
    finally:
        try:
            if R:
                R.stop_w()
                res["stream_gaps"] = R.gaps
        except Exception as e:
            log("stream stop: %r" % e)
        for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            signal.signal(s, signal.SIG_IGN)
        bad = []
        try:
            changed = False
            for item, val in saved["cfg"].items():
                if val is not None and str(cfg_get(u, item)) != str(val):
                    cfg_put(u, item, val)
                    changed = True
            if changed:
                u.reboot()
                time.sleep(REBOOT)
            now = drives_on(u)
            for n, on in saved["drives"].items():
                if n in ("a", "b") and now.get(n) != on:
                    u.call("PUT", "/v1/drives/%s:%s" % (n, "on" if on else "off"))
            bad = ["%s/%s" % i for i, val in saved["cfg"].items() if val is not None and str(cfg_get(u, i)) != str(val)]
        except Exception as e:
            bad.append(repr(e))
        log("config NOT restored: %s" % bad if bad else "config and drives restored")
        res["restored"] = not bad
    print(json.dumps(res))
    return 0 if res.get("ok") and res.get("restored") else 1


class HWDry(unittest.TestCase):
    """The hardware flow under VICE (no test_ prefix on the module: not in the shards)."""
    def test_dry(self):
        self.assertEqual(main(["--vice", "--reps", "1"]), 0)


if __name__ == "__main__":
    sys.exit(main())
