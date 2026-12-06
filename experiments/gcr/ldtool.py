"""ldtool: builds ld.s, the standalone loader (fast2.md, "Standalone loader (lane B, 2026-12-06)"), and a
D64 that holds it and the file it loads. Lab code (experiments/gcr).

  python3 experiments/gcr/ldtool.py --blocks 120 --out build/ld.d64 [--bench] [--file x.prg --name X]

The drive side is test_gcr_write.Srv5's build (boot.s, srv5 and kr's tables as one record stream), the
host side h4.s with LDR, BHOOK, W2 and KRS. The file's T/S chain goes into the loader (M1a: the sector
list is embedded; lane A's directory walk replaces it). The image is allocated as the DOS would (the
track nearest 18 first, interleave 10), the file first, then LD, LD first in the directory (autostart).
The loader is assembled at RG 14; its RG 15 sites are checked against an RG 15 assembly of the same."""
import argparse
import json
import os
import random
import re
import subprocess
import sys
import tempfile

LAB = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(LAB))
sys.path.insert(0, LAB)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import gcr  # noqa: E402
import gen_tabs  # noqa: E402

UT1 = 0xCA00
ID = b"LD"


def d64_offset(t, s):
    return (sum(gcr.sectors(x) for x in range(1, t)) + s) * 256


class D64:
    """A blank 35-track D64 and the DOS's allocation: a new file starts on the free track nearest 18
    (17, 19, 16, 20, ...), then keeps the direction; interleave 10 with the DOS's wrap (less one)."""
    IL = 10

    def __init__(self, name=b"LDLAB", ident=ID, reserve=()):
        """reserve: tracks marked used (empty) first, to place a file in other zones."""
        from test_gcr_write import blank_d64
        self.img = bytearray(blank_d64(name, ident))
        self.free = {t: set() if t in reserve else set(range(gcr.sectors(t))) - ({0, 1} if t == 18 else set())
                     for t in range(1, 36)}
        self.dirs = []

    def _next_track(self, t, down):
        order = list(range(t - 1, 0, -1)) + list(range(19, 36)) if down else list(range(t + 1, 36)) + list(range(17, 0, -1))
        for x in order:
            if self.free[x]:
                return x
        raise RuntimeError("disk full")

    def alloc(self, n):
        t = next(x for d in range(1, 18) for x in (18 - d, 18 + d) if 1 <= x <= 35 and self.free[x])
        down, s, chain = t < 18, 0, []
        for _ in range(n):
            if not self.free[t]:
                t = self._next_track(t, down)
                down = t < 18
                s = 0
            ns = gcr.sectors(t)
            s = s % ns
            while s not in self.free[t]:
                s = (s + 1) % ns
            self.free[t].discard(s)
            chain.append((t, s))
            s += self.IL
            if s >= ns:
                s -= ns
                if s:
                    s -= 1
        return chain

    def write(self, name, data, chain):
        """data: the file's bytes (a PRG's load address included) over chain."""
        blocks = [data[i:i + 254] for i in range(0, len(data), 254)]
        assert len(blocks) == len(chain)
        for k, (t, s) in enumerate(chain):
            b = blocks[k]
            link = chain[k + 1] if k + 1 < len(chain) else (0, len(b) + 1)
            o = d64_offset(t, s)
            self.img[o:o + 256] = bytes(link) + b + bytes(254 - len(b))
        self.dirs.append((name, chain[0], len(chain)))

    def finish(self):
        o = d64_offset(18, 0)
        for t in range(1, 36):
            bits = sum(1 << s for s in self.free[t])
            self.img[o + 4 * t:o + 4 * t + 4] = bytes([len(self.free[t]), bits & 255, bits >> 8 & 255, bits >> 16])
        assert len(self.dirs) <= 8
        d = d64_offset(18, 1)
        for i, (name, (t, s), n) in enumerate(self.dirs):
            e = bytearray(32)
            e[2:5] = bytes([0x82, t, s])
            e[5:21] = name.ljust(16, b"\xa0")
            e[30:32] = bytes([n & 255, n >> 8])
            self.img[d + 32 * i:d + 32 * i + 32] = e
        self.img[d:d + 2] = b"\x00\xff"
        return bytes(self.img)


