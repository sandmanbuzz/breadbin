#!/usr/bin/env python3
"""Run the CBM Disk Transfer Benchmark (DTB 1.1, by Obliterator918/Strate) in VICE.

    python3 tools/dtb.py fetch                  # once, on the host: download into .dtb/
    tools/ci/run.sh dtb                         # stock KERNAL baseline, PAL and NTSC
    tools/ci/run.sh dtb DTB_LOADER=.dtb/ld.prg  # with a resident loader installed first

DTB is downloaded, never committed: its archive does not state a licence
(docs/dtb.md). It times one KERNAL SAVE and one KERNAL LOAD of 44,956 bytes by
the CIA time-of-day clock. This tool adds what DTB does not check: that the
vectors were hooked when a loader was given, that the clock's 50/60 Hz setting
survived, that the bytes are right in memory after LOAD and on the disk after
SAVE, and that the saved file is closed and allocated in the BAM. It prints one
JSON line per video standard and exits non-zero if any run or check fails.
"""
import time
import argparse
import contextlib
import hashlib
import io
import json
import os
import random
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vicetest  # noqa: E402

URL = "https://www.obliterator918.com/downloads/CBM_Disk_Transfer_Benchmark_1.1.zip"
SHA256 = "f32d96076406c0b93e9cac207f24dc6901c3cf38e4b42734f564268d45a63852"
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".dtb")
ZIP = os.path.join(CACHE, "dtb.zip")

# What DTB saves and loads: $2000 up to (not including) $CF9C. DTB fills it once, at start,
# with each byte's page number, which hides reordered bytes; the harness overwrites it with
# its own pattern at DTB's menu. DTB's fill runs on to $CFFF, kept as a guard against overrun.
DATA_START, DATA_END = 0x2000, 0xCF9C
DATA = random.Random(918).randbytes(DATA_END - DATA_START)
GUARD = bytes([0xCF]) * (0xD000 - DATA_END)
DATA_NAME = "dtbdata11.bin"
BASE = {"save": 369, "load": 400}       # bytes a second that DTB calls 1x
KEY = {"save": 0x86, "load": 0x87}      # F3, F5


def checked_zip(data):
    got = hashlib.sha256(data).hexdigest()
    if got != SHA256:
        raise SystemExit(f"dtb: zip is not DTB 1.1 as pinned (sha256 {got})")
    return data


def fetch():
    os.makedirs(CACHE, exist_ok=True)
    if not os.path.exists(ZIP):
        with urllib.request.urlopen(URL, timeout=60) as r:
            data = checked_zip(r.read(1 << 20))
        with open(ZIP + ".part", "wb") as f:
            f.write(data)
        os.replace(ZIP + ".part", ZIP)
    with open(ZIP, "rb") as f:
        checked_zip(f.read())
    return ZIP


def c1541(*args):
    r = subprocess.run(["c1541", *args], capture_output=True, text=True)
    if r.returncode or "ERR" in r.stdout:
        raise RuntimeError(f"c1541 {' '.join(args)}: {r.stdout}{r.stderr}")


def build_images(work, loader):
    """boot.d64 (DTB, and the loader as "loader") and blank.d64 (freshly formatted, as the
    author's method asks, so the data file's layout does not depend on what else is there)."""
    if not os.path.exists(ZIP):
        raise SystemExit("dtb: no .dtb/dtb.zip; run `python3 tools/dtb.py fetch` on the host")
    with open(ZIP, "rb") as f:
        with zipfile.ZipFile(io.BytesIO(checked_zip(f.read()))) as z:
            vendor = z.read("dtb11.d64")
    paths = {n: os.path.join(work, n) for n in ("vendor.d64", "boot.d64", "blank.d64", "dtb.prg")}
    with open(paths["vendor.d64"], "wb") as f:
        f.write(vendor)
    c1541(paths["vendor.d64"], "-read", "dtb", paths["dtb.prg"])
    c1541("-format", "dtb boot,db", "d64", paths["boot.d64"])
    if loader:
        c1541(paths["boot.d64"], "-write", loader, "loader")
    c1541(paths["boot.d64"], "-write", paths["dtb.prg"], "dtb")
    c1541("-format", "dtb run,dr", "d64", paths["blank.d64"])
    return paths["boot.d64"], paths["blank.d64"]


def parse_result(screen, op):
    """DTB's result block, or None while it is not (fully) on screen."""
    t = " ".join(screen.lower().split())
    # The result screen can retain the previous operation. Parse each "bytes in"
    # block independently so LOAD cannot borrow SAVE's timing and byte rate.
    for block in re.split(r"(?<!\d)(?=\d+ bytes in)", t):
        m = re.search(r"(\d+) bytes in ?(\d+) deciseconds\..*?(\d+) bytes per second\..*?"
                      rf"{op} score: ?(\d+) ?x", block)
        if m:
            n, ds, bps, score = map(int, m.groups())
            return {"bytes": n, "seconds": ds / 10, "bps": bps, "score": score,
                    "ratio": round(n * 10 / ds / BASE[op], 2)}
    return None


