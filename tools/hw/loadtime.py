#!/usr/bin/env python3
"""Where a hooked LOAD's time goes on the physical 1541, from the Ultimate's debug stream (6510 w/IEC):
every IEC edge with its cycle count and the 6510's address.

    python3 tools/hw/loadtime.py [--name x] [--kernal jiffy|stock] [--gap 4]

The hook (H) goes in by DMA as dtbhw does, the stream starts, and once the bus is cold the keys LOAD"X",8,1
go in (X: a file of build/loadkit/kit.d64, which must be on the disk: loadkit.py run --write-disk puts
it there). No memory is touched while the bus runs. Prints one JSON object: the bursts of edges (a burst
ends at a quiet gap of --gap ms), start and length in ms from the first edge, the edge count, ATN edges and
the first and last 6510 address. Takes the ultimate lock, puts the configuration back."""
import argparse
import json
import os
import signal
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dtbhw  # noqa: E402
import loadkit  # noqa: E402
import ultimate  # noqa: E402
import debugstream  # noqa: E402

MS = 985.248            # 6510 cycles a ms at the PAL clock (NTSC-50 runs it)
ATN = 0x40


def bursts(edges, gap_ms):
    """[(index, lines, pc)] -> bursts: [start ms, length ms, edges, ATN edges, first pc, last pc]."""
    out, cut = [], gap_ms * MS
    t0 = edges[0][0]
    for k, (i, ln, pc) in enumerate(edges):
        if not out or i - out[-1][7] > cut:
            out.append([(i - t0) / MS, 0, 0, 0, pc, pc, ln, i])
        b = out[-1]
        b[1], b[2], b[5], b[7] = (i - t0) / MS - b[0], b[2] + 1, pc, i
        b[3] += (ln ^ b[6]) & ATN != 0
        b[6] = ln
    return [[round(b[0], 1), round(b[1], 1), b[2], b[3], "%04x" % b[4], "%04x" % b[5]] for b in out]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--name", default="x")
    ap.add_argument("--kernal", choices=("jiffy", "stock"), default="jiffy")
    ap.add_argument("--gap", type=float, default=4.0, help="ms of quiet that end a burst")
    ap.add_argument("--no-hook", action="store_true")
    ap.add_argument("--wait", type=int, default=240)
    a = ap.parse_args(argv)
    if not os.environ.get("BREADBIN_ULTIMATE"):
        print(json.dumps({"error": "set BREADBIN_ULTIMATE"}))
        return 2
    if " ultimate=" not in " " + os.environ.get("BREADBIN_LOCK_HELD", ""):
        lock = os.path.join(loadkit.ROOT, "tools", "with-lock")
        os.execv(lock, [lock, "-r", "ultimate", "--", sys.executable, os.path.abspath(__file__)]
                 + (argv if argv is not None else sys.argv[1:]))
    log = lambda m: print("%s %s" % (time.strftime("%H:%M:%S"), m), flush=True)
    signal.signal(signal.SIGTERM, lambda s, f: (_ for _ in ()).throw(SystemExit(2)))
    code, result, w = 2, None, None
    u = ultimate.Ultimate.from_env()
    u.resume()
    saved = loadkit.snapshot(u)
    try:
        loadkit.check_machine(u)
        try:
            if a.kernal == "stock":
                loadkit.cfg_put(u, loadkit.KERNALROM, "")
                u.reboot()
                time.sleep(loadkit.REBOOT)
            loadkit.quiet_bus(u, log, time.sleep)
            time.sleep(3)
            if a.no_hook:
                u.reset()
            else:
                import ldtool
                hb = ldtool.build(loadkit.test_file(), b"X", hook=True, ldname=b"H", k=10, bench=True)
                u.run_prg(hb["prg"])
            time.sleep(5)
            v = u.readmem(0x0330, 2)
            if (v == dtbhw.HOOK) == a.no_hook:
                raise loadkit.Refused("ILOAD is not what this run needs")
            w = debugstream.Watch(u, ring=1500000).start()
            w.cold(300)
            e0 = w.edges
            dtbhw.line(u, 'load"%s",8,1' % a.name, time.sleep)
            if not w.wait(lambda: w.edges > e0, 15):
                raise loadkit.Refused("no IEC activity after the keys")
            w.cold(2500, tmo=a.wait)
            ed = w.edges_since(0)
            b = bursts(ed, a.gap)
            result = {"kernal": a.kernal, "hook": not a.no_hook, "edges": len(ed), "words": w.n, "packets": w.pkts, "lost_packets": w.gaps, "gaplog": w.gaplog[:20], "total_ms": round((ed[-1][0] - ed[0][0]) / MS, 1), "bursts": b}
            log("screen tail: %s" % dtbhw.screen(u).strip().split("\n")[-3:])
            if not a.no_hook:
                lb = hb["labels"]
                n = u.readmem(lb["logn"], 1)[0] // 7
                lg = u.readmem(lb.get("log", 0x0334), 7 * n) if n else b""
                hz = 985248.0
                t = lambda ahi, blo: 65536 * (255 - blo) + 256 * (255 - ahi)  # noqa: E731
                result["cmds"] = [[x[0], x[1], x[2], round(t(x[5], x[6]) / (hz / 1000) - t(x[3], x[4]) / (hz / 1000), 1) if x[1] > 1 else 0, round(t(x[3], x[4]) / (hz / 1000), 1)] for x in (lg[i:i + 7] for i in range(0, 7 * n, 7))]
                m = 0
                for x in result["cmds"]:
                    if not (1 <= x[0] <= 35 and x[1] <= 21 and x[2] == 0):
                        break
                    m += x[1]
                result["secs"] = list(u.readmem(0x0500, m)) if m else []
            code = 0
        finally:
            if w:
                w.stop()
            if not loadkit.restore(u, saved, log, time.sleep):
                code = 2
    except loadkit.Refused as e:
        log("REFUSED: %s" % e)
    except (ultimate.UltimateError, debugstream.StreamError, OSError) as e:
        log("HARNESS FAILED: %s" % e)
    print(json.dumps({"exit": code, "result": result}))
    return code


if __name__ == "__main__":
    sys.exit(main())