def test_file(blocks, seed=1):
    """A PRG at $0801 of exactly `blocks` blocks: 10 SYS2061, code that sets $03FC to $A5 and returns
    (RUN of it ends at READY), then seeded random bytes."""
    stub = bytes([0x0b, 0x08, 0x0a, 0x00, 0x9e]) + b"2061" + bytes([0, 0, 0])
    code = bytes([0xa9, 0xa5, 0x8d, 0xfc, 0x03, 0x60])
    body = stub + code
    n = blocks * 254 - 2 - 100       # the last block a bit short of full
    rnd = random.Random(seed)
    body += bytes(rnd.randrange(256) for _ in range(n - len(body)))
    return bytes([0x01, 0x08]) + body


def labels_of(path):
    out = {}
    with open(path) as f:
        for ln in f:
            m = re.match(r"al ([0-9A-F]{6}) \.(\S+)", ln)
            if m:
                out[m.group(2)] = int(m.group(1), 16)
    return out


def assemble(tmp, defs):
    obj, bin_, lbl, cfg = (os.path.join(tmp, "ld." + e) for e in ("o", "bin", "lbl", "cfg"))
    with open(cfg, "w") as f:
        f.write("MEMORY { M: start=$0000, size=$10000, file=%O; }\nSEGMENTS { CODE: load=M, type=rw; }\n")
    subprocess.run(["ca65", "-g", "-I", tmp, "-I", LAB, "--bin-include-dir", tmp] + ["-D" + d for d in defs] +
                   [os.path.join(LAB, "ld.s"), "-o", obj], check=True)
    subprocess.run(["ld65", "-C", cfg, obj, "-o", bin_, "-Ln", lbl], check=True)
    with open(bin_, "rb") as f:
        return f.read(), labels_of(lbl)


def drive_side():
    """test_gcr_write.Srv5's build: (boot.s, the record stream: tables and srv5, JSR dr, JSR start)."""
    import test_gcr_write as tw
    c = tw.Srv5("test_boot_and_read").build()
    return c["boot"], c["imga"] + c["imgb"]


