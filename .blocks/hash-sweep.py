#!/usr/bin/env python3
# /// block
# name = "hash-sweep"
# summary = "Rewrite commit hashes cited in text files from an old-to-new map, keeping each citation length."
# effects = "exec"
# example = ["--map", "docs/history-map-2026-12-16.tsv", "--paths", "docs CLAUDE.md README.md", "--dry"]
# matches = ["old\\\\tnew\\\\tsubject"]
#
# [returns]
# keys = ["files", "changed", "refs", "per_file"]
# doc = "files scanned, changed files, refs rewritten; per_file maps up to 30 changed files to their counts"
#
# [params]
# map = { type = "path", required = true, help = "TSV with a header and old, new columns (full hashes)" }
# paths = { type = "str", required = true, help = "Space-separated files or directories (directories: tracked text files under them via git ls-files, else a walk)" }
# skip = { type = "str", default = "", help = "Space-separated file paths to leave alone (the map itself)" }
# dry = { type = "bool", default = false, help = "Count only; write nothing" }
# ///
"""A token is rewritten when it is whole-word lowercase hex of 7 to 40 characters and a prefix of exactly one old
hash in the map; a token that also prefixes a new hash is left (it is already new)."""
import argparse
import json
import os
import re
import subprocess
import sys


def files_under(p):
    if os.path.isfile(p):
        return [p]
    r = subprocess.run(["git", "ls-files", "-z", p], capture_output=True, text=True)
    fs = [f for f in r.stdout.split("\0") if f] if r.returncode == 0 else []
    if not fs:
        fs = [os.path.join(d, f) for d, _, n in os.walk(p) for f in n]
    return fs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", required=True)
    ap.add_argument("--paths", required=True)
    ap.add_argument("--skip", default="")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    pairs = [ln.rstrip("\n").split("\t")[:2] for ln in open(a.map, encoding="utf-8").readlines()[1:] if ln.strip()]
    olds, news = [o for o, _ in pairs], [n for _, n in pairs]
    m = dict(pairs)
    skip = {os.path.normpath(s) for s in a.skip.split()}
    hexw = re.compile(r"\b[0-9a-f]{7,40}\b")
    nfile, per = 0, {}

    def sub(t):
        x = t.group(0)
        hit = [o for o in olds if o.startswith(x)]
        if len(hit) != 1 or any(n.startswith(x) for n in news):
            return x
        sub.n += 1
        return m[hit[0]][:len(x)]

    for p in a.paths.split():
        for f in files_under(p):
            if os.path.normpath(f) in skip:
                continue
            try:
                s = open(f, encoding="utf-8").read()
            except (UnicodeDecodeError, OSError):
                continue
            nfile += 1
            sub.n = 0
            s2 = hexw.sub(sub, s)
            if sub.n:
                per[f] = sub.n
                if not a.dry:
                    with open(f, "w", encoding="utf-8") as fh:
                        fh.write(s2)
    print(json.dumps({"files": nfile, "changed": len(per), "refs": sum(per.values()),
                      "per_file": dict(sorted(per.items(), key=lambda kv: -kv[1])[:30])}))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:                              # noqa: BLE001
        print(json.dumps({"error": str(e)}))
        sys.exit(1)
