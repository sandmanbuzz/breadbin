#!/usr/bin/env python3
# /// block
# name = "f2-win"
# summary = "Margins of fast2's receive windows in an IEC edge ring: how far each drive edge lands from the C64's port reads."
# effects = "read"
# example = ["--path", "$FIXTURES/ring.json"]
#
# [returns]
# keys = ["windows", "reads", "hist", "worst"]
# doc = "windows: go edges found; reads: port reads modelled; hist: signed cycles from each read to the nearest line change within --span (edge minus read, -span..span); worst: the --top windows with the closest edge to a read, as [go word index, byte, pair, edge minus read]"
#
# [params]
# path = { type = "path", required = true, help = "JSON: [[word index, lines, 6510 address], ...] (fast2_hw --ring-out)" }
# first = { type = "int", default = 17, help = "cycles from the go store to the first port read" }
# byte = { type = "int", default = 42, help = "cycles a byte" }
# pairs = { type = "str", default = "0,10,21,31", help = "the four reads' offsets in a byte" }
# span = { type = "int", default = 6, help = "edges this close to a read count as near" }
# top = { type = "int", default = 12, help = "worst windows to show" }
#
# [provenance]
# created = "2026-12-05"
# source = "local"
# ///
"""fast2 window margins: the go edge is the C64 releasing DATA right after the drive released CLK (ready)
while DATA was held (busy); the eight bytes follow at fixed cycles. Lines: CLK 0x10, DATA 0x20, 1 released."""
import argparse
import json
import sys

CLK, DATA = 0x10, 0x20


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", required=True)
    ap.add_argument("--first", type=int, default=17)
    ap.add_argument("--byte", type=int, default=42)
    ap.add_argument("--pairs", default="0,10,21,31")
    ap.add_argument("--span", type=int, default=6)
    ap.add_argument("--top", type=int, default=12)
    a = ap.parse_args(argv)
    try:
        ring = json.load(open(a.path))
    except (OSError, ValueError) as e:
        print(json.dumps({"error": str(e)}))
        return 1
    pairs = [int(x) for x in a.pairs.split(",")]
    reads = [a.first + a.byte * b + p for b in range(8) for p in pairs]
    end = reads[-1] + a.span + 1
    idx = [e[0] for e in ring]
    hist = {d: 0 for d in range(-a.span, a.span + 1)}
    wins, nreads, worst = 0, 0, []
    for k in range(1, len(ring)):
        i0, l0, _ = ring[k - 1]
        i1, l1, _ = ring[k]
        p = ring[k - 2][1] if k >= 2 else l0
        # ready: CLK rose with DATA held; go: DATA rose next, CLK still released
        if not (l1 & DATA and not l0 & DATA and l1 & CLK and l0 & CLK and not p & CLK):
            continue
        go = i1
        ch = []
        j = k + 1
        while j < len(ring) and ring[j][0] <= go + end:
            ch.append(ring[j][0] - go)
            j += 1
        wins += 1
        best = None
        for n, r in enumerate(reads):
            nreads += 1
            near = [c - r for c in ch if abs(c - r) <= a.span]
            if near:
                d = min(near, key=abs)
                hist[d] += 1
                if best is None or abs(d) < abs(best[3]):
                    best = [go, n // len(pairs), n % len(pairs), d]
        if best:
            worst.append(best)
    worst.sort(key=lambda w: abs(w[3]))
    print(json.dumps({"windows": wins, "reads": nreads, "hist": hist, "worst": worst[:a.top]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
