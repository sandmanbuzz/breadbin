#!/usr/bin/env python3
"""DTB 1.1 with its defaults on the physical 1541, with the resident LOAD hook installed (docs/dtb.md).

    python3 tools/hw/dtbhw.py [--std ntsc|pal] [--kernal jiffy|stock] [--no-hook] [--dry-run]

The 1541 disk is FORMATTED. No disk has to be written first: the hook (H) and DTB (from .dtb/, see
tools/dtb.py fetch) go into memory by DMA, the C64 formats the disk, then F3 (SAVE, the ROM's) and
F5 (LOAD) at DTB's menu, once. Between a key and its fixed wait nothing is sent (a DMA halts the CPU and breaks an
IEC transfer). DTB's own bytes are wiped before LOAD and compared after it, except $A000-$BFFF (DMA sees BASIC
there). --no-hook: the baseline. --kernal stock: switches the C64's KERNAL for the run; the drive's ROM is a chip. Takes the ultimate lock, quiets the bus, puts the configuration back.
Exit: 0 both results and the right bytes; 1 not; 2 refused or the harness failed."""
import argparse
import json
import os
import signal
import sys
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import loadkit  # noqa: E402  (puts tools/ and experiments/gcr on sys.path)
import dtb  # noqa: E402
import ultimate  # noqa: E402

MODES = {"ntsc": None, "pal": "PAL"}    # None: leave the machine's baseline (NTSC-50)
WIPE = (dtb.DATA_START, dtb.DATA_END)
SEEN = ((dtb.DATA_START, 0xA000), (0xC000, dtb.DATA_END))
HOOK = bytes([0xA7, 0x02])             # ILOAD at hookcfg.inc's STUB


def d64_file(image, name):
    """One PRG's bytes out of a D64 (the vendor disk), following the chain."""
    def sector(t, s):
        n = sum(21 if i < 18 else 19 if i < 25 else 18 if i < 31 else 17 for i in range(1, t)) + s
        return image[n * 256:n * 256 + 256]
    t, s = 18, 1
    while t:
        d = sector(t, s)
        for i in range(0, 256, 32):
            if d[i + 2] & 7 == 2 and d[i + 5:i + 21].rstrip(b"\xa0") == name:
                t, s, out = d[i + 3], d[i + 4], b""
                while t:
                    b = sector(t, s)
                    out += b[2:] if b[0] else b[2:b[1] + 1]
                    t, s = b[0], b[1]
                return out
        t, s = d[0], d[1]
    raise SystemExit("dtbhw: no %r on DTB's disk" % name)


def dtb_prg():
    with open(dtb.fetch(), "rb") as f:
        dtb.checked_zip(f.read())
    with zipfile.ZipFile(dtb.ZIP) as z:
        return d64_file(z.read("dtb11.d64"), b"DTB")


def hook_build(h81=False):
    import ldtool
    return ldtool.build(loadkit.test_file(), b"X", hook=True, ldname=b"H", k=10, h81=h81)


def hook_prg(h81=False):
    return hook_build(h81)["prg"]


def screen(u):
    def ch(c):
        c &= 0x7F
        return chr(c + 96) if 1 <= c <= 26 else chr(c) if 32 <= c < 64 or 65 <= c <= 90 else " "
    codes = u.readmem(0x0400, 1000)
    return "\n".join("".join(map(ch, codes[r * 40:r * 40 + 40])).rstrip() for r in range(25))


def keys(u, codes, sleep):
    """Into the KERNAL's key buffer, eight at a time. Only while the bus is idle."""
    for i in range(0, len(codes), 8):
        for _ in range(100):
            u.pause()
            free = u.readmem(0xC6, 1)[0] == 0
            if free:
                u.writemem(0x0277, codes[i:i + 8])
                u.writemem(0xC6, bytes([len(codes[i:i + 8])]))
            u.resume()
            if free:
                break
            sleep(0.1)
        else:
            raise ultimate.UltimateError("the key buffer never drained")


def line(u, text, sleep):
    keys(u, text.upper().encode() + b"\r", sleep)


def measure(u, op, wait, log, sleep):
    keys(u, bytes([dtb.KEY[op]]), sleep)
    log("%s: key sent, no contact for %d s" % (op.upper(), wait))
    sleep(wait)
    text = screen(u)
    log("screen:\n" + text)
    return dtb.parse_result(text, op)


def fake_server(no_hook):
    """For --dry-run: an idle key buffer, DTB's screens, the hook's vector and DTB's bytes."""
    fake = loadkit.fake_server({"soak": 0, "runid": 0})
    rows = ["test clock"] + [t for op in ("save", "load") for t in
                             ("44956 bytes in 90 deciseconds.", "4995 bytes per second.", op + " score: 12 x")]
    text = "".join(r.ljust(40) for r in rows).ljust(1000)
    pages = bytes(i >> 8 for i in range(0x10000))

    def on_readmem(a, n):
        if a == 0x0400:
            fake.poke(a, bytes(ord(c) - 96 if c.isalpha() else ord(c) for c in text))
        elif a == 0x0330:
            fake.poke(a, bytes([0xA5, 0xF4]) if no_hook else HOOK)
        elif a == 0xC6:
            fake.poke(a, b"\0")
        elif a >= dtb.DATA_START:
            fake.poke(a, pages[a:a + n])
    fake.on_readmem = on_readmem
    return fake


