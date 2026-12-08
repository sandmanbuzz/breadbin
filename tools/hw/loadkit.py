#!/usr/bin/env python3
"""The hardware test of the resident LOAD hook (experiments/gcr; docs/design/fast2.md, "Hardware test kit").

    python3 tools/hw/loadkit.py build                       # build/loadkit/: kit.d64, kit.prg
    python3 tools/hw/loadkit.py run --dry-run               # the whole flow against tools/fake_ultimate.py
    python3 tools/hw/loadkit.py run --write-disk [--soak N] # hardware: write the disk, then test
    python3 tools/hw/loadkit.py run [--soak N]              # hardware: the disk already holds kit.d64

kit.d64 (H, the hook, and X, a 177-block DTB-shaped file) goes on the physical 1541. kit.prg (hwkit.s) is
started by DMA (runners:run_prg) and drives itself; after run_prg this script sends NOTHING until a fixed wait
has passed (a REST memory read halts the 6510 and breaks an IEC transfer), then reads the results once.
`read` reads them again, changing nothing (only when the screen shows the run is over).
A real run takes tools/with-lock -r ultimate itself, turns the emulated drives and the software IEC off (the
hook needs drive 8 alone on the bus) and puts them back. It refuses a machine that is not on the JiffyDOS
KERNAL at 1 MHz or has another device enabled. It needs BREADBIN_ULTIMATE (or .breadbin-local.env).
--dry-run only ever talks to the fake server it starts itself.
Exit: 0 every step passed; 1 a step failed; 2 no complete result or the harness failed."""
import argparse
import datetime
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
LAB = os.path.join(ROOT, "experiments", "gcr")
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, LAB)

import ultimate  # noqa: E402

RES = 0x1000
RESN = 0x0F00                       # to $1EFF
BASE = 0x2000
FLEN = 0xCF9C - BASE                # DTB 1.1's shape: 44,956 bytes, 177 blocks
SEED = 0x0918
NFIX = 8
MAXSOAK = 100
KINDS = {1: "COLD", 2: "WARM", 3: "ROM", 4: "AFTROM", 5: "MISSING", 6: "AFTMISS", 7: "SOAK", 8: "CONTROL"}
FIXED = [(1, 1), (2, 0), (2, 1), (3, 1), (4, 0), (4, 1), (5, 1), (6, 0)]   # (kind, SA), as hwkit.s
BITS = {1: "kernal result", 2: "file bytes", 4: "bytes outside the file", 8: "path (fallback)",
        16: "error channel", 32: "block count"}
REASONS = {0: "fast path", 1: "KERNAL call, error channel or ID", 2: "no up from boot.s", 3: "no session",
           4: "a track", 5: "the DOS did not come back", 6: "directory (no such file)", 7: "load address or size",
           8: "the chain", 9: "RUN/STOP", 10: "disk ID", 11: "another device on the bus", 0xEE: "hook not run"}
INSTALL = {0: "ok", 1: "the ROM's LOAD of H failed", 2: "H's bytes differ from this build (stale or bad disk)",
           3: "ILOAD not hooked"}
SOFTIEC = ("SoftIEC Drive Settings", "IEC Drive")
BUSID = ("Drive A Settings", "Drive Bus ID")
KERNALROM = ("C64 and Cartridge Settings", "Kernal ROM")
SYSMODE = ("U64 Specific Settings", "System Mode")
CPUSPEED = ("U64 Specific Settings", "CPU Speed")
REBOOT = 15


class Refused(Exception):
    pass


def pattern(n, seed=SEED):
    """hwkit.s's generator (xorshift16, period 65535: no two 254-byte blocks of the file are alike)."""
    lo, hi, out = seed & 255, seed >> 8, bytearray()
    for _ in range(n):
        c = lo & 1
        a = (lo >> 1 | (hi & 1) << 7) ^ hi
        hi = a
        a = (a >> 1 | c << 7) ^ lo
        lo = a
        hi ^= a
        out.append(hi)
    return bytes(out)


def test_file():
    return bytes([BASE & 255, BASE >> 8]) + pattern(FLEN)