def build(prg, name=b"X", bench=False, rbase=None, ldname=b"LD", bad=None, reserve=(), nostart=False):
    """prg: the file (load address first). bad: a block whose sector the loader is told wrong (a free
    sector on its track: the fallback's test). reserve: tracks the D64 marks used first.
    nostart: drop the stream's last record (JSR srv5's start): boot.s waits for more, no session (the test of reason 3). Returns {prg, d64, labels, chain, rbase, ...}."""
    load = prg[0] | prg[1] << 8
    assert len(prg) >= 3, "ld: a PRG with no byte after its load address"
    nblk = (len(prg) + 253) // 254
    lastb = len(prg) - 254 * (nblk - 1) + 1          # the last block's last used index (its link's sector)
    end = load + len(prg) - 2
    disk = D64(reserve=reserve)
    chain = disk.alloc(nblk)
    disk.write(name, prg, chain)
    boot, img = drive_side()
    if nostart:
        assert img[-3:] == bytes([1, 0, 0]), "ld: the stream's last record is not JSR $0100"
        img = img[:-3]
    g = gen_tabs
    q = [0, 0, g.rd_perm(0), 0] + [0] * 21
    x = 0xA5
    for v in q:
        x ^= v
    qframe = bytes(q + [x])
    with tempfile.TemporaryDirectory() as tmp:
        g.write_rx(os.path.join(tmp, "rxtab.inc"), g.SND_KR)
        with open(os.path.join(tmp, "ld_boot.bin"), "wb") as f:
            f.write(boot)
        with open(os.path.join(tmp, "ld_img.bin"), "wb") as f:
            f.write(img)
        with open(os.path.join(tmp, "ldres.inc"), "w") as f:
            f.write("ct: .byte %s\n" % ",".join(str(t) for t, _ in chain))
            cs = [s for _, s in chain]
            if bad is not None:
                t = chain[bad][0]
                cs[bad] = min(disk.free[t])
            f.write("cs: .byte %s\n" % ",".join(str(s) for s in cs))
            f.write("perm: .byte %s\n" % ",".join(str(g.rd_perm(i)) for i in range(43)))
            f.write("qframe: .byte %s\n" % ",".join(str(b) for b in qframe))
            f.write("name: .byte %s\n" % ",".join(str(b) for b in name))

        def cfg(rb):
            with open(os.path.join(tmp, "ldcfg.inc"), "w") as f:
                f.write("RBASE = $%04x\nFILE_N = %d\nFILE_L = $%04x\nFILE_E = $%04x\nFILE_LB = %d\n"
                        "NAMEN = %d\nSEED = $a5\n" % (rb, nblk, load, end, lastb, len(name)))
                if bench:
                    f.write("BENCH = 1\n")
        cfg(0xC000)                                     # a first pass for the size
        code, lb = assemble(tmp, ("SIZE",))
        size = lb["rend"] - 0xC000
        if rbase is None:
            rbase = 0xC000 if 0xC000 + size <= UT1 else (UT1 - size) & 0xFF00
        cfg(rbase)
        code, lb = assemble(tmp, ())
        code15, lb15 = assemble(tmp, ("RG=15",))
    # the RG 15 sites: the patched RG 14 build must be the RG 15 build
    patched = bytearray(code)
    base = lb["resld"] - 0x07FF
    for r, xv in (("rg1", 0x37), ("rg2", 0x3F), ("rg3", 0x37), ("rg4", 0x3F)):
        o = base + lb[r] - rbase
        patched[o] |= 0x10
        patched[o + 1:o + 3] = bytes([(0xDD00 - xv) & 255, (0xDD00 - xv) >> 8])
    assert bytes(patched) == code15, "ld: the RG 15 patch differs from the RG 15 build"
    assert end <= rbase, "ld: the file (to $%04x) runs into the resident part ($%04x)" % (end, rbase)
    ld = code
    disk.write(ldname, ld, disk.alloc((len(ld) + 253) // 254))
    disk.dirs.insert(0, disk.dirs.pop())               # LD first: autostart loads it
    return {"prg": ld, "d64": disk.finish(), "labels": lb, "chain": chain, "rbase": rbase,
            "resident": lb["rend"] - rbase, "file_end": end, "lastb": lastb, "nblk": nblk,
            "ld_blocks": (len(ld) + 253) // 254}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--blocks", type=int, default=120, help="a test file of this many blocks")
    ap.add_argument("--file", help="a PRG to load instead")
    ap.add_argument("--name", default="X")
    ap.add_argument("--bench", action="store_true")
    ap.add_argument("--out", default=os.path.join(ROOT, "build", "ld.d64"))
    a = ap.parse_args()
    if a.file:
        with open(a.file, "rb") as f:
            prg = f.read()
    else:
        prg = test_file(a.blocks)
    r = build(prg, a.name.encode(), a.bench)
    with open(a.out, "wb") as f:
        f.write(r["d64"])
    with open(os.path.splitext(a.out)[0] + ".prg", "wb") as f:
        f.write(r["prg"])
    print(json.dumps({"d64": os.path.relpath(a.out, ROOT), "ld_bytes": len(r["prg"]), "ld_blocks": r["ld_blocks"],
                      "rbase": "$%04x" % r["rbase"], "resident": r["resident"], "file_blocks": r["nblk"],
                      "file_end": "$%04x" % r["file_end"], "tracks": sorted({t for t, _ in r["chain"]})}))


if __name__ == "__main__":
    main()