def session(u, a, log, sleep):
    prg = dtb_prg()
    load_at = prg[0] | prg[1] << 8
    if a.no_hook:
        u.reset()
    else:
        hb = hook_build(a.drive81)
        u.run_prg(hb["prg"])
    sleep(5)
    vector = u.readmem(0x0330, 2)
    log("ILOAD $%02x%02x" % (vector[1], vector[0]))
    if a.kernal == "stock" and "jiffydos" in screen(u).lower():
        raise loadkit.Refused("the KERNAL is still JiffyDOS")
    if (vector == HOOK) == a.no_hook:
        raise loadkit.Refused("ILOAD is not what this run needs: the hook did not install, or was left over")
    if a.drive81:
        if not a.no_renum:
            if not a.no_1541:
                line(u, 'open15,8,15:print#15,"m-w"+chr$(119)+chr$(0)+chr$(2)+chr$(41)+chr$(73):close15', sleep)
            line(u, 'open15,10,15:print#15,"u0>"+chr$(8):close15', sleep)
            sleep(3)
        line(u, 'new', sleep)
        line(u, '10 open15,8,15:print#15,"m-r"+chr$(233)+chr$(166)+chr$(1)', sleep)   # a line is 80 characters at most
        line(u, '20 get#15,a$:print"dev8:"a$:close15', sleep)
        line(u, "run", sleep)
        sleep(6)
        log("device 8 ($A6E9, 8 = a 1581): %s" % screen(u).strip().split("\n")[-8:])
        if "dev8:8" not in screen(u).lower().replace(" ", ""):
            raise loadkit.Refused("device 8 is not the 1581 after the renumber")
    line(u, 'open15,8,15,"n0:dtb run,dr":close15', sleep)
    log("formatting the disk in drive 8, no contact for %d s" % a.format_wait)
    sleep(a.format_wait)
    line(u, 'new', sleep)
    line(u, '10 open15,8,15:input#15,e,m$,t,s:print"fmt"e;t;s:close15', sleep)
    line(u, "run", sleep)
    sleep(4)
    text = screen(u).lower()
    log("the drive after the format: %s" % " | ".join(x for x in text.split("\n") if x.strip())[-120:])
    if not a.dry_run and "fmt 0" not in text:
        raise loadkit.Refused("the format failed")
    end = load_at + len(prg) - 2
    u.writemem(load_at, prg[2:])
    u.writemem(0x2D, bytes([end & 255, end >> 8] * 3))
    line(u, "run", sleep)
    sleep(15)
    text = screen(u)
    log("screen:\n" + text)
    if "test clock" not in text.lower():
        raise loadkit.Refused("no DTB menu")
    r = {"save": measure(u, "save", a.save_wait, log, sleep)}
    if not r["save"]:
        keys(u, bytes([0x89]), sleep)   # F2: DTB's "Read device status"
        sleep(5)
        log("F2:\n" + screen(u))
        raise loadkit.Refused("no SAVE result")
    u.writemem(WIPE[0], b"\xee" * (WIPE[1] - WIPE[0]))
    w = None
    if a.trace:
        import debugstream
        w = debugstream.Watch(u, ring=1500000).start()
        w.cold(300)
    try:
        r["load"] = measure(u, "load", a.load_wait if not w else 30, log, sleep)
        if w:
            import loadtime
            ed = w.edges_since(0)
            lo, hi = [float(x) for x in os.environ.get("DTB_EDGES_MS", "0,0").split(",")]
            json.dump(ed[:3000] if not hi else [e for e in ed if lo <= (e[0] - ed[0][0]) / loadtime.MS <= hi], open(os.path.join(os.environ.get("DTB_EDGES_DIR", "."), "edges.json"), "w"))
            r["bursts"] = loadtime.bursts(ed, 4.0) if ed else []
            log("bursts [start ms, len ms, edges, ATN edges, first pc, last pc]: %s" % json.dumps(r["bursts"]))
    finally:
        if w:
            w.stop()
    if not r["load"]:
        raise loadkit.Refused("no LOAD result")
    if not a.no_hook:
        lb = hb["labels"]
        u.pause()                               # the hook lives in the RAM under the KERNAL: read it with $01 = RAM
        old = u.readmem(1, 1)
        u.writemem(1, bytes([0x35]))
        try:
            r["rst"] = u.readmem(lb["rst"], 1)[0]   # the hook's last reason (0: it served the LOAD)
            r["dbv"] = list(u.readmem(0x3d0, 8)); r["dbx"] = list(u.readmem(0x3d8, 8)); r["gb"] = list(u.readmem(0x3de, 2)); r["blkhead"] = bytes(u.readmem(0x380, 64)).hex(); r["blktail"] = bytes(u.readmem(0x3c0, 16)).hex(); r["rst_cram"] = u.readmem(0xdbe7, 1)[0] & 15
            r["badblk"] = [x & 15 for x in u.readmem(0xdbe0, 7)]; r["blk"] = [x & 15 for x in u.readmem(0xdbd0, 12)]; r["bus"] = [x & 15 for x in u.readmem(0xdbe5, 2)]   # TEMP: ST lo, n lo   # xor lo, ck lo, hk, nmf, sec lo, xor hi, ck hi
            r["dbg"] = {k: list(u.readmem(lb[k], 2)) for k in ("kst", "bo", "bn", "k8s") if k in lb}
        finally:
            u.writemem(1, old)
            u.resume()
    r["iload_kept"] = u.readmem(0x0330, 2) == vector
    r["bad_bytes"] = sum(x != (lo + i) >> 8 for lo, hi in SEEN for i, x in enumerate(u.readmem(lo, hi - lo)))
    return r


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--std", choices=sorted(MODES), default="ntsc")
    ap.add_argument("--no-hook", action="store_true", help="the machine's own LOAD")
    ap.add_argument("--kernal", choices=("jiffy", "stock"), default="jiffy")
    ap.add_argument("--format-wait", type=int, default=150)
    ap.add_argument("--save-wait", type=int, default=240)
    ap.add_argument("--load-wait", type=int, default=180)   # the stock ROM's LOAD takes two minutes
    ap.add_argument("--out", default=os.path.join(loadkit.ROOT, "build", "dtbhw"))
    ap.add_argument("--drive81", action="store_true", help="the 1581 clone (10) becomes device 8 and the 1541 (8) device 9, in software, after the last reset (renum81.py)")
    ap.add_argument("--no-1541", action="store_true", help="with --drive81: the 1541 is off the bus; only the 1581 is renumbered")
    ap.add_argument("--no-renum", action="store_true", help="with --drive81: the 1581 is already device 8 (no renumbering)")
    ap.add_argument("--trace", action="store_true", help="the LOAD's IEC bursts from the debug stream (loadtime.bursts)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    if not a.dry_run:
        if not os.environ.get("BREADBIN_ULTIMATE"):
            print(json.dumps({"error": "set BREADBIN_ULTIMATE, or use --dry-run"}))
            return 2
        if " ultimate=" not in " " + os.environ.get("BREADBIN_LOCK_HELD", ""):
            lock = os.path.join(loadkit.ROOT, "tools", "with-lock")
            os.execv(lock, [lock, "-r", "ultimate", "--", sys.executable, os.path.abspath(__file__)]
                     + (argv if argv is not None else sys.argv[1:]))
    os.makedirs(a.out, exist_ok=True)
    path = os.path.join(a.out, "%s%s-%s-%s.log" % ("dry-" if a.dry_run else "", a.std,
                        "%s-%s" % (a.kernal, "nohook" if a.no_hook else "hook"), time.strftime("%Y%m%d-%H%M%S")))
    code, result, fake = 2, None, None
    with open(path, "w") as lf:
        def log(msg):
            text = "%s %s" % (time.strftime("%H:%M:%S"), msg)
            print(text, flush=True)
            lf.write(text + "\n")
            lf.flush()

        def stop(signum, frame):
            raise SystemExit(2)
        for s in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(s, stop)
        sleep = (lambda s: None) if a.dry_run else time.sleep
        try:
            if a.dry_run:
                fake = fake_server(a.no_hook)
                u = ultimate.Ultimate(fake.host, port=fake.port)
            else:
                u = ultimate.Ultimate.from_env()
            u.resume()
            saved = loadkit.snapshot(u)
            saved["config"][loadkit.SYSMODE] = loadkit.cfg_get(u, loadkit.SYSMODE)
            log("before: %s, %s" % (saved["drives"], {k[1]: v for k, v in saved["config"].items()}))
            loadkit.check_machine(u)
            try:
                if MODES[a.std]:
                    loadkit.cfg_put(u, loadkit.SYSMODE, MODES[a.std])
                    u.reboot()
                    sleep(loadkit.REBOOT)
                if a.kernal == "stock":
                    loadkit.cfg_put(u, loadkit.KERNALROM, "")
                    u.reboot()
                    sleep(loadkit.REBOOT)
                loadkit.quiet_bus(u, log, sleep)
                sleep(3)
                log("System Mode %s" % loadkit.cfg_get(u, loadkit.SYSMODE))
                result = session(u, a, log, sleep)
                log(json.dumps(result))
                code = 0 if result["iload_kept"] and not result["bad_bytes"] else 1
            finally:
                if not loadkit.restore(u, saved, log, sleep):
                    code = 2
        except loadkit.Refused as e:
            log("REFUSED: %s" % e)
        except (ultimate.UltimateError, OSError) as e:
            log("HARNESS FAILED: %s" % e)
        finally:
            if fake:
                fake.stop()
    print(json.dumps({"exit": code, "std": a.std, "kernal": a.kernal, "hook": not a.no_hook, "result": result,
                      "log": os.path.relpath(path, loadkit.ROOT)}))
    return code


if __name__ == "__main__":
    sys.exit(main())