def fletcher(data):
    s1 = s2 = 0
    for b in data:
        s1 = (s1 + b) & 255
        s2 = (s2 + s1) & 255
    return s1, s2


def build(soak=0, out=None, badid=False):
    """-> {d64, prg, soak, runid, nblk, chain, sha256, paths}. runid is new on each call (in the PRG only:
    the disk is the same each time). badid: the forced fallback (VICE test only)."""
    import ldtool
    if not 0 <= soak <= MAXSOAK:
        raise SystemExit("loadkit: --soak is 0 to %d" % MAXSOAK)
    h = ldtool.build(test_file(), b"X", hook=True, ldname=b"H", k=10, badid=badid)
    lb, body = h["labels"], h["prg"][2:]
    s1, s2 = fletcher(body)
    runid = int.from_bytes(os.urandom(2), "little")
    with tempfile.TemporaryDirectory() as tmp:
        with open(os.path.join(tmp, "hwcfg.inc"), "w") as f:
            for k, v in (("RUNID", runid), ("SOAK", soak), ("FLEN", FLEN), ("NBLK", h["nblk"]), ("SEED", SEED),
                         ("HEND", 0x0801 + len(body)), ("HSUM1", s1), ("HSUM2", s2), ("RST", lb["rst"]),
                         ("NACC", lb["nacc"]), ("NCMD", lb["ncmd"]), ("NREJ", lb["nrej"]), ("NRES", lb["nres"]),
                         ("HRS", lb["hrs"]),
                         ("ORIG", lb["orig"])):
                f.write("%s = %d\n" % (k, v))
        with open(os.path.join(tmp, "kit.cfg"), "w") as f:
            f.write("MEMORY { M: start=$0000, size=$10000, file=%O; }\nSEGMENTS { CODE: load=M, type=rw; }\n")
        obj, bin_ = os.path.join(tmp, "kit.o"), os.path.join(tmp, "kit.bin")
        subprocess.run(["ca65", "-I", tmp, os.path.join(LAB, "hwkit.s"), "-o", obj], check=True)
        subprocess.run(["ld65", "-C", os.path.join(tmp, "kit.cfg"), obj, "-o", bin_], check=True)
        with open(bin_, "rb") as f:
            prg = f.read()
    kit = {"d64": h["d64"], "prg": prg, "soak": soak, "runid": runid, "nblk": h["nblk"], "chain": h["chain"],
           "sha256": hashlib.sha256(h["d64"]).hexdigest()}
    if out:
        os.makedirs(out, exist_ok=True)
        kit["paths"] = {}
        for k, name in (("d64", "kit.d64"), ("prg", "kit.prg")):
            kit["paths"][k] = os.path.join(out, name)
            with open(kit["paths"][k], "wb") as f:
                f.write(kit[k])
    return kit


def resident_steps(soak):
    """The step numbers (from 1) that must find the drive side resident (hwkit.s: the LOAD after a quiet one)."""
    return [2] + [NFIX + i + 1 for i in range(1, soak, 2)]


def bcd(b):
    return (b >> 4) * 10 + (b & 15)


