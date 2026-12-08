#!/usr/bin/env python3
# /// block
# name = "lib-diff"
# summary = "Differential test of src/lib against a git ref under py65."
# effects = "exec"
# example = ["--base", "HEAD", "--values", "1009"]
#
# [returns]
# keys = ["cases", "mismatches", "first", "bytes"]
# doc = "mismatches counts cases where the tree differs from base in anything a caller can see; first holds up to 5; bytes is {object: [base, tree]} CODE+BSS of the objects that changed size"
#
# [params]
# base = { type = "str", required = false, help = "Git ref to compare with (default main)" }
# values = { type = "int", required = false, help = "Step through the 65536 dec_str inputs (1 = all)" }
#
# [provenance]
# created = "2026-12-08"
# source = "local"
#
# [stamp]
# verified = "8fdff63ec355"
# ///
"""For golfing src/lib: tools/test_lib_sim.py checks the contract, this checks that nothing else moved."""
import argparse
import io
import itertools
import json
import os
import random
import subprocess
import sys
import tarfile
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import asim  # noqa: E402
import libsim  # noqa: E402

STR = 0x80F0                      # strings cross a page
EXPORTED = (0x30, 0x31, 0x32, 0x33, 0x34, 0x35, 0x3A, 0x3B)       # lp1 lp2 lp3 lval


class Spy(libsim.MPU):
    """libsim's trace has no X/Y: note them at each syscall."""
    seen = []

    def step(self):
        super().step()
        if self.pc in asim.SYS:
            Spy.seen.append((self.x, self.y))
        return self


def cases(step):
    rnd = random.Random(7)
    s = lambda b: dict(a=STR & 0xFF, x=STR >> 8, mem={STR: b + b"\0"})
    for v in range(0, 65536, step):
        yield "dec_str", dict(a=v & 0xFF, x=v >> 8, c=v & 1)
    vals = [0, 1, 9, 10, 99, 100, 999, 1000, 9999, 10000, 65535] + rnd.sample(range(65536), 100)
    for v in vals:
        yield "print_dec", dict(a=v & 0xFF, x=v >> 8)
        for w in (0, 1, 2, 3, 4, 5, 6, 7, 12):
            yield "print_dec_w", dict(a=v & 0xFF, x=v >> 8, y=w)
    for w in (127, 128, 129, 200, 255):
        yield "print_dec_w", dict(a=5, y=w)
    for ch in range(256):
        for c in (0, 1):
            yield "print_hex", dict(a=ch, x=3, c=c)
            for name in ("putc", "eputc", "newline"):
                yield name, dict(a=ch, x=ch ^ 0x5A, y=9, c=c)
            yield "fputc", dict(a=ch, x=ch, y=1 + (ch & 7), c=c)  # y never equals the zp fill
        yield "parse_dec", s(bytes([ch]) if ch else b"")
        yield "parse_dec", s(b"12" + (bytes([ch]) if ch else b""))
    for n in range(1, 5):
        for t in itertools.product(b"019/:a ", repeat=n):
            yield "parse_dec", s(bytes(t))
    for _ in range(3000):
        yield "parse_dec", dict(s(bytes(rnd.choice(b"0123456789") for _ in range(rnd.randint(1, 12)))), c=rnd.randint(0, 1))
    for n in (253, 254, 255, 256):
        yield "parse_dec", s(b"7" * n)
    for n in range(0, 9):
        for t in itertools.product(b"/a", repeat=n):
            yield "basename", s(bytes(t))
    for n in (100, 254, 255):
        yield "basename", s(b"a" * n)
        yield "basename", s(b"a" * (n - 1) + b"/")
    for n in list(range(0, 20)) + [127, 128, 254, 255, 300]:
        for name in ("print", "eprint"):
            yield name, s(b"q" * n)
        yield "fprint", dict(s(b"q" * n), y=7)
    for argc in (1, 2, 5, 40, 127):
        argv = tuple("a%d" % i for i in range(argc))
        for i in range(256):
            yield "argn", dict(a=i, argv=argv, c=i & 1)


def view(name, r, regs):
    """What a caller can see. Pointers into the library's own buffers are compared as strings, not addresses."""
    dec = name in ("dec_str", "print_dec", "print_dec_w")
    v = {"out": r.out, "exit": r.exit,
         "sys": [(t[0], t[1], t[3], None if dec else x, y) for t, (x, y) in zip(r.trace, regs)]}
    if name == "dec_str":
        v["ret"] = (r.cstr(r.a | r.x << 8), r.y)
    elif name == "parse_dec":
        v["ret"] = (r.c, r.a, r.x, r.y, r.n, r.z) if not r.c else (r.c, r.a, r.y)
    elif name == "argn":
        v["ret"] = (r.c, r.a, r.x, r.n, r.z) if not r.c else (r.c, r.a)          # Y is not promised
    elif name == "basename":
        v["ret"] = (r.a, r.x)
    else:
        v["ret"] = (r.a, None if dec else r.x, r.y, r.c)
    return v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="main")
    ap.add_argument("--values", type=int, default=1)
    args = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        tar = subprocess.run(["git", "-C", ROOT, "archive", args.base, "src/lib", "include"],
                             check=True, capture_output=True).stdout
        tarfile.open(fileobj=io.BytesIO(tar)).extractall(os.path.join(tmp, "tree"), filter="data")
        old = libsim.Lib(os.path.join(tmp, "tree"), os.path.join(tmp, "old"))
        new = libsim.Lib(ROOT, os.path.join(tmp, "new"))
        libsim.MPU = Spy
        n, bad = 0, []
        for name, kw in cases(args.values):
            n += 1
            got = []
            for lib in (old, new):
                Spy.seen = []
                r = lib.call(name, **kw)
                got.append((r, view(name, r, Spy.seen)))
            (a, va), (b, vb) = got
            more = set(b.clobbered) - set(a.clobbered)
            skip = (0x30, 0x31) if name.startswith("print_dec") else ()          # lp1 = the digits' address
            zp = [z for z in b.clobbered if z in EXPORTED and z not in skip and a.mem[z] != b.mem[z]]
            if name == "parse_dec":                                              # tail reads lval after it
                zp += [z for z in (0x3A, 0x3B) if not a.c and a.mem[z] != b.mem[z]]
            if va != vb or more or zp:
                diff = {k: [repr(va[k]), repr(vb[k])] for k in va if va[k] != vb[k]}
                bad.append({"case": name, "in": repr(kw)[:120], "diff": diff, "more_zp": sorted(more), "zp": zp})
        sizes = {}
        for obj in sorted(f for f in os.listdir(os.path.join(tmp, "new")) if f.endswith(".o") and f != "stub.o"):
            pair = []
            for d in ("old", "new"):
                out = subprocess.run(["od65", "--dump-segsize", os.path.join(tmp, d, obj)],
                                     check=True, capture_output=True, text=True).stdout.split()
                pair.append(sum(int(out[i + 1]) for i, w in enumerate(out) if w in ("CODE:", "RODATA:", "DATA:", "BSS:")))
            if pair[0] != pair[1]:
                sizes[obj[:-2]] = pair
    print(json.dumps({"cases": n, "mismatches": len(bad), "first": bad[:5], "bytes": sizes}))
    sys.exit(0)


if __name__ == "__main__":
    main()
