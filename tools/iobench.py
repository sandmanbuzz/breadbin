#!/usr/bin/env python3
"""The LP0 gate table: tests/iobench_vice.py once per cell, in the container, and the table of the results.

    tools/iobench.py                       every cell, 4 at a time; markdown table on stdout
    tools/iobench.py --only 1581           cells whose name contains the text
    tools/iobench.py --list                the cells and nothing else
    tools/iobench.py --jsonl out.jsonl     also keep every IOBENCH row

A cell is a drive type on drive 9 (1541, 1571, 1581) or the boot 1541 itself (boot), a ROM set (stock; jiffy = BREADBIN_CI_JIFFY's JiffyDOS
KERNAL and drive ROMs, from --jiffy, default ~/.cache/breadbin-ci/jiffy), a kernel (JIFFY=1 or JIFFY=0) and the
modules loaded. A JiffyDOS cell runs only for a drive type whose JiffyDOS ROM the directory holds
(JiffyDOS_1541-II.bin, JiffyDOS_1571.bin, JiffyDOS_1581.bin); the others are listed as skipped. Every cell is
built with LAB=1 (1581.km on the disk). Times are emulated seconds (docs/design/io-bench.md).
"""
import argparse
import concurrent.futures as cf
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OPS = ["null", "walk", "read", "write", "readback"]
ROMFILE = {"boot": "JiffyDOS_1541-II.bin", "1541": "JiffyDOS_1541-II.bin", "1571": "JiffyDOS_1571.bin", "1581": "JiffyDOS_1581.bin"}


def cells():
    out = []
    for drive in ("boot", "1541", "1571", "1581"):
        base = "d81" if drive == "1581" else ""
        fastmods = ["1581"] if drive == "1581" else ["fast"]
        for rom in ("stock", "jiffy"):
            out.append((drive, rom, "std", base))                   # standard IEC: the kernel without JiffyDOS
            out.append((drive, rom, "jiffy", base))                 # JIFFY=1, today's default
            for m in fastmods:
                out.append((drive, rom, "jiffy", ",".join(x for x in (base, m) if x)))
                if m == "1581":                                     # 1581.km needs no JIFFY=1: the retired kernel too
                    out.append((drive, rom, "std", ",".join(x for x in (base, m) if x)))
    return out


def name(c):
    drive, rom, kernel, mods = c
    return f"{drive}/{rom}/{kernel}/{mods.replace('d81,', '').replace('d81', '') or '-'}"


def run_cell(c, jiffy, warp):
    drive, rom, kernel, mods = c
    env = dict(os.environ, LAB="1", BREADBIN_IOBENCH=f"drive={drive} mods={mods} warp={int(warp)}")
    env.pop("BREADBIN_CI_JIFFY", None)
    if rom == "jiffy":
        env["BREADBIN_CI_JIFFY"] = jiffy
    cmd = [os.path.join(ROOT, "tools", "ci", "run.sh")]
    if kernel == "std":
        cmd.append("JIFFY=0")
    cmd += ["test-only", "T=tests.iobench_vice"]
    p = subprocess.run(cmd, env=env, capture_output=True, text=True, cwd=ROOT)
    rows = [json.loads(ln.split("IOBENCH ", 1)[1]) for ln in (p.stdout + p.stderr).splitlines() if "IOBENCH {" in ln]
    tail = "" if p.returncode == 0 else (p.stdout + p.stderr)[-1500:]
    return c, p.returncode, rows, tail


def table(results):
    hdr = ["cell (drive/ROM/kernel/module)", *OPS, "read B/s", "net B/s", "carried", "fell back", "k retry/fail", "jif", "bad"]
    lines = ["| " + " | ".join(hdr) + " |", "|" + "---|" * len(hdr)]
    for c, rc, rows, _ in results:
        by = {r["op"]: r for r in rows}
        if rc != 0 and not rows:
            lines.append(f"| {name(c)} | " + " | ".join(["FAIL"] + [""] * (len(hdr) - 2)) + " |")
            continue
        t = [f"{by[o]['s']:.2f}" if o in by else "-" for o in OPS]
        tim = [r for r in rows if r["op"] in OPS]
        tot = lambda k: sum(r.get(k, 0) for r in tim)               # noqa: E731
        carried = str(tot("carried")) if any("carried" in r for r in tim) else "-"
        fell = str(tot("fell")) if any("fell" in r for r in tim) else "-"
        jif = by.get("read", {}).get("jif", "-")
        bad = by.get("verify", {}).get("bad", "FAIL" if rc else "-")
        rd, nl = by.get("read"), by.get("null")                    # net: read less null, the exec of cat (same file length)
        net = str(round(rd["Bps"] * rd["s"] / (rd["s"] - nl["s"]))) if rd and nl and rd.get("Bps") and rd["s"] > nl["s"] else "-"
        lines.append(f"| {name(c)} | " + " | ".join(t + [str(by.get("read", {}).get("Bps", "-")), net, carried, fell,
                                                           f"{tot('kretry')}/{tot('kfail')}", str(jif), str(bad)]) + " |")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--only", default="", help="run only cells whose name contains this")
    ap.add_argument("--jobs", type=int, default=4, help="cells at once (each takes one VICE slot)")
    ap.add_argument("--jiffy", default=os.path.expanduser("~/.cache/breadbin-ci/jiffy"))
    ap.add_argument("--nowarp", action="store_true", help="real speed (a cross-check: times must not change)")
    ap.add_argument("--jsonl", default="")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    todo, skipped = [], []
    for c in cells():
        if a.only and a.only not in name(c):
            continue
        if c[1] == "jiffy" and not os.path.isfile(os.path.join(a.jiffy, ROMFILE[c[0]])):
            skipped.append(c)
        else:
            todo.append(c)
    if a.list:
        print("\n".join(name(c) for c in todo))
        print("\n".join(name(c) + "  (skipped: no JiffyDOS ROM for this drive)" for c in skipped))
        return 0
    with cf.ThreadPoolExecutor(a.jobs) as ex:
        results = list(ex.map(lambda c: run_cell(c, a.jiffy, not a.nowarp), todo))
    if a.jsonl:
        with open(a.jsonl, "w") as f:
            for c, rc, rows, _ in results:
                for r in rows:
                    f.write(json.dumps(dict(r, cell=name(c), rc=rc)) + "\n")
    print(table(results))
    for c in skipped:
        print(f"skipped {name(c)}: no {ROMFILE[c[0]]} in {a.jiffy}")
    bad = [r for r in results if r[1] != 0]
    for c, rc, _, tail in bad:
        print(f"\n{name(c)} exit {rc}:\n{tail}", file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
