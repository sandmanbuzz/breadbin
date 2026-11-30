"""Tables for kr.s, the compact on-the-fly GCR reader: Krill's loop shape (loader v194, drivecode1541.s;
BSD-3, Copyright 2022 Gunnar Ruthenberg, "Loader by Krill"), our output code (gen_tabs.rd_perm).

Why his shape: at 26 cycles a byte a group is 130 cycles, and his body spends every one of them on five
reads, four decodes, four pushes, a running checksum, the end test and the sync. Nothing we know is
shorter. What makes it small is the indexing: SAX/ALR/ARR slice each raw byte so every table is indexed
by whole quintets or by a few raw bits, and the slices land on disjoint residues of one page.

    byte0 = T0[(~q0)<<3]          ^ T1[q1lo<<5 | q1hi]       page P, T1 page-aligned (SAX sets its low byte)
    byte1 = T2[q2<<1]             ^ T3[q3<<3]                T2 zero page (SAX), T3 page P
    byte2 = T4[o2&$0F]            ^ T5[(o3&$FC)>>1]          T4 zero page (SAX), T5 zero page
    byte3 = T6[o3&$0F]            + T7[o4]                   carry 0 in; T6 page-aligned + K6 (LDY #K6)

Ours differs from his in two places, both cycle-neutral: byte2 is EOR (rd_perm's RD_SIG makes q4's 4|1
split an XOR one), and byte3's tail is LDY #K6 / LDA T7,X / CLV in place of ALR / TAY / ADC (RD_SIG makes
q6's 2|3 split an ADD one; he moves a bit of q6 through Y to get his). Low nibbles are whole quintets,
so RD_TAU is free there; RD_SIG is what the two splits need.

Free parameters, searched: the XOR constant of each pair (c0, c1, c2), the ADD pair's nibble shift (e),
the bases (T0, T3, T5, T7 offsets; K6). Constraint: entries that share an address hold the same value
(a byte both tables read), no abs,x/abs,y read crosses a page (it would cost a cycle)."""
import functools
import itertools
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gcr  # noqa: E402
from gen_tabs import RD_SIG, RD_TAU, rd_perm  # noqa: E402

VALID = sorted(gcr.NIB)
DEC = gcr.DEC
S = [RD_SIG[DEC[q]] if q in DEC else None for q in range(32)]      # high-nibble code of a quintet
T = [RD_TAU[DEC[q]] if q in DEC else None for q in range(32)]      # low-nibble code


def q4_split():
    """f(h) ^ g(l) == S[2h+l] for every valid q4 = 2h+l; g(0) = 0. Returns (f, g)."""
    for g1 in range(16):
        g = (0, g1)
        f = {}
        ok = True
        for q in VALID:
            h, l = q >> 1, q & 1
            v = S[q] ^ g[l]
            if f.setdefault(h, v) != v:
                ok = False
                break
        if ok:
            return f, g
    raise ValueError("RD_SIG has no XOR split for q4 (4|1)")


def q6_split():
    """a(h) + b(l) == S[8h+l] (mod 16) for every valid q6; a(min h) = 0. Returns (a, b)."""
    hs = sorted({q >> 3 for q in VALID})
    for a0 in range(1):
        a, b = {hs[0]: a0}, {}
        changed = True
        while changed:
            changed = False
            for q in VALID:
                h, l = q >> 3, q & 7
                if h in a and l not in b:
                    b[l] = (S[q] - a[h]) & 15
                    changed = True
                if l in b and h not in a:
                    a[h] = (S[q] - b[l]) & 15
                    changed = True
        if all((a[q >> 3] + b[q & 7]) & 15 == S[q] for q in VALID):
            return a, b
    raise ValueError("RD_SIG has no ADD split for q6 (2|3)")


def entries(c0, c1, e, b0, b3, b7, k6):
    """Page-P entries {offset: value} of T0, T1, T3, T7, T6 (one page), or None on a clash."""
    _, b = q6_split()
    a, _ = q6_split()
    out = {}

    def put(o, v):
        if not 0 <= o <= 255:
            return False
        if out.setdefault(o, v) != v:
            return False
        return True
    for q in VALID:
        if not put(b0 + 8 * (~q & 31), (S[q] << 4) ^ c0):                  # T0: lda T0-7,y, y = (~q0)<<3|7
            return None
        if not put((q & 3) << 5 | q >> 2, T[q] ^ c0):                       # T1: base 0
            return None
        if not put(b3 + 8 * q, T[q] ^ c1):                                  # T3: y = q3<<3 (ARR)
            return None
    for q6 in VALID:
        for q7 in VALID:                                                    # T7: lda T7,x, x = o4
            if not put(b7 + ((q6 & 7) << 5 | q7), (((b[q6 & 7] + e) & 15) << 4) | T[q7]):
                return None
    for i in range(16 if k6 is not None else 0):                            # T6: index o3&$0F = 55 66
        h = i & 3
        if h in a:
            if not put(k6 + i, ((a[h] - e) & 15) << 4):
                return None
    return out


