#!/usr/bin/env python3
# /// block
# name = "lt-cmds"
# summary = "READ commands of a loadtime.py run: blocks, wait to the first, largest gap, turnaround."
# effects = "read"
# example = ["--path", "build/lt-d.json"]
#
# [returns]
# keys = ["total_ms", "commands"]
# doc = "commands: [end of the command ms, blocks, ms to the first block, ms first to last block, largest gap ms, ms last block to the next command]"
#
# [params]
# path = { type = "str", required = true, help = "loadtime.py's output" }
# after = { type = "float", default = 2560.0, help = "Ignore bursts before this ms (the upload)" }
#
# [provenance]
# created = "2026-12-10"
# source = "local"
# ///
"""A command is a burst of 2.5 to 4.5 ms, a block one of 18 to 21 ms (srv5's link)."""
import argparse
import json
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", required=True)
    ap.add_argument("--after", type=float, default=2560.0)
    a = ap.parse_args()
    try:
        t = open(a.path).read()
        d = json.loads(t[t.index('{"exit"'):])["result"]
    except (OSError, ValueError, KeyError) as e:
        print(json.dumps({"error": str(e)}))
        return 1
    cmds = []
    for b in d["bursts"]:
        s, l, n = b[:3]
        if s < a.after:
            continue
        if 2.5 < l < 4.5 and n < 260:
            cmds.append((s, s + l, []))
        elif 18 < l < 21 and cmds:
            cmds[-1][2].append((s, s + l))
    out = []
    for i, (_, c, bl) in enumerate(cmds):
        nx = cmds[i + 1][0] if i + 1 < len(cmds) else None
        gaps = [q[0] - p[1] for p, q in zip(bl, bl[1:])]
        out.append([round(c, 1), len(bl)] + ([round(bl[0][0] - c, 1), round(bl[-1][0] - bl[0][0], 1),
                   round(max(gaps, default=0), 1), round(nx - bl[-1][1], 1) if nx else None] if bl else [None] * 4))
    print(json.dumps({"total_ms": d["total_ms"], "commands": out}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