def parse(block, soak=None, runid=None):
    """The RESN bytes at RES -> the run. complete: the program finished. passed: this function's own judgement
    (every expected step done with no verdict bit), not just the C64's 'P'. soak, runid: what this run asked
    for; RAM survives a reset, so a header that is not this run's is no result."""
    no = {"complete": False, "passed": False, "steps": []}
    if block[:4] != b"HWK1":
        return dict(no, error="no kit header at $1000 (the kit did not start, or is still installing H)")
    got = block[12] | block[13] << 8
    if (runid is not None and got != runid) or (soak is not None and block[10] != soak):
        return dict(no, error="the results at $1000 are an older run's: this kit never got that far")
    video, soak = block[7], block[10]
    hz = 985248 if video == 1 else 1022727
    r = {"runid": got, "complete": block[4] == 0x0D, "video": "PAL" if video == 1 else "NTSC", "soak": soak,
         "install": INSTALL.get(block[8], "code %d" % block[8]), "install_kernal_error": block[9],
         "failed_steps": block[6], "steps": []}
    for i in range(block[5]):
        c = block[32 + 32 * i:64 + 32 * i]
        cyc = int.from_bytes(c[20:24], "little")
        tod = bcd(c[26] & 0x7F) * 60 + bcd(c[25] & 0x7F) + (c[24] & 15) / 10
        s = {"n": i + 1, "step": KINDS.get(c[0], "?%d" % c[0]), "sa": c[1], "done": c[2] == 2,
             "failed": [v for b, v in BITS.items() if c[3] & b], "carry": c[4], "a": c[5],
             "end": "$%04x" % (c[6] | c[7] << 8), "st": c[8], "reason": c[9],
             "reason_text": REASONS.get(c[9], "?"), "blocks": c[10], "commands": c[11], "rejects": c[12],
             "rescued": c[13], "errch": c[14:16].decode("latin1").strip("\0"),
             "errch2": c[16:18].decode("latin1").strip("\0"), "bad_at": "$%04x" % (c[18] | c[19] << 8),
             "cycles": cyc, "seconds": round(cyc / hz, 3), "at_s": tod, "kind": c[0], "resident": c[30]}
        if s["done"] and c[0] != 5 and cyc:
            s["bytes_per_s"] = int(FLEN / (cyc / hz))
        r["steps"].append(s)
    want = FIXED + [(7, 1 - i % 2) for i in range(soak)]
    got = [(s["kind"], s["sa"]) for s in r["steps"]]
    r["passed"] = (r["complete"] and block[8] == 0 and block[11] == ord("P") and got == want
                   and all(s["done"] and not s["failed"] for s in r["steps"])
                   and [s["n"] for s in r["steps"] if s["resident"]] == resident_steps(soak))
    return r


def step_line(s, t0):
    wall = ("+%.0f s" % s["at_s"] if t0 is None
            else datetime.datetime.fromtimestamp(t0 + s["at_s"]).strftime("%H:%M:%S"))
    verdict = "not finished" if not s["done"] else ("FAIL: " + ", ".join(s["failed"]) if s["failed"] else "ok")
    if s["resident"]:
        verdict += " (resident)"
    return "began %s %3d %-8s SA%d %7.3f s %6s B/s reason %d (%s) error %s%s blocks %d rej %d res %d  %s%s" % (
        wall, s["n"], s["step"], s["sa"], s["seconds"], s.get("bytes_per_s", "-"), s["reason"], s["reason_text"],
        s["errch"], "/" + s["errch2"] if s["errch2"] else "", s["blocks"], s["rejects"], s["rescued"], verdict,
        " (first bad byte %s)" % s["bad_at"] if s["bad_at"] != "$0000" else "")


def screen_text(codes):
    def ch(c):
        c &= 0x7F
        return chr(c + 64) if 1 <= c <= 26 else chr(c) if 32 <= c < 64 else " "
    return "\n".join("".join(ch(c) for c in codes[r * 40:r * 40 + 40]).rstrip() for r in range(25))


# ---- the machine's configuration ----
def cfg_path(item):
    return "/v1/configs/" + "/".join(urllib.parse.quote(p, safe="") for p in item)


def cfg_get(u, item):
    try:
        return u.call("GET", cfg_path(item))[item[0]][item[1]]["current"]
    except (ultimate.UltimateError, KeyError, TypeError):
        return None


def cfg_put(u, item, value):
    u.call("PUT", cfg_path(item) + "?value=" + urllib.parse.quote(str(value), safe=""))


def drives(u):
    out = {}
    for d in u.drives()["drives"]:
        out.update(d)
    return out


def snapshot(u):
    return {"drives": {n: bool(d.get("enabled")) for n, d in drives(u).items()},
            "config": {i: cfg_get(u, i) for i in (KERNALROM, SOFTIEC, BUSID)}}


def is_softiec(name):
    return "softiec" in name.lower() or "iec drive" in name.lower()


