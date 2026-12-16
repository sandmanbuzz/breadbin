#!/usr/bin/env python3
# /// block
# name = "strip-trailers"
# summary = "Replay base..head dropping matching message lines, remapping cited hashes; same trees; no ref moved."
# effects = "exec"
# example = ["--base", "origin/main", "--head", "main", "--map", "docs/history-map.tsv", "--sign"]
# matches = ["commit-tree.{1,40}-S", "Co-Authored-By: Claude"]
#
# [returns]
# keys = ["commits", "merges", "msgs_stripped", "hash_refs_remapped", "new_head", "head_tree_equal", "checked", "bad", "left", "map"]
# doc = "new_head is the replayed head (no ref moved); checked counts pairs verified (same tree, author, committer, parent count; signature G when --sign); bad lists failures (first 8); left counts lines still matching the pattern in the new range"
#
# [params]
# base = { type = "str", required = true, help = "Exclusive base: commits reachable from it keep their hashes" }
# head = { type = "str", required = true, help = "Tip to replay" }
# map = { type = "path", required = true, help = "Write old<TAB>new<TAB>subject per replayed commit (oldest first)" }
# pattern = { type = "str", default = "^Co-Authored-By: Claude.*$", help = "Whole-line regex (case-insensitive) dropped from messages" }
# seed = { type = "path", default = "", help = "A map TSV from an earlier run: parents found in it are replaced (rebase a branch onto the rewritten history)" }
# sign = { type = "bool", default = false, help = "Sign each new commit (commit-tree -S); off for a dry run" }
#
# [provenance]
# created = "2026-12-16"
# source = "local"
# ///
"""History rewrite of messages only: every tree, author, committer and date is kept; references to replayed
commits inside messages (whole-word hex, 7+ chars, a unique prefix of one replayed commit) become the new hash
at the same length. Merges keep their parents' order. Nothing outside the object store changes."""
import argparse
import json
import os
import re
import subprocess
import sys


def git(*a, inp=None, env=None):
    r = subprocess.run(["git", *a], input=inp, capture_output=True, text=True, env=env)
    if r.returncode:
        raise RuntimeError(f"git {a[0]}: {r.stderr.strip()[:300]}")
    return r.stdout


def parse(h):
    raw = git("cat-file", "commit", h)
    head, msg = raw.split("\n\n", 1)
    hd, cur = {"parent": []}, None
    for ln in head.split("\n"):
        if ln.startswith(" "):
            continue                                    # gpgsig continuation
        k, v = ln.split(" ", 1)
        if k == "parent":
            hd["parent"].append(v)
        elif k in ("tree", "author", "committer"):
            hd[k] = v
        elif k != "gpgsig":
            raise RuntimeError(f"{h}: header {k} not handled")
    return hd, msg


def ident(v):
    m = re.fullmatch(r"(.*) <(.*)> (\d+ [+-]\d{4})", v)
    return m.group(1), m.group(2), m.group(3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--head", required=True)
    ap.add_argument("--map", required=True)
    ap.add_argument("--pattern", default=r"^Co-Authored-By: Claude.*$")
    ap.add_argument("--seed", default="")
    ap.add_argument("--sign", action="store_true")
    a = ap.parse_args()
    pat = re.compile(a.pattern, re.I | re.M)
    olds = git("rev-list", "--reverse", "--topo-order", f"{a.base}..{a.head}").split()
    new, rows, nstrip, nref, nmerge = {}, [], 0, 0, 0
    hexw = re.compile(r"\b[0-9a-f]{7,40}\b")
    seed = dict(ln.split("\t")[:2] for ln in open(a.seed, encoding="utf-8").read().splitlines()[1:] if ln) if a.seed else {}

    def remap(m):
        nonlocal nref
        t = m.group(0)
        hits = [o for o in olds if o.startswith(t)] or [o for o in seed if o.startswith(t)]
        tgt = new.get(hits[0]) or seed.get(hits[0]) if len(hits) == 1 else None
        if not tgt:
            return t
        nref += 1
        return tgt[:len(t)]

    for o in olds:
        hd, msg = parse(o)
        m2 = pat.sub("", msg)
        if m2 != msg:
            nstrip += 1
            m2 = re.sub(r"\n{3,}", "\n\n", m2).rstrip() + "\n"
        m2 = hexw.sub(remap, m2)
        an, ae, ad = ident(hd["author"])
        cn, ce, cd = ident(hd["committer"])
        env = dict(os.environ, GIT_AUTHOR_NAME=an, GIT_AUTHOR_EMAIL=ae, GIT_AUTHOR_DATE=ad,
                   GIT_COMMITTER_NAME=cn, GIT_COMMITTER_EMAIL=ce, GIT_COMMITTER_DATE=cd)
        ps = [new.get(p, seed.get(p, p)) for p in hd["parent"]]
        nmerge += len(ps) > 1
        args = ["commit-tree", hd["tree"], *sum((["-p", p] for p in ps), [])] + (["-S"] if a.sign else [])
        new[o] = git(*args, inp=m2, env=env).strip()
        rows.append((o, new[o], m2.split("\n", 1)[0]))

    bad, checked = [], 0
    for o, n, _ in rows:                                # verify every pair
        ho, _ = parse(o)
        hn, mn = parse(n)
        ok = (ho["tree"] == hn["tree"] and ho["author"] == hn["author"] and ho["committer"] == hn["committer"]
              and len(ho["parent"]) == len(hn["parent"]) and not pat.search(mn))
        if ok and a.sign:
            ok = git("log", "-1", "--format=%G?", n).strip() == "G"
        checked += 1
        if not ok:
            bad.append(o[:12])
    left = sum(len(pat.findall(parse(n)[1])) for _, n, _ in rows)
    with open(a.map, "w") as f:
        f.write("old\tnew\tsubject\n")
        for o, n, s in rows:
            f.write(f"{o}\t{n}\t{s}\n")
    nh = new[olds[-1]] if olds else git("rev-parse", a.head).strip()
    print(json.dumps({"commits": len(rows), "merges": nmerge, "msgs_stripped": nstrip, "hash_refs_remapped": nref,
                      "new_head": nh, "head_tree_equal": parse(nh)[0]["tree"] == parse(git("rev-parse", a.head).strip())[0]["tree"],
                      "checked": checked, "bad": bad[:8], "left": left, "map": a.map}))
    return 1 if bad or left else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:                              # noqa: BLE001
        print(json.dumps({"error": str(e)}))
        sys.exit(1)
