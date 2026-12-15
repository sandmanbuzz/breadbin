#!/usr/bin/env python3
# /// block
# name = "hist-audit"
# summary = "Audit a whole history before publishing: identities, model ids in messages, leaks in every blob."
# effects = "exec"
# example = ["--repo", "../loader-x"]
# matches = ["log.{1,20}--all.{1,20}%ae", "cat-file.{1,6}--batch"]
#
# [returns]
# keys = ["patterns", "commits", "identities", "bad_identities", "msg_hits", "msg_count", "blob_hits", "blob_count", "blobs_scanned", "clean"]
# doc = "bad_identities are author/committer identities not matching --allow (all of them, at most 10); msg_hits up to 10 {commit, kind, text}; blob_hits up to 10 {path, kind, text}; the counts are totals; patterns are leak-scan's generic kinds plus the owner's patterns file found as leak-scan finds it; patterns says which set ran; binary blobs are skipped"
#
# [params]
# repo = { type = "str", default = ".", help = "Repo whose history (all refs) is audited" }
# allow = { type = "str", default = "^sandmanbuzz <344811358[+]sandmanbuzz@users[.]noreply[.]github[.]com>$", help = "Regex an identity must match" }
#
# [provenance]
# created = "2026-12-15"
# source = "local"
# ///
"""Everything a published history would expose, checked once: who, what messages say, every blob ever."""
import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys

MAX = 10
HERE = os.path.dirname(os.path.abspath(__file__))
GENERIC = [
    ("home-path", r"[/]Users[/][A-Za-z]"),
    ("tmp-path", r"[/]tmp[/]claude|[/]var[/]folders[/]"),
    ("ipv4", r"\b(10|192[.]168|172[.](1[6-9]|2[0-9]|3[01]))[.][0-9]{1,3}[.][0-9]{1,3}([.][0-9]{1,3})?\b"),
    ("local-host", r"[A-Za-z0-9-][.]local\b"),
]
MODEL = ("model-id", r"(?i)\bclaude[- ](opus|sonnet|haiku|fable)\b|\bclaude-(opus|sonnet|haiku|fable)-\d|co-authored-by: claude")


def kinds():
    """leak-scan's own lookup of the owner's patterns, so the two blocks cannot drift."""
    spec = importlib.util.spec_from_file_location("leak_scan", os.path.join(HERE, "leak-scan.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    own = mod.local_kinds()
    return [(k, re.compile(p)) for k, p in GENERIC + own], bool(own)


def git(*cmd, repo):
    return subprocess.run(["git", *cmd], cwd=repo, capture_output=True, check=True).stdout


def scan(text, ks):
    for k, p in ks:
        m = p.search(text)
        if m:
            s = max(0, m.start() - 30)
            return k, text[s:s + 80].replace("\n", " ")
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=".")
    ap.add_argument("--allow", default=r"^sandmanbuzz <344811358[+]sandmanbuzz@users[.]noreply[.]github[.]com>$")
    a = ap.parse_args()
    try:
        ks, owned = kinds()
        ok = re.compile(a.allow)
        ids = set(git("log", "--all", "--format=%an <%ae>%n%cn <%ce>", repo=a.repo).decode().splitlines())
        bad = sorted(i for i in ids if i and not ok.search(i))
        msgs = git("log", "--all", "--format=%H%x00%B%x01", repo=a.repo).decode(errors="replace").split("\x01")
        mh = []
        for m in msgs:
            if "\x00" not in m:
                continue
            c, body = m.strip().split("\x00", 1)
            hit = scan(body, ks + [(MODEL[0], re.compile(MODEL[1]))])
            if hit:
                mh.append({"commit": c[:12], "kind": hit[0], "text": hit[1]})
        objs = {}
        for line in git("rev-list", "--all", "--objects", repo=a.repo).decode().splitlines():
            sha, _, path = line.partition(" ")
            if path:
                objs.setdefault(sha, path)
        inp = "".join(f"{s}\n" for s in objs).encode()
        raw = subprocess.run(["git", "cat-file", "--batch"], cwd=a.repo, input=inp, capture_output=True, check=True).stdout
        bh, n, i = [], 0, 0
        while i < len(raw):
            nl = raw.index(b"\n", i)
            sha, typ, size = raw[i:nl].decode().split()
            data = raw[nl + 1:nl + 1 + int(size)]
            i = nl + 2 + int(size)
            if typ != "blob" or b"\0" in data[:8000]:
                continue
            n += 1
            hit = scan(data.decode(errors="replace"), ks)
            if hit:
                bh.append({"path": objs[sha], "kind": hit[0], "text": hit[1]})
    except (subprocess.CalledProcessError, OSError, ValueError) as err:
        print(json.dumps({"error": str(getattr(err, "stderr", b"") or err)[:300]}))
        sys.exit(1)
    print(json.dumps({
        "patterns": "owner" if owned else "generic only", "commits": int(git("rev-list", "--all", "--count", repo=a.repo)), "identities": len(ids),
        "bad_identities": bad[:MAX], "msg_count": len(mh), "msg_hits": mh[:MAX],
        "blob_count": len(bh), "blob_hits": bh[:MAX], "blobs_scanned": n,
        "clean": not (bad or mh or bh),
    }))


if __name__ == "__main__":
    main()
