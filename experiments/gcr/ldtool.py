"""ldtool: builds ld.s, the standalone loader (fast2.md, "Standalone loader (lane B, 2026-12-06)" and
"Chain loader (lane C)"), and a D64 that holds it and the file it loads. Lab code (experiments/gcr).

  python3 experiments/gcr/ldtool.py --blocks 120 --out build/ld.d64 [--bench] [--k 10] [--file x.prg --name X]

The drive side is test_gcr_write.Srv5's build (boot.s, srv5 and kr's tables as one record stream), the
host side h4.s with LDR, BHOOK, W2 and KRS. LD finds the file by name in the directory and follows its
chain at run time; only the name is built in. The image is laid out by d64lay (the DOS's rule, the file's
interleave k): the files first, then LD, LD's entry first in the directory (autostart). The loader is
assembled at RG 14; its RG 15 sites are checked against an RG 15 assembly of the same."""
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
import d64lay  # noqa: E402
import gen_tabs  # noqa: E402

UT1 = 0xCA00
ID = b"LD"


def test_file(blocks, seed=1, load=0x0801):
    """A PRG at $0801 of exactly `blocks` blocks: 10 SYS2061, code that sets $03FC to $A5 and returns
    (RUN of it ends at READY), then seeded random bytes. Another load address: random bytes only."""
    if load != 0x0801:
        rnd = random.Random(seed)
        return bytes([load & 255, load >> 8]) + bytes(rnd.randrange(256) for _ in range(blocks * 254 - 2 - 100))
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
                   os.environ.get("LDTOOL_DEFS", "").split() +          # e.g. "-Dv_SK=10": a lab sweep
                   (["-l", os.environ["LDTOOL_LIST"]] if os.environ.get("LDTOOL_LIST") else []) +
                   [os.path.join(LAB, "ld.s"), "-o", obj], check=True)
    subprocess.run(["ld65", "-C", cfg, obj, "-o", bin_, "-Ln", lbl], check=True)
    with open(bin_, "rb") as f:
        return f.read(), labels_of(lbl)


SRV5_CUR = 0x02                                    # srv5.s's cur (asserted below)


def qsum(q):
    """quit5 with its check (ck, its last two bytes): fa's s1, s2 over the rest."""
    s1 = s2 = 0
    for b in q[:-2]:
        s1 = (s1 + b) & 255
        s2 = (s2 + s1) & 255
    return bytes(q[:-2]) + bytes([s1, s2])


