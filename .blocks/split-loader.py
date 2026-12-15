#!/usr/bin/env python3
# /// block
# name = "split-loader"
# summary = "Extract the loader into its own repo: harness root, grafted history, path filter (repo-split.md 3)."
# effects = "exec"
# example = ["--out", "../loader-x", "--filter_repo", "git-filter-repo"]
# matches = ["filter-repo.{1,40}paths-from-file", "replace.{1,6}--graft"]
#
# [returns]
# keys = ["out", "start", "root", "commits", "merges", "roots", "branches", "tip_files"]
# doc = "start is the loader's start (parent of the first experiments/gcr commit), root the new root commit; commits and merges count the extracted history, roots must be 1; branches maps each extracted ref to its new tip; tip_files counts files at the first ref's tip"
#
# [params]
# out = { type = "str", help = "Directory for the new repo; must not exist" }
# src = { type = "str", default = ".", help = "Repo to extract from (read only: it is cloned)" }
# refs = { type = "str", default = "main loader/int", help = "Space-separated local branches whose loader history is kept" }
# start = { type = "str", default = "", help = "Override the loader's start commit" }
# paths = { type = "str", default = "", help = "File of filter-repo --paths-from-file lines; empty uses the list in this block" }
# filter_repo = { type = "str", default = "git-filter-repo", help = "git-filter-repo executable (pin its version: hashes depend on it)" }
# strip_trailers = { type = "bool", default = false, help = "Drop `Co-Authored-By: Claude ...` lines from messages (owner 2026-12-15: yes for the loader release)" }
# sign = { type = "bool", default = false, help = "Sign the root commit (the real extraction; the dry run leaves it unsigned)" }
#
# [provenance]
# created = "2026-12-15"
# source = "local"
# ///
"""Loader extraction per docs/design/repo-split.md section 3: root = the start's tree, graft, filter."""
import argparse
import json
import os
import subprocess
import sys
import tempfile

# Loader paths (P) and the harness carried into the loader repo (repo-split.md section 7).
PATHS = """\
experiments/gcr/
experiments/loader-poc/
regex:^docs/design/fast2
docs/dtb.md
tools/gcr.py
regex:^tools/test_gcr
tools/dtb.py
tools/test_dtb.py
tools/test_loadkit.py
regex:^tools/hw/(dtbhw|loadkit|loadtime|saverep|savetime|renum81|busscan|stockload|fmthw|probe81|romdump|bench_basic)\\.py$
tests/test_gcr_write.py
experiments/fmt/
docs/design/fast-format.md
regex:^\\.blocks/(hook-lbl|lt-cmds|wr-margin|dis65|chis-phases|iec-ring|hw-stream-probe)\\.py$
.blocks/config.toml
tools/vicetest.py
tools/ultimate.py
tools/fake_ultimate.py
tools/debugstream.py
tests/__init__.py
tests/test_d81_vice.py
tools/ci/
tools/with-lock
tools/setup-vice-roms.sh
"""
# Owner 2026-12-15: drop the model-naming co-author trailer lines from the published history.
STRIP = r"""
import re
return re.sub(rb"(?im)^co-authored-by: claude[^\n]*\n?", b"", message).rstrip(b"\n") + b"\n"
"""
ROOT_MSG = "test harness snapshot from breadbox (as of the loader's start)"


def git(*cmd, cwd, env=None, inp=None):
    r = subprocess.run(["git", *cmd], cwd=cwd, capture_output=True, text=True, env=env, input=inp)
    if r.returncode:
        raise RuntimeError(f"git {' '.join(cmd[:3])}: {r.stderr.strip()[:300]}")
    return r.stdout.strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--src", default=".")
    ap.add_argument("--refs", default="main loader/int")
    ap.add_argument("--start", default="")
    ap.add_argument("--paths", default="")
    ap.add_argument("--filter_repo", default="git-filter-repo")
    ap.add_argument("--sign", action="store_true")
    ap.add_argument("--strip_trailers", action="store_true")
    a = ap.parse_args()
    refs = a.refs.split()
    out = os.path.abspath(a.out)
    try:
        if os.path.exists(out):
            raise RuntimeError(f"{out} exists")
        git("clone", "-q", "--no-local", "--no-checkout", os.path.abspath(a.src), out, cwd=".")
        for r in refs:
            git("update-ref", f"refs/heads/{r}", f"refs/remotes/origin/{r}", cwd=out)
        git("remote", "remove", "origin", cwd=out)
        for t in git("tag", "-l", cwd=out).split():  # tags carry the whole upstream history
            git("tag", "-d", t, cwd=out)
        start = a.start or git("rev-parse", git("rev-list", "--reverse", "--topo-order", *refs, "--", "experiments/gcr", cwd=out).split()[0] + "^", cwd=out)
        # Root: the start's tree, dated as the start, so two runs give the same hash.
        env = dict(os.environ)
        for k, f in (("GIT_AUTHOR_DATE", "%ad"), ("GIT_COMMITTER_DATE", "%cd")):
            env[k] = git("log", "-1", f"--format={f}", "--date=raw", start, cwd=out)
        root = git("commit-tree", *(["-S"] if a.sign else []), f"{start}^{{tree}}", "-m", ROOT_MSG, cwd=out, env=env)
        newer = set(git("rev-list", *refs, f"^{start}", cwd=out).split())
        for line in git("rev-list", "--parents", *refs, f"^{start}", cwd=out).splitlines():
            c, *parents = line.split()
            if parents and all(p in newer for p in parents):
                continue
            new = list(dict.fromkeys(p if p in newer else root for p in parents)) or [root]
            git("replace", "--graft", c, *new, cwd=out)
        with tempfile.NamedTemporaryFile("w", suffix=".paths", delete=False) as f:
            f.write(open(a.paths).read() if a.paths else PATHS)
        cb = ["--message-callback", STRIP] if a.strip_trailers else []
        r = subprocess.run([a.filter_repo, "--force", "--quiet", "--paths-from-file", f.name, *cb, "--refs", *refs],
                           cwd=out, capture_output=True, text=True)
        os.unlink(f.name)
        if r.returncode:
            raise RuntimeError(f"filter-repo: {(r.stderr or r.stdout).strip()[:300]}")
        for rr in git("for-each-ref", "--format=%(refname)", "refs/replace", cwd=out).split():
            git("update-ref", "-d", rr, cwd=out)
        roots = git("rev-list", "--max-parents=0", *refs, cwd=out).split()
        res = {
            "out": out, "start": start[:12], "root": roots[0][:12] if roots else "",
            "commits": int(git("rev-list", "--count", *refs, cwd=out)),
            "merges": int(git("rev-list", "--count", "--merges", *refs, cwd=out)),
            "roots": len(roots),
            "branches": {r: git("rev-parse", "--short=12", r, cwd=out) for r in refs},
            "tip_files": len(git("ls-tree", "-r", "--name-only", refs[0], cwd=out).splitlines()),
        }
    except (RuntimeError, OSError, IndexError) as err:
        print(json.dumps({"error": str(err)}))
        sys.exit(1)
    print(json.dumps(res))


if __name__ == "__main__":
    main()