def zp_entries(c1, c2, b5):
    """Zero-page entries of T2, T4, T5 {addr: value}, or None on a clash."""
    f, g = q4_split()
    out = {}

    def put(o, v):
        return out.setdefault(o, v) == v
    for q in VALID:
        if not put(q << 1, (S[q] << 4) ^ c1):                               # T2: lda $00, low byte = o1&$3E
            return None
    for h, v in f.items():
        if not put(h, (v << 4) ^ c2):                                       # T4: lda $00, low byte = o2&$0F
            return None
    for l in (0, 1):
        for q5 in VALID:
            if not put((b5 + (l << 6 | q5 << 1)) & 255, (g[l] << 4 | T[q5]) ^ c2):   # T5: eor T5,x
                return None
    return out


def runs(free):
    """Contiguous free runs [(start, length)], longest first."""
    out, st = [], None
    for o in range(257):
        if o < 256 and o in free:
            st = o if st is None else st
        elif st is not None:
            out.append((st, o - st))
            st = None
    return sorted(out, key=lambda r: (-r[1], r[0]))


@functools.lru_cache(None)
def pack():
    """The packing kr.s uses: (params, page entries {offset: value}, zero-page entries {addr: value}).
    No two entries share a byte (no value coincidence needed), so c0, c1, c2 and e are 0; among the
    collision-free bases, the one leaving the longest free run in page P (room for code)."""
    best = None
    for b7 in (0, 1):
        for b3 in range(16):
            for b0 in range(7, 120):
                base = entries(0, 0, 0, b0, b3, b7, None)
                if base is None:
                    continue
                for k6 in range(241):
                    if any(k6 + i in base for i in range(16) if i & 3):
                        continue
                    ent = entries(0, 0, 0, b0, b3, b7, k6)
                    r = runs(set(range(256)) - set(ent))
                    key = (r[0][1], r[1][1] if len(r) > 1 else 0)
                    if best is None or key > best[0]:
                        best = (key, dict(b0=b0, b3=b3, b7=b7, k6=k6), ent)
    _, prm, ent = best
    for b5 in range(1, 256, 2):                 # odd: T2 has the even bytes
        zp = zp_entries(0, 0, b5)
        if zp is not None and max(zp) < 0x80:
            prm["b5"] = b5
            return prm, ent, zp
    raise ValueError("no zero-page packing below $80")


def write(path, page):
    """kr_tabs.inc for kr.s: the bases as symbols (KR_PAGE is page P's address)."""
    prm, ent, zp = pack()
    with open(path, "w") as f:
        f.write("; generated by kr_tabs.py: do not edit\n")
        f.write("KR_PAGE = $%04x\n" % page)
        for k, v in sorted(prm.items()):
            f.write("KR_%s = $%02x\n" % (k.upper(), v))


def image(page):
    """{address: byte} of every table entry, page P at `page`, for the lab to poke."""
    _, ent, zp = pack()
    out = {page + o: v for o, v in ent.items()}
    out.update(zp)
    return out


def decode_group(o, mem, page, prm):
    """Model of the loop's arithmetic for one group of raw bytes o[0..4]: the four bytes it pushes.
    Mirrors kr.s instruction by instruction (SAX = A&X, ALR = (A&m)>>1, ARR with the carry)."""
    o0, o1, o2, o3, o4 = o
    a = o0 ^ 0xF8
    lo1 = a & o0                                    # sax decode1+1: q1hi
    y = a | 7
    lo2 = o1 & 0x3E                                 # sax decode2+1
    m = o1 & 0xC1
    c = m & 1
    x = m >> 1                                      # alr #$c1
    b0 = mem[page + prm["b0"] - 7 + y] ^ mem[page + ((lo1 + x) & 255)]
    lo4 = o2 & 0x0F                                 # sax decode4+1
    a = ((o2 & 0xF0) >> 1) | (c << 7)               # arr #$f0
    b1 = mem[lo2] ^ mem[page + prm["b3"] + a]
    lo6 = o3 & 0x0F                                 # sax decode6+1
    x = (o3 & 0xFC) >> 1                            # alr #$fc, carry 0
    b2 = mem[lo4] ^ mem[(prm["b5"] + x) & 255]
    a = mem[page + prm["b7"] + o4]                  # ldy #K6 / lda T7,x
    b3 = (a + mem[page + lo6 + prm["k6"]]) & 255    # adc T6,y, carry 0
    return [b0, b1, b2, b3]


if __name__ == "__main__":
    import random
    prm, ent, zp = pack()
    print(prm, "page free runs", runs(set(range(256)) - set(ent))[:6])
    print("zero page used: $%02x-$%02x, %d bytes" % (min(zp), max(zp), len(zp)))
    mem = image(0x0700)
    rnd = random.Random(1)
    n = 0
    for _ in range(20000):
        d = bytes(rnd.randrange(256) for _ in range(4))
        g = gcr.encode(d)
        assert decode_group(g, mem, 0x0700, prm) == [rd_perm(b) for b in d], d.hex()
        n += 1
    for v in range(256):                            # every byte value in every position
        for pos in range(4):
            d = bytearray(rnd.randrange(256) for _ in range(4))
            d[pos] = v
            assert decode_group(gcr.encode(bytes(d)), mem, 0x0700, prm) == [rd_perm(b) for b in d]
            n += 1
    print("model decodes %d groups exactly" % n)
