#!/usr/bin/env python3
# /// block
# name = "iec-ring"
# summary = "Summarise an IEC edge ring (debugstream.Watch ring, hw4 --ring-out): span in seconds, edges per line, the last edges with the 6510 address."
# effects = "read"
# example = ["--path", "$FIXTURES/ring.json", "--tail", "8"]
#
# [returns]
# keys = ["parts", "span_s", "tail"]
# doc = "parts: per list in the file (first, last): edges, word span, changes per line (CLK, DATA, ATN), changes at addresses outside --host (foreign: another device's doing or the 6510 idling); span_s: first list's first edge to last list's last edge; tail: the last --tail edges of the last list as [words since the previous edge, lines CLK/DATA/ATN as 1 released, 6510 address]"
#
# [params]
# path = { type = "path", required = true, help = "JSON: lists of [word index, lines, 6510 address]" }
# tail = { type = "int", default = 24, help = "edges to show from the end" }
# khz = { type = "float", default = 985.248, help = "6510 clock in kHz (1022.727 NTSC)" }
# host = { type = "str", default = "", help = "comma-separated hex addresses of the host's own bus stores (stores land a cycle before the next opcode: give the address seen)" }
#
# [provenance]
# created = "2026-11-30"
# source = "local"
# ///
"""IEC edge ring summary: who moved which line when, without dumping the ring."""
import argparse
import json
import sys

LN = (("CLK", 0x10), ("DATA", 0x20), ("ATN", 0x40))


def part(edges, host):
    ch = {n: 0 for n, _ in LN}
    foreign = {n: 0 for n, _ in LN}
    for (_, a, _), (_, b, pc) in zip(edges, edges[1:]):
        for n, m in LN:
            if (a ^ b) & m:
                ch[n] += 1
                if host and pc not in host:
                    foreign[n] += 1
    span = edges[-1][0] - edges[0][0] if edges else 0
    return {"edges": len(edges), "words": span, "changes": ch, "foreign": foreign if host else None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", required=True)
    ap.add_argument("--tail", type=int, default=24)
    ap.add_argument("--khz", type=float, default=985.248)
    ap.add_argument("--host", default="")
    a = ap.parse_args()
    try:
        with open(a.path) as f:
            o = json.load(f)
    except (OSError, ValueError) as e:
        print(json.dumps({"error": str(e)}))
        return 1
    lists = {k: v for k, v in o.items() if isinstance(v, list) and v and isinstance(v[0], list)}
    if not lists:
        print(json.dumps({"error": "no edge lists in %s" % a.path}))
        return 1
    host = {int(x, 16) for x in a.host.split(",") if x}
    names = list(lists)
    lo, hi = lists[names[0]][0][0], lists[names[-1]][-1][0]
    last = lists[names[-1]]
    tail = [[e[0] - p[0], "%d%d%d" % tuple(int(bool(e[1] & m)) for _, m in LN), "%04x" % e[2]]
            for p, e in zip(last[-a.tail - 1:], last[-a.tail:])]
    out = {"parts": {k: part(v, host) for k, v in lists.items()}, "span_s": round((hi - lo) / a.khz / 1000, 2),
           "tail": tail}
    out.update({k: v for k, v in o.items() if k not in lists})
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