def d64_problems(image):
    """What a fast SAVE can get wrong while the file still reads back: the directory entry
    (closed PRG, 177 blocks) and the BAM (every block of the chain allocated, nothing leaked).
    The file is exactly 177 full blocks, and the 1541's own SAVE then leaves one more block
    allocated, so 486 free is as good as 487."""
    def sector(t, s):
        before = sum(21 if i < 18 else 19 if i < 25 else 18 if i < 31 else 17 for i in range(1, t))
        return image[(before + s) * 256:(before + s + 1) * 256]

    bam, directory = sector(18, 0), sector(18, 1)
    name = DATA_NAME.upper().encode().ljust(16, b"\xa0")
    for i in range(0, 256, 32):
        entry = directory[i:i + 32]
        if entry[5:21] == name and entry[2]:
            break
    else:
        return ["no directory entry"]
    problems = []
    if entry[2] != 0x82:
        problems.append(f"file type ${entry[2]:02x}, not a closed PRG")
    blocks = entry[30] | entry[31] << 8
    if blocks != 177:
        problems.append(f"directory says {blocks} blocks, not 177")
    free = sum(bam[4 * t] for t in range(1, 36) if t != 18)
    if free not in (664 - 177, 664 - 178):
        problems.append(f"{free} blocks free, not 486 or 487")
    t, s, seen = entry[3], entry[4], set()
    while t and (t, s) not in seen and len(seen) < 683:
        seen.add((t, s))
        if bam[4 * t + 1 + s // 8] >> (s % 8) & 1:
            problems.append(f"block {t},{s} of the file is free in the BAM")
            break
        t, s = sector(t, s)[:2]
    return problems


def vectors(v):
    """Current KERNAL LOAD/SAVE indirection vectors (ILoad/ISave at $0330/$0332)."""
    raw = v.mem(0x0330, 0x0333)
    return (raw[0] | raw[1] << 8, raw[2] | raw[3] << 8)


def rom_configuration():
    """Report ROM basenames from VICE overrides without leaking local paths."""
    args = shlex.split(os.environ.get("BREADBIN_VICE_ARGS", ""))

    def rom(flag):
        try:
            return os.path.basename(args[args.index(flag) + 1])
        except (ValueError, IndexError):
            return "VICE default" if flag not in args else "custom (path missing)"

    return {"kernal_rom": rom("-kernal"), "drive_rom": rom("-dos1541"),
            "drive_ii_rom": rom("-dos1541II")}


def peek_ram(v, start, end):
    v._cmd("bank ram")
    data = v.mem(start, end)
    v._cmd("bank cpu")
    v._cmd("x")
    return bytes(data)


MONITOR_BEFORE_SAVE = []
KEEP = []


def benchmark(v, op, timeout):
    v.keybuf(bytes([KEY[op]]))
    res = []

    def done(lines):
        screen = "\n".join(lines)
        # "ready." means DTB fell into BASIC (a transfer under 0.1 s divides by zero)
        if any(w in screen.lower() for w in ("unexpected byte count", "save first", "ready.")):
            raise RuntimeError(f"DTB {op} failed:\n{screen}")
        r = parse_result(screen, op)
        if r:
            res.append(r)
        return bool(r)
    try:
        v._wait(done, timeout, what=f"DTB {op} result")
    except TimeoutError as e:   # where the C64 and drive 8 stand, for a hang
        v.sock.sendall(b"r\nbt\nm 0000 00ff\nm 0100 01ff\ndevice c:\n")   # a drive watchpoint leaves
        time.sleep(2)                                    # the monitor on drive 8: what it stopped on
        v.sock.settimeout(2)
        first = b""
        try:
            while d := v.sock.recv(65536):
                first += d
        except OSError:
            pass
        v._running = False
        dump = [first.decode(errors="replace"), v._cmd("r")] + [v._cmd(f"m 8:{a:04x} {a + 0xff:04x}") for a in (0, 0x100, 0x200, 0x300)]
        dump += [v._cmd("m 8:1800 180f"), v._cmd("m 8:1c00 1c0f"), v._cmd("bank ram"), v._cmd("m fba0 feff"),
                 v._cmd("bank cpu")]
        v.sock.sendall(b"device 8:\n")                  # the drive's registers (its prompt is not _cmd's)
        time.sleep(1)
        v.sock.sendall(b"r\n")
        time.sleep(1)
        v.sock.sendall(b"device c:\n")
        time.sleep(1)
        v.sock.settimeout(3)
        raw = b""
        try:
            while True:
                d = v.sock.recv(65536)
                if not d:
                    break
                raw += d
        except OSError:
            pass
        dump.append(raw.decode(errors="replace"))
        try:                                            # checkpoint hits the emulator logged (trace)
            v.log.flush()
            with open(v.log.name, errors="replace") as f:
                hits = [l for l in f if "#" in l or "TRACE" in l.upper()]
            dump.append("vice log:\n" + "".join(hits[-60:]))
        except OSError:
            pass
        raise TimeoutError(f"{e}\n" + "\n".join(" ".join(d.split()) for d in dump)) from None
    return res[0]


def clock_hz_bit(v):
    """CIA1 $DC0E bit 7. DTB sets it at start to match the mains frequency it measures."""
    return v.mem(0xDC0E, 0xDC0E)[0] & 0x80


def check_clock(v, at_menu, op):
    """A loader that changes the bit makes the time-of-day clock, and so the score, wrong
    by a fifth."""
    if clock_hz_bit(v) != at_menu:
        raise RuntimeError(f"{op} changed the time-of-day clock's 50/60 Hz bit ($DC0E bit 7)")


def check_minimums(result, min_load_bps=None, min_save_bps=None):
    """Add optional throughput floors to a verified run; return whether all pass."""
    checks = {}
    for op, minimum in (("load", min_load_bps), ("save", min_save_bps)):
        if minimum is not None:
            actual = result[op]["bps"]
            checks[op] = {"minimum_bps": minimum, "actual_bps": actual,
                          "passed": actual >= minimum}
    result["minimums"] = checks
    return all(item["passed"] for item in checks.values())


def run_one(std, loader, install, timeout, allow_stock_load=False, allow_stock_save=False):
    with tempfile.TemporaryDirectory(prefix="dtb") as work:
        boot, blank = build_images(work, loader)
        extra = [f"-{std}", "-drive8type", "1541", "-drive8truedrive", "+virtualdev8"]
        out = {"std": std, "dtb_version": "1.1", "dtb_zip_sha256": SHA256,
               "loader": os.path.basename(loader) if loader else "none",
               **rom_configuration()}
        with contextlib.ExitStack() as keep, vicetest.Vice(boot, extra=extra, boot_device=None) as v:
            if KEEP:                # --keep DIR: the disk as the SAVE left it (VICE quit first), also after a hang
                keep.callback(shutil.copy, blank, os.path.join(KEEP[0], f"dtb-{std}.d64"))
            v.wait_for("ready.", timeout=30)
            stock_vectors = vectors(v)
            if loader:
                for line in install:
                    v.type(line + "\n")
                    # a line is finished when BASIC is back at READY below it
                    v.wait_for("ready.", timeout=timeout, after=line)
            active_vectors = vectors(v)
            out["stock_vectors"] = [f"${x:04x}" for x in stock_vectors]
            out["vectors"] = [f"${x:04x}" for x in active_vectors]
            out["iload_hooked"] = active_vectors[0] != stock_vectors[0]
            out["isave_hooked"] = active_vectors[1] != stock_vectors[1]
            if loader:
                missing = ", ".join(name for name, hooked, allowed in
                                     (("LOAD", out["iload_hooked"], allow_stock_load),
                                      ("SAVE", out["isave_hooked"], allow_stock_save))
                                     if not hooked and not allowed)
                if missing:
                    raise RuntimeError(f"loader did not replace required KERNAL vectors; unchanged: {missing}\n"
                                       + v.screen())
            v.type('load"dtb",8\n')
            v.wait_for("ready.", timeout=timeout, after='load"dtb",8')
            after_dtb_load = vectors(v)
            if loader and after_dtb_load != active_vectors:
                raise RuntimeError("DTB LOAD changed the installed KERNAL vectors\n" + v.screen())
            v.type("run\n")
            v._wait(lambda ls: "test clock" in "\n".join(ls).lower(), 60, what="DTB's menu")
            at_menu = vectors(v)
            if loader and at_menu != active_vectors:
                raise RuntimeError("DTB startup changed the installed KERNAL vectors\n" + v.screen())
            pattern = os.path.join(work, "pattern.bin")
            with open(pattern, "wb") as f:
                f.write(DATA)
            v._cmd("bank ram")
            v._cmd(f'bload "{pattern}" 0 {DATA_START:04x}', wait=0.5)
            v._cmd("bank cpu")
            v._cmd("x")
            if peek_ram(v, DATA_START, 0xCFFF) != DATA + GUARD:
                raise RuntimeError("could not set up the data and guard bytes at DTB's menu")
            hz = clock_hz_bit(v)
            v._cmd(f'attach "{blank}" 8')
            v._cmd("x", wait=0.5)
            if MONITOR_BEFORE_SAVE:         # what trace checkpoints print arrives inside later answers
                cmd0 = v._cmd
                def cmd_hits(c, *a, **k):
                    out = cmd0(c, *a, **k)
                    ls = out.splitlines()
                    for i, l in enumerate(ls):
                        if "(Trace" in l or "(Stop" in l:
                            print("hit:", " | ".join(ls[i:i + 3]), file=sys.stderr)
                    return out
                v._cmd = cmd_hits
            for c in MONITOR_BEFORE_SAVE:   # --monitor: e.g. a watchpoint for a hang (the dump shows where it stopped)
                print(v._cmd(c).strip(), file=sys.stderr)
            out["save"] = benchmark(v, "save", timeout)
            print("save:", out["save"], file=sys.stderr)
            check_clock(v, hz, "SAVE")
            after_save = vectors(v)
            if loader and after_save != active_vectors:
                raise RuntimeError("SAVE changed the installed KERNAL vectors\n" + v.screen())
            # LOAD must bring the bytes back: wipe them first, they are still there
            v._cmd("bank ram")
            v._cmd(f"fill {DATA_START:04x} {DATA_END - 1:04x} ee")
            v._cmd("bank cpu")
            v._cmd("x")
            out["load"] = benchmark(v, "load", timeout)
            check_clock(v, hz, "LOAD")
            after_load = vectors(v)
            if loader and after_load != active_vectors:
                raise RuntimeError("LOAD changed the installed KERNAL vectors\n" + v.screen())
            out["load_verified"] = peek_ram(v, DATA_START, 0xCFFF) == DATA + GUARD
        # VICE has quit, so the image is flushed: what SAVE left on the disk
        saved = os.path.join(work, "saved.prg")
        c1541(blank, "-read", DATA_NAME, saved)
        with open(saved, "rb") as f:
            same = f.read() == DATA_START.to_bytes(2, "little") + DATA
        with open(blank, "rb") as f:
            out["disk_problems"] = d64_problems(f.read())
        out["save_verified"] = same and not out["disk_problems"]
        return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("fetch")
    r = sub.add_parser("run")
    r.add_argument("--loader", help="PRG that installs a resident LOAD/SAVE")
    r.add_argument("--install", action="append",
                   help='BASIC lines that install it (default: load"loader",8,1 then run)')
    r.add_argument("--std", choices=["pal", "ntsc"], action="append")
    r.add_argument("--allow-stock-load", action="store_true",
                   help="comparison only: allow the stock LOAD path when a loader is supplied")
    r.add_argument("--allow-stock-save", action="store_true",
                   help="comparison only: allow the stock SAVE path when a loader is supplied")
    r.add_argument("--min-load-bps", type=int,
                   help="fail if measured LOAD throughput is below this floor")
    r.add_argument("--min-save-bps", type=int,
                   help="fail if measured SAVE throughput is below this floor")
    r.add_argument("--timeout", type=int, default=600, help="host seconds per step")
    r.add_argument("--keep", help="a directory to copy the benchmark's disk into after the run (debugging)")
    r.add_argument("--monitor", action="append", default=[],
                   help="a VICE monitor command sent just before the SAVE (debugging; repeatable)")
    a = ap.parse_args(argv)
    MONITOR_BEFORE_SAVE[:] = getattr(a, "monitor", [])
    KEEP[:] = [a.keep] if getattr(a, "keep", None) else []
    for name in ("min_load_bps", "min_save_bps"):
        value = getattr(a, name, None)
        if value is not None and value <= 0:
            ap.error(f"--{name.replace('_', '-')} must be positive")
    if a.cmd == "fetch":
        print(json.dumps({"zip": os.path.relpath(fetch())}))
        return 0
    if not a.loader and (a.install or a.allow_stock_load or a.allow_stock_save):
        ap.error("--install and --allow-stock-* need --loader")
    if any(len(line) > 39 for line in a.install or []):
        ap.error("--install lines must fit one screen line (39 characters)")
    ok = True
    for std in a.std or ["pal", "ntsc"]:
        try:
            res = run_one(std, a.loader, a.install or ['load"loader",8,1', "run"], a.timeout,
                          a.allow_stock_load, a.allow_stock_save)
            good = res["load_verified"] and res["save_verified"]
            if good:    # a floor is not "passed" by a transfer that moved the wrong bytes
                good = check_minimums(res, a.min_load_bps, a.min_save_bps)
        except (RuntimeError, TimeoutError, OSError) as e:
            res, good = {"std": std, "error": str(e)}, False
        ok &= good
        print(json.dumps({"ok": good, **res}), flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