def check_machine(u):
    """What voids a run and is not ours to change: refuse, do not warn."""
    why = ["cannot read %s / %s, so it could not be put back" % i
           for i in (KERNALROM, SOFTIEC, BUSID) if cfg_get(u, i) is None]
    kernal = cfg_get(u, KERNALROM)
    if kernal is not None and "jiffy" not in kernal.lower():
        why.append("the KERNAL ROM is %r, not JiffyDOS" % kernal)
    speed = cfg_get(u, CPUSPEED)
    if speed is not None and str(speed).strip() != "1":
        why.append("CPU Speed is %r: set it to 1 MHz" % speed)
    other = [n for n, d in drives(u).items() if d.get("enabled") and n not in ("a", "b") and not is_softiec(n)]
    if other:
        why.append("also enabled on the Ultimate, may answer on the bus: %s" % ", ".join(other))
    if why:
        raise Refused("; ".join(why))


def quiet_bus(u, log, sleep):
    """Everything the Ultimate itself puts on the serial bus: off, and checked. The software IEC setting takes
    a reboot (as in the other tools/hw scripts), which may turn a drive on again: the drives after it."""
    v = cfg_get(u, SOFTIEC)
    if v != "Disabled":
        cfg_put(u, SOFTIEC, "Disabled")
        log("software IEC drive: %s -> Disabled; reboot" % v)
        u.reboot()
        sleep(REBOOT)
    for n, d in drives(u).items():
        if n in ("a", "b") and d.get("enabled"):
            u.call("PUT", "/v1/drives/%s:off" % n)
            log("emulated drive %s off" % n.upper())
    on = [n for n, d in drives(u).items() if d.get("enabled")]
    if on or cfg_get(u, SOFTIEC) != "Disabled":
        raise Refused("still on the Ultimate's side of the bus: drives %s, software IEC %s" % (on, cfg_get(u, SOFTIEC)))


SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


def restore(u, saved, log, sleep):
    """Put back what snapshot() saw, only where it differs now, and check it. Never raises, and no signal stops
    it: report and go on."""
    old = [signal.signal(s, signal.SIG_IGN) for s in SIGNALS]
    bad, changed = [], []
    try:
        for item, v in saved["config"].items():
            try:
                if v is not None and cfg_get(u, item) != v:
                    changed.append((item, v))
                    cfg_put(u, item, v)
            except ultimate.UltimateError as e:
                bad.append("%s / %s: %s" % (item + (e,)))
        try:
            if changed:
                u.reboot()
                sleep(REBOOT)
            now = drives(u)
            for n, on in saved["drives"].items():
                if n in ("a", "b") and bool(now.get(n, {}).get("enabled")) != on:
                    u.call("PUT", "/v1/drives/%s:%s" % (n, "on" if on else "off"))
        except ultimate.UltimateError as e:
            bad.append("reboot or drives: %s" % e)
        bad += ["%s / %s is not %s" % (i + (v,)) for i, v in changed if cfg_get(u, i) != v]
    finally:
        for s, h in zip(SIGNALS, old):
            signal.signal(s, h)
    log("config NOT restored: " + "; ".join(bad) if bad else "drives and config restored")
    return not bad


def write_disk(kit, log, script=None):
    """write-physical.sh, left to finish: a kill would skip its restore and orphan the nibbler. It runs in its
    own session (the terminal's Ctrl-C does not reach it); our signals wait until it is done."""
    log("writing kit.d64 to the physical 1541 (tools/hw/write-physical.sh; the disk is overwritten)")
    env = dict(os.environ, IMAGE_SHA=kit["sha256"])
    got = []

    def later(signum, frame):
        got.append(signum)
        log("interrupted: first the disk write and its restore finish")
    old = [signal.signal(s, later) for s in SIGNALS]
    try:
        rc = subprocess.Popen([script or os.path.join(HERE, "write-physical.sh"),
                               os.path.abspath(kit["paths"]["d64"])], env=env, start_new_session=True).wait()
    finally:
        for s, h in zip(SIGNALS, old):
            signal.signal(s, h)
    if got:
        raise SystemExit(2)
    if rc:
        raise Refused("write-physical.sh exited %d: the disk is not to be trusted" % rc)


