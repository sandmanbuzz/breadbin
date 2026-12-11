#!/usr/bin/env python3
"""The hook's SAVE over a whole disk on the physical 1541, each file read back and compared.

    python3 tools/hw/saverep.py [--files 4] [--blocks 149] [--seed 1]

The disk in drive 8 is FORMATTED. Each file is other random bytes, DMA'd to $0801, saved by the hook, the RAM wiped,
loaded by the hook and compared by DMA. Four files of 149 blocks fill the disk from track 17 down to 1 and then
from 19 up, so the head is stepped both ways. No memory is touched while the bus runs: the debug stream says
when it is idle, and times each SAVE and LOAD by its IEC edges. Prints one JSON object: for each file the ms, the
bytes that differ and the error channel. Exit 0 if every byte of every file came back and every status is 0; 1 if
not; 2 refused or the harness failed. Takes the ultimate lock, puts the configuration back."""
import argparse
import json
import os
import random
import signal
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dtbhw  # noqa: E402
import loadkit  # noqa: E402
import ultimate  # noqa: E402
import debugstream  # noqa: E402
from savetime import MS  # noqa: E402

BASE = 0x0801
PEEK = 0xC000           # a SYS that copies NOTES out of the RAM under the KERNAL
NOTES = ("rst", "ncmd", "nacc", "nrej", "nres")


def data_for(seed, n):
    """n bytes; the first two zero, BASIC's end of program, so that LOAD's relink changes nothing."""
    return b"\0\0" + bytes(random.Random(seed).getrandbits(8) for _ in range(n - 2))


def status(u):
    """The error channel as a program prints it (the bus idle before and after)."""
    for t in ("new", '10 open15,8,15:input#15,e,m$,t,s:print chr$(147)"st"e;t;s:close15', "run"):
        dtbhw.line(u, t, time.sleep)
        time.sleep(1)
    time.sleep(3)
    return [x.strip() for x in dtbhw.screen(u).lower().split("\n") if x.strip().startswith("st ")][-1:]


def notes(u, labels):
    """What the last LOAD left in the hook's resident part: its reason (0 fast) and counts."""
    code = bytes([0x78, 0xA9, 0x35, 0x85, 0x01])
    for i, n in enumerate(NOTES):
        code += bytes([0xAD, labels[n] & 255, labels[n] >> 8, 0x8D, i, (PEEK >> 8) + 1])
    u.writemem(PEEK, code + bytes([0xA9, 0x37, 0x85, 0x01, 0x58, 0x60]))
    dtbhw.line(u, "sys%d" % PEEK, time.sleep)
    time.sleep(1)
    return dict(zip(NOTES, u.readmem(PEEK + 256, len(NOTES))))


def timed(u, w, text, tmo):
    """The keys, then nothing until the bus has been idle 4 s: ms from the first IEC edge to the last."""
    e0, m0 = w.edges, w.mark()
    dtbhw.line(u, text, time.sleep)
    if not w.wait(lambda: w.edges > e0, 15):
        raise loadkit.Refused("no IEC activity after %s" % text)
    w.cold(4000, tmo=tmo)
    ed = w.edges_since(m0)
    return round((ed[-1][0] - ed[0][0]) / MS) if ed else None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--files", type=int, default=4)
    ap.add_argument("--blocks", type=int, default=149)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args(argv)
    if not os.environ.get("BREADBIN_ULTIMATE"):
        print(json.dumps({"error": "set BREADBIN_ULTIMATE"}))
        return 2
    if " ultimate=" not in " " + os.environ.get("BREADBIN_LOCK_HELD", ""):
        lock = os.path.join(loadkit.ROOT, "tools", "with-lock")
        os.execv(lock, [lock, "-r", "ultimate", "--", sys.executable, os.path.abspath(__file__)]
                 + (argv if argv is not None else sys.argv[1:]))

    def log(m):
        print("%s %s" % (time.strftime("%H:%M:%S"), m), flush=True)

    def stop(s, f):
        raise SystemExit(2)
    signal.signal(signal.SIGTERM, stop)
    code, result, w = 2, [], None
    u = ultimate.Ultimate.from_env()
    u.resume()
    saved = loadkit.snapshot(u)
    try:
        loadkit.check_machine(u)
        try:
            loadkit.quiet_bus(u, log, time.sleep)
            time.sleep(3)
            hook = dtbhw.hook_build()
            u.run_prg(hook["prg"])
            time.sleep(5)
            if u.readmem(0x0330, 2) != dtbhw.HOOK:
                raise loadkit.Refused("the hook is not installed")
            dtbhw.line(u, 'open15,8,15,"n0:save rep,sr":close15', time.sleep)
            log("FORMATTING drive 8, no contact for 150 s")
            time.sleep(150)
            st = status(u)
            log("after the format: %s" % st)
            if st != ["st 0  0  0"]:
                raise loadkit.Refused("the format failed: %s" % st)
            n = 254 * a.blocks - 2
            w = debugstream.Watch(u, ring=3000000).start()
            w.cold(300)
            for k in range(a.files):
                name, data = chr(65 + k), data_for(a.seed * 100 + k, n)
                end = BASE + n
                u.writemem(BASE, data)
                u.writemem(0x2D, bytes([end & 255, end >> 8] * 3))
                log("file %s: SAVE of %d blocks" % (name, a.blocks))
                r = {"file": name, "save_ms": timed(u, w, 'save"%s",8' % name, 240)}
                st = status(u)
                r["save_status"] = st[0] if st else None
                u.writemem(BASE, b"\xee" * n)
                u.writemem(BASE, b"\0\0")
                log("file %s: LOAD" % name)
                r["load_ms"] = timed(u, w, 'load"%s",8' % name, 240)
                r["load_notes"] = notes(u, hook["labels"])
                got = u.readmem(BASE, n)
                bad = [i for i in range(n) if got[i] != data[i]]
                r["bad_bytes"], r["bad_blocks"] = len(bad), sorted({(i + 2) // 254 for i in bad})[:20]
                st = status(u)
                r["load_status"] = st[0] if st else None
                log(json.dumps(r))
                result.append(r)
            ok = all(not r["bad_bytes"] and r["save_status"] == r["load_status"] == "st 0  0  0" for r in result)
            code = 0 if ok else 1
        finally:
            if w:
                w.stop()
            if not loadkit.restore(u, saved, log, time.sleep):
                code = 2
    except loadkit.Refused as e:
        log("REFUSED: %s" % e)
    except (ultimate.UltimateError, debugstream.StreamError, OSError) as e:
        log("HARNESS FAILED: %s" % e)
    print(json.dumps({"exit": code, "files": result}))
    return code


if __name__ == "__main__":
    sys.exit(main())
