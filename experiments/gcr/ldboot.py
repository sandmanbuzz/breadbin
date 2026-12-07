"""ldboot: the first stage of the standalone loader (loader lane D; fast2.md, "First stage (lane D)"). Lab code.

  python3 experiments/gcr/ldboot.py --blocks 120 --out build/ldb.d64 [--il 13]

Builds ld.s by ldtool.build (unchanged: its PRG becomes LD2; it finds the file by name) and lays out a D64
by the DOS's rule (d64lay): the file first, then LD2 at interleave `il` (the stage's own reads; the KERNAL
never reads it unless the stage falls back), then LD (ldb.s, the first stage the KERNAL loads). LD is
first in the directory: LOAD"*",8,1 and RUN start it."""
import argparse
import json
import os
import subprocess
import sys
import tempfile

LAB = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(LAB))
sys.path.insert(0, LAB)

import d64lay  # noqa: E402
import gcr  # noqa: E402
import ldtool  # noqa: E402


def assemble(src, inc, defs=()):
    """ca65/ld65 of src with the files in inc (name -> text) beside it; (bytes, labels)."""
    with tempfile.TemporaryDirectory() as tmp:
        for n, t in inc.items():
            with open(os.path.join(tmp, n), "w") as f:
                f.write(t)
        obj, bin_, lbl, cfg = (os.path.join(tmp, "x." + e) for e in ("o", "bin", "lbl", "cfg"))
        with open(cfg, "w") as f:
            f.write("MEMORY { M: start=$0000, size=$10000, file=%O; }\nSEGMENTS { CODE: load=M, type=rw; }\n")
        subprocess.run(["ca65", "-g", "-I", tmp, "-I", LAB] + ["-D" + d for d in defs] + [src, "-o", obj], check=True)
        subprocess.run(["ld65", "-C", cfg, obj, "-o", bin_, "-Ln", lbl], check=True)
        with open(bin_, "rb") as f:
            return f.read(), ldtool.labels_of(lbl)


SIG = bytes((0xa9, 0x80, 0xd0))   # the 1541's ROM at $D586 (stock 1541 and 1541-II, JiffyDOS 1541-II)


def stage(t0, s0, ld2name, blocks, ck, sig=SIG):
    cfg = "T0 = %d\nS0 = %d\nLD2N = %d\nLD2B = %d\nCK = %d\n" % (t0, s0, len(ld2name), blocks, ck)
    cfg += "".join("SIG%d = %d\n" % (i, b) for i, b in enumerate(sig))
    cfg += ".define LD2NAME %s\n" % ",".join(str(b) for b in ld2name)
    return assemble(os.path.join(LAB, "ldb.s"), {"ldbcfg.inc": cfg})


def chain_xor(img, chain):
    """The XOR of the 254 data bytes of each block of chain, as the drive part sends them."""
    x = 0
    for t, s in chain:
        o = d64lay.offset(t, s)
        for b in img[o + 2:o + 256]:
            x ^= b
    return x


# LD2's interleave. The DOS's job loop (on its timer IRQ, 14.85 ms) reads a header and starts a read only
# when the target sector is 2..7 sectors past it; a read returns ~36 ms after its data passed (GCR decode)
# and the send takes ~38 ms: under 12 sectors the next block misses a revolution (VICE: IL 11 218 ms a
# block, 12 150, 13 160; 4 252). 13 is one sector of margin past the edge.
IL = 13


def build(prg, name=b"X", il=IL, reserve=(), k=10, before=(), ldname=b"LD", ld2name=b"LD2", ck_xor=0, sig=SIG,
          **kw):
    """prg: the file, at interleave k after the files in before (as ldtool.build). Returns ldtool.build's
    dict (LD2 is its LD, built for the same name) with d64 replaced and: stage (LD's bytes), stage_blocks,
    stage_chain, ld2 (LD2's bytes), ld2_chain, stage_labels. ck_xor, sig: a test's faults (a wrong CK, a
    wrong ROM signature)."""
    r = ldtool.build(prg, name, reserve=reserve, k=k, before=before, ldname=ld2name, **kw)
    disk = d64lay.Disk(name=b"LDLAB", ident=ldtool.ID)
    for t in reserve:
        disk.used[t] = set(range(gcr.sectors(t)))
    for nm, data in before:
        disk.add(nm, data, k)
    chain = disk.add(name, prg, k)
    ld2 = r["prg"]
    c2 = disk.add(ld2name, ld2, il)
    code, lb = stage(c2[0][0], c2[0][1], ld2name, len(c2), chain_xor(disk.img, c2) ^ ck_xor, sig)
    sc = disk.add(ldname, code, 10)
    ldtool.dir_first(disk, ldname)          # LD first: autostart loads it
    r.update(d64=bytes(disk.img), chain=chain, stage=code, stage_blocks=len(sc), stage_chain=sc, ld2=ld2,
             ld2_chain=c2, stage_labels=lb)
    return r


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--blocks", type=int, default=120)
    ap.add_argument("--il", type=int, default=IL, help="LD2's interleave")
    ap.add_argument("--out", default=os.path.join(ROOT, "build", "ldb.d64"))
    a = ap.parse_args()
    r = build(ldtool.test_file(a.blocks), il=a.il)
    with open(a.out, "wb") as f:
        f.write(r["d64"])
    print(json.dumps({"d64": os.path.relpath(a.out, ROOT), "stage_bytes": len(r["stage"]),
                      "stage_blocks": r["stage_blocks"], "stage_chain": r["stage_chain"],
                      "ld2_blocks": len(r["ld2_chain"]), "ld2_chain": r["ld2_chain"],
                      "file_tracks": sorted({t for t, _ in r["chain"]})}))


if __name__ == "__main__":
    main()