def res_check(sl, slow, fch, ys, bad):
    """RES: srv5's ckb, solved so that init's check (srv5.s ga: quit5's fa over ckt's ranges, the ROM's first:
    quit5's K1, K2) comes to 0, 0 on RAM as init finds it: page 6 (the slow stream) and the chunks where fs5's tables put them, rs's operand
    the last chunk's, rj's START, ex's operand, arm and spf 0 (init's stores). Every summed RAM byte must be one
    the upload wrote (the rest is the DOS's). bad (rgbad): a wrong ckb. Patches fch."""
    with open(os.path.join(LAB, "quit5.s")) as f:
        qs = f.read()
    k1, k2 = (int(re.search(r"^%s\s*=\s*\$([0-9a-f]{2})\s*(;|$)" % k, qs, re.M).group(1), 16) for k in ("K1", "K2"))
    with open(os.path.join(LAB, "srv5.s")) as f:
        ss = f.read()
    zv = {k: int(re.search(r"^%s\s*=\s*\$([0-9a-f]{2})\b" % k, ss, re.M).group(1), 16) for k in ("t", "u", "arm", "spf")}
    mem = {}
    for a, d in slow + fch:                         # the slow stream (page 6) first
        for i, b in enumerate(d):
            mem[a + i] = b
    (la, ld), ly = fch[-1], ys[-1]
    for a, v in ((sl["rs"] + 1, (la - ly) & 255), (sl["rs"] + 2, (la - ly) >> 8 & 255), (sl["rj"] + 1, sl["start"] & 255),
                 (sl["rj"] + 2, sl["start"] >> 8), (sl["ex"] + 1, 0), (sl["ex"] + 2, 0), (zv["arm"], 0), (zv["spf"], 0)):
        mem[a] = v
    tab = [mem[sl["ckt"] + i] for i in range((sl["ckte"] - sl["ckt"]) // 3 * 3)]
    ents = [(tab[x] | tab[x + 1] << 8, tab[x + 2]) for x in range(len(tab) - 3, -1, -3)]
    assert ents[:2] == [(0xEA9F, 0x82), (0xFF0F, 16)], "ld: ckt's first ranges are quit5's"
    ck = sl["ckb"]

    def run(x, y):
        m = dict(mem)
        m[ck], m[ck + 1] = x, y
        s1, s2 = k1, k2
        for base, n in ents[2:]:
            m[sl["gp"] + 1], m[sl["gp"] + 2] = base & 255, base >> 8
            i = n
            while True:
                a = (base + i) & 0xFFFF
                assert a in m and a not in (zv["t"], zv["u"]), "ld: init sums $%04x, which the upload never wrote" % a
                s1 = (s1 + m[a]) & 255
                s2 = (s2 + s1) & 255
                i = (i - 1) & 255
                if not i:
                    break
        return s1, s2
    s0, sa, sb = run(0, 0), run(1, 0), run(0, 1)
    A, B = [(p - q) & 255 for p, q in zip(sa, s0)], [(p - q) & 255 for p, q in zip(sb, s0)]
    det = (A[0] * B[1] - A[1] * B[0]) & 255
    assert det & 1, "ld: ckb's bytes not solvable"
    inv = pow(det, -1, 256)
    x = (-(B[1] * s0[0] - B[0] * s0[1]) * inv) & 255
    y = (-(A[0] * s0[1] - A[1] * s0[0]) * inv) & 255
    assert run(x, y) == (0, 0)
    for i, (a, d) in enumerate(fch):
        if a <= ck < a + len(d) - 1:
            d = bytearray(d)
            d[ck - a:ck - a + 2] = bytes([x ^ (1 if bad else 0), y])
            fch[i] = (a, bytes(d))
            return
    raise AssertionError("ld: ckb outside the fast stage")


def drive_side(gbad=False, split=False, res=False, rgbad=False, flip=None):
    """test_gcr_write.Srv5's build: (boot.s, the record stream: tables and srv5, JSR dr, JSR start, the QUIT:
    its LOAD frame and quit5.s for it, the fast stage). gbad: quit5's guard with a wrong sum (the fallback's
    test). split (the hook): the stream is srv5's page 6 and fs5.s only, JSR fs5; the fast stage the rest
    (srv5's chunks, page 5 last), each its count (0: 256) and bytes, for fs5 by rcv (fast2.md, lane G).
    flip (the tests' upload fault, after every check value is in): ("mem", label, offset, xor) a fast-stage
    byte at srv5's label + offset; ("tl", label, xor) the low byte of where fs5 puts the chunk at label."""
    import test_gcr_write as tw
    from test_gcr_drive import build_org
    s5 = tw.Srv5("test_boot_and_read")
    if res:
        assert split, "ld: RES is the hook's (its init runs past $0180, over boot.s's finished body)"
        s5.SRVX = ("RES",)
    c = s5.build()
    sl = c["srvl"]
    assert "\ncur   = $02" in open(os.path.join(LAB, "srv5.s")).read()
    with tempfile.TemporaryDirectory() as tmp:
        q, qa, _ = build_org(os.path.join(LAB, "quit5.s"), tmp,
                             ("SEEK=%d" % sl["seek"], "CUR=%d" % SRV5_CUR) + (("GBAD",) if gbad else ()))
        q = qsum(q)
        img, fast = c["imga"] + c["imgb"], b""
        if split:
            slow = [(a, d) for a, d in c["chunks"] if a == sl["pg6"]]
            rest, p5 = [], []
            for a, d in c["chunks"]:
                if a == sl["pg6"]:
                    continue
                for i in range(0, len(d), 256):
                    (p5 if (a + i) >> 8 == 5 else rest).append((a + i, d[i:i + 256]))
            fch = rest + p5
            ys = [-len(d) & 255 for a, d in fch]
            if res:
                res_check(sl, slow, fch, ys, gbad or rgbad)       # rgbad: srv5's guard alone refuses
            if flip and flip[0] == "mem":
                a0 = sl[flip[1]] + flip[2]
                hit = [i for i, (a, d) in enumerate(fch) if a <= a0 < a + len(d)]
                assert len(hit) == 1, "ld: flip outside the fast stage"
                a, d = fch[hit[0]]
                d = bytearray(d)
                d[a0 - a] ^= flip[3]
                fch[hit[0]] = (a, bytes(d))
            assert len(slow) == 1 and len(p5) == 1 and p5[0][0] == 0x0500 and len(fch) < 256
            assert not any(a < 0x0600 and a + len(d) > 0x0500 for a, d in rest), "ld: a chunk in fs5's page"
            with open(os.path.join(tmp, "fs5tab.inc"), "w") as f:
                f.write("NFC = %d\n" % len(fch))
                f.write("tn: .byte %s\n" % ",".join(str(y) for y in ys))
                tl = [(a - y) & 255 for (a, d), y in zip(fch, ys)]
                if flip and flip[0] == "tl":
                    hit = [i for i, (a, d) in enumerate(fch) if a == sl[flip[1]]]
                    assert len(hit) == 1, "ld: flip: no chunk starts there"
                    tl[hit[0]] ^= flip[2]
                f.write("tl: .byte %s\n" % ",".join(str(x) for x in tl))
                f.write("th: .byte %s\n" % ",".join(str((a - y) >> 8 & 255) for (a, d), y in zip(fch, ys)))
            with open(os.path.join(LAB, "srv5.s")) as f:
                assert re.search(r"^t\s*=\s*\$3e\b", f.read(), re.M), "ld: fs5's T is srv5's t"
            fs, fa, fl = build_org(os.path.join(LAB, "fs5.s"), tmp, tuple(
                "%s=%d" % (k.upper(), sl[k]) for k in ("rcv", "rs", "rj", "ex", "hi", "start")) + ("T=$3e",))
            assert fa == 0x0500 and fl["end"] <= 0x0600
            img = s5.records(slow + [(fa, fs)], fa)
            fast = b"".join(bytes([len(d) & 255]) + d for a, d in fch)
    assert qa == s5.KR_PAGE and 0 < len(q) <= 256, "ld: quit5 must fit KR_PAGE"
    frame = s5.load(c["gen_tabs"], 0x02, 18, [0], len(q), qa, qa)
    return c["boot"], img, frame, q, fast


def quit_frame():
    """srv5's op 0 QUIT (LD's): the stock reset."""
    import test_gcr_write as tw
    return tw.Srv4.cmd(gen_tabs, 0, 0, [])


def fchunks(fast):
    """The fast stage's chunks: [count (0: 256), bytes] each."""
    i = 0
    while i < len(fast):
        n = fast[i] or 256
        yield fast[i + 1:i + 1 + n]
        i += 1 + n


def dir_first(d, name):
    """Move name's entry to the directory's front (VICE autostarts the first file); the rest keep their order."""
    secs, ents = d.dsec, []
    for i in range(len(d.ents)):
        o = d64lay.offset(d64lay.DIRT, secs[i // 8]) + 32 * (i % 8)
        ents.append(bytes(d.img[o + 2:o + 32]))
    i = d.ents.index(name)
    order = [i] + [x for x in range(len(ents)) if x != i]
    for n, x in enumerate(order):
        o = d64lay.offset(d64lay.DIRT, secs[n // 8]) + 32 * (n % 8)
        d.img[o + 2:o + 32] = ents[x]
    d.ents = [d.ents[x] for x in order]


def build(prg, name=b"X", bench=False, rbase=None, ldname=b"LD", bad=None, reserve=(), nostart=False, k=10,
          before=(), pattern=None, after=(), fault=None, hook=False, test=False, gbad=False, badid=False, ident=ID, dec=1, res=None, resdrv=None, rgbad=False, flip=None, nmi=False, h81=False):
    """prg: the file (load address first), laid out at interleave k (d64lay: the DOS's rule) after the files
    in before ((name, data) pairs: they come first on the disk and in the directory). LD looks for pattern
    (default: name; the DOS's '?' and '*'). bad: a block LD never accepts (the fallback's test: BADT/BADS).
    after: files added after it (in the directory after its entry). fault: {"RSCT": t, "MISS": s, "MISSL": s}
    (ld.s's rescue fault on track t). reserve: tracks the D64 marks used first. nostart: drop the stream's last record (JSR srv5's start):
    boot.s waits for more, no session (the test of reason 3). LD's directory entry goes first (autostart).
    hook: the resident ILOAD hook instead (ld.s with HOOK: hookins.s, hookres.s; fast2.md, "Resident LOAD
    (loader lane F)"), at $E000 under the KERNAL; test: with the VICE tests' driver (hookdrv.s). The hook finds
    any name at run time: pattern only seeds pat. gbad: quit5's guard refuses (drive_side). badid (hook):
    18/0's ID never the headers' (ld.s BADID: reason 10). ident: the disk's ID.
    dec: the files' wrap rule (d64lay.dos_next; 0: as JiffyDOS's 1541 writes).
    nmi (hook, test): CIA 2's timer A raises NMIs through every track's burst.
    h81 (hook): the 1581 build: srv81 (ld_s81.bin: code, then LO and HI) under I/O instead of the 1541's drive side and
    the SAVE; a plain (non-RES) h4 with RAW (H81, ld.s hookres.s).
    Returns {prg, d64, labels, chain, rbase, ...}."""
    if h81:
        assert hook and not res, "ld: H81 is a non-RES hook"
        res = False
    res = hook if res is None else res               # RES (srv5 stays between LOADs) is the hook's default
    base_defs = (("HOOK",) + (("TEST",) if test else ()) + (("BADID",) if badid else ()) + (("NMIT",) if nmi else ()) + (("RES", "BST") if res else ()) + (("BST", "H81") if h81 else ())) if hook else ()
    load = prg[0] | prg[1] << 8
    assert len(prg) >= 3, "ld: a PRG with no byte after its load address"
    nblk = (len(prg) + 253) // 254
    lastb = len(prg) - 254 * (nblk - 1) + 1          # the last block's last used index (its link's sector)
    end = load + len(prg) - 2
    pattern = name if pattern is None else pattern
    assert 1 <= len(pattern) <= 16
    disk = d64lay.Disk(name=b"LDLAB", ident=ident)
    for t in reserve:
        disk.used[t] = set(range(gcr.sectors(t)))
    for nm, data in before:
        disk.add(nm, data, k, dec=dec)
    chain = disk.add(name, prg, k, dec=dec)
    for nm, data in after:
        disk.add(nm, data, k, dec=dec)
    boot, img, qframe, qstub, fast = drive_side(gbad, split=hook, res=res if resdrv is None else resdrv, rgbad=rgbad, flip=flip)
    if not hook:
        qframe, qstub = quit_frame(), b""
    if nostart:
        assert img[-3:] == bytes([1, 0, 0]), "ld: the stream's last record is not JSR $0100"
        img = img[:-3]
    g = gen_tabs
    with tempfile.TemporaryDirectory() as tmp:
        g.write_rx(os.path.join(tmp, "rxtab.inc"), g.SND_BR if "BST" in base_defs else g.SND_KR)
        with open(os.path.join(tmp, "ld_boot.bin"), "wb") as f:
            f.write(boot)
        with open(os.path.join(tmp, "ld_img.bin"), "wb") as f:
            f.write(img)
        with open(os.path.join(tmp, "ld_fast.bin"), "wb") as f:
            f.write(fast)
        if h81:
            from test_gcr_drive import build_org
            srv, sorg, _ = build_org(os.path.join(LAB, "srv81.s"), tmp, ("BURST",))
            assert sorg == 0x0300, "ld: srv81 at $0300"
            bt, borg, _ = build_org(os.path.join(LAB, "boot81.s"), tmp, ())
            assert borg == 0x0900, "ld: boot81 at $0900"
            bt = bytes(bt).ljust((len(bt) + 31) // 32 * 32, b"\0")
            strm = bytearray()                       # boot81's records: hi, lo, n, n bytes; the last, n 0: JMP srv81
            for o in range(0, len(srv), 255):
                c = bytes(srv[o:o + 255])
                strm += bytes([(0x0300 + o) >> 8, (0x0300 + o) & 255, len(c)]) + c
            strm += bytes([3, 0, 0])
            with open(os.path.join(tmp, "ld_s81.bin"), "wb") as f:
                f.write(bt + strm)
            with open(os.path.join(tmp, "s81.inc"), "w") as f:
                f.write("S81C = %d\nS81R = %d\n" % (len(bt) // 32, len(strm)))
        with open(os.path.join(tmp, "ldres.inc"), "w") as f:
            f.write("perm: .byte %s\n" % ",".join(str(g.rd_perm(i)) for i in range(43)))
            f.write("qframe: .byte %s\n" % ",".join(str(b) for b in qframe))
            if qstub:
                f.write("qstub: .byte %s\nqend:\n" % ",".join(str(b) for b in qstub))
            f.write("NFC = %d\n" % sum(1 for _ in fchunks(fast)))
            f.write("pat: .byte %s\n" % ",".join(str(b) for b in pattern.ljust(16, b"\xa0")))
        with open(os.path.join(tmp, "ldname.inc"), "w") as f:
            f.write(".byte %s\n" % ",".join(str(b) for b in pattern))

        def cfg(rb):
            with open(os.path.join(tmp, "ldcfg.inc"), "w") as f:
                f.write("RBASE = $%04x\nNAMEN = %d\nSEED = $a5\n" % (rb, len(pattern)))
                if bench:
                    f.write("BENCH = 1\n")
                if bad is not None:
                    f.write("BADT = %d\nBADS = %d\n" % chain[bad])
                for kk, vv in (fault or {}).items():
                    f.write("%s = %d\n" % (kk, vv))
        if hook:
            rbase = 0xE000
        else:
            cfg(0xC000)                                 # a first pass for the size
            code, lb = assemble(tmp, ("SIZE",))
            size = lb["rend"] - 0xC000
            if rbase is None:
                rbase = 0xC000 if 0xC000 + size <= UT1 else (UT1 - size) & 0xFF00
        cfg(rbase)
        code, lb = assemble(tmp, base_defs)
        code15, lb15 = assemble(tmp, base_defs + ("RG=15",))
    # the RG 15 sites: the patched RG 14 build must be the RG 15 build
    patched = bytearray(code)
    base = lb["resld"] - 0x07FF
    for r, xv in [("rg%d" % i, 1) for i in range(1, 6)] if "BST" in base_defs else (
            ("rg1", 0x37), ("rg2", 0x3F), ("rg3", 0x37), ("rg4", 0x3F)):
        o = base + lb[r] - rbase
        patched[o] |= 0x10
        patched[o + 1:o + 3] = bytes([(0xDD00 - xv) & 255, (0xDD00 - xv) >> 8])
    assert bytes(patched) == code15, "ld: the RG 15 patch differs from the RG 15 build at %s, %d, %d" % (
        [hex(i) for i in range(min(len(patched), len(code15))) if patched[i] != code15[i]][:8], len(patched), len(code15))
    ld = code
    disk.add(ldname, ld, 10)
    dir_first(disk, ldname)
    return {"prg": ld, "d64": bytes(disk.img), "labels": lb, "chain": chain, "rbase": rbase,
            "resident": lb["rend"] - rbase, "file_end": end, "lastb": lastb, "nblk": nblk,
            "ld_blocks": (len(ld) + 253) // 254,
            "fits": load >= 0x0400 and load - 2 + 254 * nblk <= (0xD000 if hook else rbase)}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--blocks", type=int, default=120, help="a test file of this many blocks")
    ap.add_argument("--file", help="a PRG to load instead")
    ap.add_argument("--name", default="X")
    ap.add_argument("--bench", action="store_true")
    ap.add_argument("--k", type=int, default=10, help="the file's interleave")
    ap.add_argument("--hook", action="store_true", help="the resident ILOAD hook (H) instead of LD")
    ap.add_argument("--test", action="store_true", help="the hook with the VICE tests' driver")
    ap.add_argument("--h81", action="store_true", help="the 1581 hook (srv81)")
    ap.add_argument("--no-res", action="store_true", help="the hook QUITs after every LOAD (srv5 not kept resident)")
    ap.add_argument("--out", default=os.path.join(ROOT, "build", "ld.d64"))
    a = ap.parse_args()
    if a.file:
        with open(a.file, "rb") as f:
            prg = f.read()
    else:
        prg = test_file(a.blocks)
    hook = a.hook or a.test
    r = build(prg, a.name.encode(), a.bench, k=a.k, hook=hook, test=a.test, ldname=b"H" if hook else b"LD",
              res=False if a.no_res or a.h81 else None, h81=a.h81)
    with open(a.out, "wb") as f:
        f.write(r["d64"])
    with open(os.path.splitext(a.out)[0] + ".prg", "wb") as f:
        f.write(r["prg"])
    print(json.dumps({"d64": os.path.relpath(a.out, ROOT), "ld_bytes": len(r["prg"]), "ld_blocks": r["ld_blocks"],
                      "rbase": "$%04x" % r["rbase"], "resident": r["resident"], "file_blocks": r["nblk"],
                      "file_end": "$%04x" % r["file_end"], "tracks": sorted({t for t, _ in r["chain"]})}))


if __name__ == "__main__":
    main()