def read_results(u, log, sleep):
    for left in (2, 1, 0):
        try:
            return u.readmem(RES, RESN), u.readmem(0x0400, 1000)
        except (ultimate.UltimateError, OSError) as e:
            log("read failed: %s" % e)
            if not left:
                raise
            sleep(20)


def report(block, screen, t0, log, soak=None, runid=None):
    """-> (exit code, parsed). t0: when the kit started, or None (`read`)."""
    res = parse(block, soak, runid)
    log("screen:\n" + screen_text(screen))
    if res.get("error"):
        log("NO RESULT: " + res["error"])
        return 2, res
    log("run id %d, video %s, install: %s%s" % (res["runid"], res["video"], res["install"], ""
        if not res["install_kernal_error"] else " (KERNAL error %d)" % res["install_kernal_error"]))
    for s in res["steps"]:
        log(step_line(s, t0))
    if not res["complete"]:
        log("INCOMPLETE: hung, or the wait was too short. This read halted the CPU, so what the C64 does from "
            "now on is no evidence.")
        return 2, res
    log("PASS" if res["passed"] else "FAIL: %d failed steps" % res["failed_steps"])
    return 0 if res["passed"] else 1, res


def run(u, kit, wait, log, writer=None, sleep=time.sleep, clock=time.time):
    """The hardware flow against client u. -> (exit code, parsed results or None)."""
    log("machine: %s" % {k: v for k, v in u.info().items() if k in ("product", "firmware_version")})
    u.resume()                       # a run that died while paused leaves the machine paused; reset keeps it
    saved = snapshot(u)
    log("before: drives %s, software IEC %s, drive A bus %s, KERNAL %s" % (
        saved["drives"], saved["config"][SOFTIEC], saved["config"][BUSID], saved["config"][KERNALROM]))
    log(", ".join("%s %r" % (i[1], cfg_get(u, i)) for i in (SYSMODE, CPUSPEED)))
    check_machine(u)                 # before the disk is written
    res, code, restored = None, 2, False
    try:
        if writer:
            writer(kit, log)
            check_machine(u)         # the writer swaps the KERNAL
        quiet_bus(u, log, sleep)
        sleep(3)
        u.run_prg(kit["prg"])
        t0 = clock()
        log("kit started (run id %d, %d fixed steps, soak %d). NO contact for %d s: leave the machine and this "
            "command alone; results at about %s" % (kit["runid"], NFIX, kit["soak"], wait,
                                                    datetime.datetime.fromtimestamp(t0 + wait).strftime("%H:%M:%S")))
        sleep(wait)
        block, screen = read_results(u, log, sleep)        # the one read; the CPU halts here
        code, res = report(block, screen, t0, log, kit["soak"], kit["runid"])
    finally:
        restored = restore(u, saved, log, sleep)
    return code if restored else 2, res


def fake_block(soak, failed=(), runid=0):
    """A finished run's bytes for --dry-run (the layout is proven against the real program by the VICE test,
    experiments/gcr/test_hwkit.py, which parses the C64's own records)."""
    steps = FIXED + [(7, 1 - i % 2) for i in range(soak)]
    b = bytearray(RESN)
    b[:12] = b"HWK1" + bytes([0x0D, len(steps), len(failed), 1, 0, 0, soak, ord("F" if failed else "P")])
    b[12:14] = runid.to_bytes(2, "little")
    for i, (k, sa) in enumerate(steps):
        c = bytearray(32)
        c[0:4] = bytes([k, sa, 2, 8 if i + 1 in failed else 0])
        c[9] = 10 if i + 1 in failed else {3: 0xEE, 5: 6}.get(k, 0)
        c[14:16] = b"62" if k == 5 else b"00"
        c[10] = 177
        c[30] = int(i + 1 in resident_steps(soak))
        c[20:24] = (9_100_000).to_bytes(4, "little")
        c[25] = (i % 6) << 4
        b[32 + 32 * i:64 + 32 * i] = c
    return bytes(b)


