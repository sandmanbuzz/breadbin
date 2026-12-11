#!/usr/bin/env python3
# /// block
# name = "f2-win"
# summary = "fast2's receive windows in an IEC edge ring: read margins, and windows where the C64 ran late (a stall)."
# effects = "read"
# example = ["--path", "$FIXTURES/ring.json"]
#
# [returns]
# keys = ["windows", "go", "hist", "stalls", "first_stalls"]
# doc = "windows: go edges found; go: the go store's 6510 address (of the two commonest at a DATA release, the one followed soonest by the drive); hist: per window, the signed cycles from its closest edge to a port read; stalls: windows where an edge met the 6510 at another address of rx's code than the same offset shows in most windows (the C64 was halted: a DMA); first_stalls: [window, block, window in block, offset, address, usual address]"
#
# [params]
# path = { type = "path", required = true, help = "JSON: [[word index, lines, 6510 address], ...] (fast2_hw --ring-out)" }
# first = { type = "int", default = 16, help = "cycles from the go store to the first port read" }
# byte = { type = "int", default = 42, help = "cycles a byte" }
# pairs = { type = "str", default = "0,10,21,31", help = "the four reads' offsets in a byte" }
# top = { type = "int", default = 12, help = "stalls to show" }
#
# [provenance]
# created = "2026-12-05"
# source = "local"
# ///
"""fast2 windows: the go edge is the C64 releasing DATA (its go store); 8 bytes follow at fixed cycles.
Lines: CLK 0x10, DATA 0x20, 1 released. Each edge carries the 6510's bus address in that cycle, so a
window whose edges meet the C64 at unusual addresses had the C64 halted inside it."""
import argparse
import collections
import json
import sys

DATA = 0x20


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", required=True)
    ap.add_argument("--first", type=int, default=16)
    ap.add_argument("--byte", type=int, default=42)
    ap.add_argument("--pairs", default="0,10,21,31")
    ap.add_argument("--top", type=int, default=12)
    a = ap.parse_args(argv)
    try:
        ring = json.load(open(a.path))
    except (OSError, ValueError) as e:
        print(json.dumps({"error": str(e)}))
        return 1
    pairs = [int(x) for x in a.pairs.split(",")]
    reads = [a.first + a.byte * b + p for b in range(8) for p in pairs]
    span = reads[-1] + 8
    rel = [k for k in range(1, len(ring) - 1) if ring[k][1] & DATA and not ring[k - 1][1] & DATA]
    if not rel:
        print(json.dumps({"error": "no DATA release"}))
        return 1
    cand = [p for p, _ in collections.Counter(ring[k][2] for k in rel).most_common(2)]
    soon = collections.Counter(ring[k][2] for k in rel if ring[k][2] in cand and ring[k + 1][0] - ring[k][0] < a.first)
    go = soon.most_common(1)[0][0] if soon else cand[0]
    win = []
    usual = collections.defaultdict(collections.Counter)
    for k in (k for k in rel if ring[k][2] == go):
        g, j, e = ring[k][0], k + 1, []
        while j < len(ring) and ring[j][0] - g <= span:
            e.append((ring[j][0] - g, ring[j][2]))
            j += 1
        win.append(e)
        for o, pc in e:
            usual[o][pc] += 1
    mode = {o: c.most_common(1)[0][0] for o, c in usual.items()}
    hist, stalls = collections.Counter(), []
    for w, e in enumerate(win):
        d = min((o - r for o, _ in e for r in reads), key=abs, default=None)
        if d is not None:
            hist[d] += 1
        for o, pc in e:
            u = mode[o]     # rx's own code only: stores and data reads elsewhere vary with the data
            if abs(pc - go) < 0x200 and abs(u - go) < 0x200 and pc != u:
                stalls.append([w, w // 33, w % 33, o, pc, u])
                break
    print(json.dumps({"windows": len(win), "go": go, "hist": dict(sorted(hist.items())),
                      "stalls": len(stalls), "first_stalls": stalls[:a.top]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
