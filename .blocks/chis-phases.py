#!/usr/bin/env python3
# /// block
# name = "chis-phases"
# summary = "Where a VICE CPU history (chis lines with clocks) spent its cycles: totals per address range and a timeline of phases."
# effects = "read"
# example = ["--path", "chis.txt", "--ranges", "rx=042e-0480 blk=0303-034a job=0146-01ba gcr=f6d0-f7e6"]
#
# [returns]
# keys = ["span", "totals", "phases"]
# doc = "span: cycles from first to last line; totals: cycles per range name (unmatched under 'other', ROM $C000+ under 'rom'); phases: [start offset, cycles, name] runs of at least --min cycles, at most --limit of them"
#
# [params]
# path = { type = "path", required = true, help = "chis output: lines '.8:ADDR ... CLOCK' (any prefix before '.8:' is dropped)" }
# ranges = { type = "str", default = "", help = "Space-separated name=lo-hi (hex, hi exclusive); first match wins" }
# min = { type = "int", default = 300, help = "Shortest phase run listed, in cycles" }
# limit = { type = "int", default = 60, help = "Phases listed at most" }
#
# [provenance]
# created = "2026-12-09"
# source = "local"
# ///
"""Profile a drive (or C64) CPU history taken with the VICE monitor's chis: cycles per named address range."""
import argparse
import json
import re
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", required=True)
    ap.add_argument("--ranges", default="")
    ap.add_argument("--min", type=int, default=300)
    ap.add_argument("--limit", type=int, default=60)
    a = ap.parse_args()
    rng = []
    try:
        for r in a.ranges.split():
            n, span = r.split("=")
            lo, hi = span.split("-")
            rng.append((n, int(lo, 16), int(hi, 16)))
        rows = []
        with open(a.path, errors="replace") as f:
            for ln in f:
                m = re.search(r"\.[0-9a-zA-Z]+:([0-9a-fA-F]{4})\s.*\s(\d+)\s*$", ln)
                if m:
                    rows.append((int(m.group(1), 16), int(m.group(2))))
    except (OSError, ValueError) as e:
        print(json.dumps({"error": str(e)}))
        return 1
    if len(rows) < 2:
        print(json.dumps({"error": "fewer than two history lines with clocks"}))
        return 1

    def name(addr):
        for n, lo, hi in rng:
            if lo <= addr < hi:
                return n
        return "rom" if addr >= 0xC000 else "other"

    t0 = rows[0][1]
    tot, phases = {}, []
    cur, start = name(rows[0][0]), t0
    for (addr, c), (_, c2) in zip(rows, rows[1:]):
        n = name(addr)
        tot[n] = tot.get(n, 0) + c2 - c
        if n != cur:
            if c - start >= a.min:
                phases.append([start - t0, c - start, cur])
            cur, start = n, c
    if rows[-1][1] - start >= a.min:
        phases.append([start - t0, rows[-1][1] - start, cur])
    print(json.dumps({"span": rows[-1][1] - t0, "totals": tot, "phases": phases[-a.limit:]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
