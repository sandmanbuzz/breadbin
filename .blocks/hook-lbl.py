#!/usr/bin/env python3
# /// block
# name = "hook-lbl"
# summary = "Build the resident LOAD/SAVE hook (ldtool, hook=True) and print chosen labels; optionally write the PRG."
# effects = "write"
# example = ["--names", "v_WN v_SN v_wrx", "--prg", ".dtb/hook.prg"]
#
# [returns]
# keys = ["labels", "missing", "prg", "size", "span"]
# doc = "labels maps each asked name to its hex value; names not found go in missing; prg is the path written (or empty); size the PRG's bytes"
#
# [params]
# names = { type = "str", default = "v_WN v_SN", help = "Space-separated label names (exact)" }
# prg = { type = "str", default = "", help = "Write the hook PRG here (dtbhw.hook_prg's build)" }
# span = { type = "str", default = "", help = "lo-hi (hex): bytes per label with --prefix in that range, to the next one (largest first)" }
# prefix = { type = "str", default = "v_", help = "Label prefix for --span" }
#
# [provenance]
# created = "2026-12-09"
# source = "local"
# ///
"""Labels of the hook build (experiments/gcr/ldtool.py) without dumping the label file. LDTOOL_DEFS applies."""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--names", default="v_WN v_SN")
    ap.add_argument("--prg", default="")
    ap.add_argument("--span", default="")
    ap.add_argument("--prefix", default="v_")
    a = ap.parse_args()
    sys.path[:0] = [os.path.join(ROOT, p) for p in ("tools/hw", "experiments/gcr", "tools")]
    try:
        import dtbhw
        import ldtool
        import loadkit
        r = ldtool.build(loadkit.test_file(), b"X", hook=True, ldname=b"H", k=10)
    except Exception as e:                                   # noqa: BLE001 - report, do not trace
        print(json.dumps({"error": "%s: %s" % (type(e).__name__, e)}))
        return 1
    lb = r["labels"]
    want = a.names.split()
    out = {"labels": {n: "$%04X" % lb[n] for n in want if n in lb}, "missing": [n for n in want if n not in lb],
           "prg": "", "size": len(r["prg"])}
    if a.span:
        lo, hi = (int(x, 16) for x in a.span.split("-"))
        pts = sorted((v, n) for n, v in lb.items() if n.startswith(a.prefix) and lo <= v < hi)
        sz = [(pts[i + 1][0] if i + 1 < len(pts) else hi) - v for i, (v, n) in enumerate(pts)]
        out["span"] = {n: s for (v, n), s in sorted(zip(pts, sz), key=lambda t: -t[1]) if s}
    if a.prg:
        with open(a.prg, "wb") as f:
            f.write(r["prg"])
        out["prg"] = a.prg
    del dtbhw
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