def fake_server(kit, failed=()):
    import fake_ultimate
    f = fake_ultimate.FakeUltimate()
    f.configs = {SOFTIEC: "UCI Only", BUSID: "9", KERNALROM: "JiffyDOS-C64.bin"}

    def on_readmem(a, n):
        if a == RES:
            f.poke(RES, fake_block(kit["soak"], failed, kit["runid"]))
    f.on_readmem = on_readmem
    return f.start()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("action", choices=("build", "run", "read"))
    ap.add_argument("--soak", type=int, default=0, help="extra LOADs after the fixed steps (0-%d)" % MAXSOAK)
    ap.add_argument("--out", default=os.path.join(ROOT, "build", "loadkit"))
    ap.add_argument("--wait", type=int, help="seconds before the one read (default margin + per-step x steps)")
    ap.add_argument("--per-step", type=int, default=45)
    ap.add_argument("--margin", type=int, default=90)
    ap.add_argument("--write-disk", action="store_true", help="first write kit.d64 to the physical 1541")
    ap.add_argument("--dry-run", action="store_true", help="against a fake Ultimate; no wait, no hardware")
    a = ap.parse_args(argv)
    wait = a.wait if a.wait is not None else a.margin + a.per_step * (NFIX + a.soak + 1)
    if a.action == "read" and a.dry_run:
        ap.error("read has no dry run")
    if a.action != "build" and not a.dry_run:
        if not os.environ.get("BREADBIN_ULTIMATE"):
            print(json.dumps({"error": "set BREADBIN_ULTIMATE (or .breadbin-local.env), or use --dry-run"}))
            return 2
        if " ultimate=" not in " " + os.environ.get("BREADBIN_LOCK_HELD", ""):
            lock = os.path.join(ROOT, "tools", "with-lock")
            os.execv(lock, [lock, "-r", "ultimate", "--", sys.executable, os.path.abspath(__file__)]
                     + (argv if argv is not None else sys.argv[1:]))
    kit = build(a.soak, a.out) if a.action != "read" else None
    os.makedirs(a.out, exist_ok=True)
    if a.action == "build":
        print(json.dumps({"d64": os.path.relpath(kit["paths"]["d64"], ROOT), "sha256": kit["sha256"],
                          "prg": os.path.relpath(kit["paths"]["prg"], ROOT), "soak": a.soak,
                          "file_blocks": kit["nblk"]}))
        return 0
    path = os.path.join(a.out, "%s-%s.log" % ("dry" if a.dry_run else a.action,
                                              datetime.datetime.now().strftime("%Y%m%d-%H%M%S")))
    with open(path, "w") as lf:
        def log(msg):
            line = "%s %s" % (datetime.datetime.now().strftime("%H:%M:%S"), msg)
            print(line, flush=True)
            lf.write(line + "\n")
            lf.flush()

        def stop(signum, frame):                 # so that run()'s finally restores the config
            raise SystemExit(2)
        for s in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(s, stop)
        if kit:
            log("kit.d64 sha256 %s" % kit["sha256"])
        fake = None
        try:
            if a.dry_run:
                fake = fake_server(kit)
                u = ultimate.Ultimate(fake.host, port=fake.port)     # never BREADBIN_ULTIMATE
                writer = (lambda k, lg: lg("dry run: would write %s with write-physical.sh" % k["paths"]["d64"])) \
                    if a.write_disk else None
                code, res = run(u, kit, wait, log, writer, sleep=lambda s: None)
            elif a.action == "read":
                u = ultimate.Ultimate.from_env()
                code, res = report(*read_results(u, log, time.sleep), None, log)
            else:
                u = ultimate.Ultimate.from_env()
                code, res = run(u, kit, wait, log, write_disk if a.write_disk else None)
        except Refused as e:
            log("REFUSED: %s" % e)
            code, res = 2, None
        except (ultimate.UltimateError, OSError) as e:
            log("HARNESS FAILED: %s" % e)
            code, res = 2, None
        finally:
            if fake:
                fake.stop()
    summary = {"exit": code, "log": os.path.relpath(path, ROOT), "dry_run": a.dry_run}
    if res:
        summary.update(complete=res["complete"], passed=res["passed"], steps=len(res["steps"]))
    print(json.dumps(summary))
    return code


if __name__ == "__main__":
    sys.exit(main())
