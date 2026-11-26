"""Write the encoder's and decoder's lookup tables as ca65 .byte lists (tabs.inc)."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
import gcr


def enc_tables():
    n = gcr.NIB
    return {
        "TA": [c << 3 & 255 for c in n], "TB": [c >> 2 for c in n],
        "TC": [(c & 3) << 6 for c in n], "TD": [c << 1 & 255 for c in n], "TE": [c >> 4 for c in n],
        "TF": [(c & 15) << 4 for c in n], "TG": [c >> 1 for c in n],
        "TH": [(c & 1) << 7 for c in n], "TI": [c << 2 & 255 for c in n], "TJ": [c >> 3 for c in n],
        "TK": [(c & 7) << 5 for c in n], "TL": list(n),
    }


def ah_tables():
    """A[b] = c >> 2 and H[b] = c & 255, c the ten-bit code of the byte (high nibble's code over
    the low one's). Every output byte of a group is shifts and ORs of these (enc2.s)."""
    c = [gcr.NIB[b >> 4] << 5 | gcr.NIB[b & 15] for b in range(256)]
    return [x >> 2 for x in c], [x & 255 for x in c]


def write2(path):
    a, h = ah_tables()
    with open(path, "w") as f:
        f.write(".align 256\nTA:\n" + "".join("  .byte %s\n" % ",".join("$%02x" % x for x in a[i:i + 16]) for i in range(0, 256, 16)))
        f.write("TH:\n" + "".join("  .byte %s\n" % ",".join("$%02x" % x for x in h[i:i + 16]) for i in range(0, 256, 16)))


def seven_tables():
    """One table per (code position, half): every output byte of a group is one lookup, or two ORed.
    c is the ten-bit code; o0=c0>>2, o1=(c0&3)<<6|c1>>4, o2=(c1&15)<<4|c2>>6, o3=(c2&63)<<2|c3>>8, o4=c3&255."""
    c = [gcr.NIB[b >> 4] << 5 | gcr.NIB[b & 15] for b in range(256)]
    return [("TA", [x >> 2 for x in c]), ("L2", [(x & 3) << 6 for x in c]), ("U4", [x >> 4 for x in c]),
            ("L4", [(x & 15) << 4 for x in c]), ("U6", [x >> 6 for x in c]), ("L6", [(x & 63) << 2 for x in c]),
            ("U8", [x >> 8 for x in c]), ("TH", [x & 255 for x in c])]


def write3(path):
    with open(path, "w") as f:
        f.write(".align 256\n")
        for name, t in seven_tables():
            f.write(name + ":\n" + "".join("  .byte %s\n" % ",".join("$%02x" % x for x in t[i:i + 16]) for i in range(0, 256, 16)))


def write(path):
    with open(path, "w") as f:
        for k, v in enc_tables().items():
            f.write("%s: .byte %s\n" % (k, ",".join("$%02x" % x for x in v)))


def six_tables():
    """wr2.s: the seven position tables with the disjoint pairs merged (L2+U8 = P, L4+U6 = Q), by page."""
    c = [gcr.NIB[b >> 4] << 5 | gcr.NIB[b & 15] for b in range(256)]
    return {0x0000: [x >> 2 for x in c], 0x0200: [x >> 4 for x in c],
            0x0300: [(x & 3) << 6 | x >> 8 for x in c], 0x0400: [(x & 15) << 4 | x >> 6 for x in c],
            0x0500: [(x & 63) << 2 & 255 for x in c], 0x0600: [x & 255 for x in c]}


WR2_SLIDES = ("z0", "z1", "z2", "z3", "z4", "zt")


def wr2_image(data, hdr, cpb, lbl, tables=True):
    """Everything wr2.s needs in drive RAM besides its code: {address: bytes}. The ring at $0100 holds
    $07 and d0..d254; the last group (d255, checksum, 0, 0) goes in precomputed; each slide's branch
    offset skips (cpb - 26) / 2 fewer NOPs than all three. tables=False: gen.s builds them on the drive."""
    blk = gcr.datablock(data)
    img = {a: bytes(t) for a, t in six_tables().items()} if tables else {}
    img[0x0100] = bytes([7]) + bytes(data[:255])
    img[lbl["hdr"]] = bytes(hdr)[::-1]
    img[lbl["k"]] = blk[320:325]
    for z in WR2_SLIDES:
        img[lbl[z] + 1] = bytes([3 - (cpb - 26) // 2])
    return img


# --- rd.s: the on-the-fly decoder ---------------------------------------------------------------
# Each output byte is two lookups combined by ADC or EOR, every index a raw GCR byte (or a raw byte
# masked): no bit shuffling at all. That needs the high and low nibbles to come out through one fixed
# permutation each (RD_SIG, RD_TAU), the same at every position, which the transfer undoes with its
# nibble tables. Found by search (fast-io.md 18.20): the split quintets q1 (3|2 bits over o0|o1) and q6
# (2|3, o3|o4) are separable by ADD only (no XOR/OR/AND split exists, for any permutation), q3 (1|4) and
# q4 (4|1) by XOR; RD_TAU and RD_SIG are one of the 71 and one of the 2 that serve both their splits.
RD_TAU = (1, 2, 6, 7, 4, 5, 14, 15, 0, 8, 9, 10, 3, 11, 12, 13)
RD_SIG = (2, 3, 12, 13, 5, 4, 15, 14, 1, 7, 8, 9, 0, 6, 11, 10)
RD_MASK = {4: 0x0F, 6: 0x03}                # tables indexed by a masked raw byte (SBX); the rest raw
RD_ORDER = tuple(range(8))                  # greedy packing order: 1,167 bytes (best of all 8! orders)
RD_BASE = 0x0300
# The carry is 1 all through the loop (SEC before it; SBX sets it): both ADCs take carry 1 and give
# carry 1. That is bought with a bias on each ADD pair, T_f += b and T_g -= b + 1, found by search: the
# only b for byte3 is 95, the least for byte0 is 2. byte0's ADC also never overflows, so it clears V
# (the byte-ready flag) in place of a CLV; byte3's can overflow, so a CLV follows it.
RD_BIAS = {0: 2, 6: 95}


def rd_perm(b):
    return RD_SIG[b >> 4] << 4 | RD_TAU[b & 15]


def rd_unperm(b):
    return RD_SIG.index(b >> 4) << 4 | RD_TAU.index(b & 15)


def _rd_split(nb, perm):
    """perm[DEC(q)] == f[q >> nb] op g[q & mask] over the 16 codes; for ADD, f and g >= 0 (no carry)."""
    cells = [(c >> nb, c & ((1 << nb) - 1), perm[n]) for n, c in enumerate(gcr.NIB)]
    for op in ("eor", "adc"):
        f, g = {cells[0][0]: 0}, {}
        for _ in range(16):
            for a, b, v in cells:
                if a in f and b not in g:
                    g[b] = v ^ f[a] if op == "eor" else v - f[a]
                if b in g and a not in f:
                    f[a] = v ^ g[b] if op == "eor" else v - g[b]
        if all((f[a] ^ g[b] if op == "eor" else f[a] + g[b]) == v for a, b, v in cells):
            if op == "adc":
                m = min(f.values())
                f = {k: x - m for k, x in f.items()}
                g = {k: x + m for k, x in g.items()}
                assert min(g.values()) >= 0
            return op, f, g
    raise ValueError("not separable")


def rd_tables():
    """The eight decode tables {index: value} (only valid GCR indices present) and the four ops.
    byte0 = T0[o0] adc T1[o1]   byte1 = T2[o1] eor T3[o2]   byte2 = T4[o2&$0F] eor T5[o3]
    byte3 = T6[o3&$03] adc T7[o4], carry 1 into both ADCs; each result is rd_perm(data byte)."""
    N, D = gcr.NIB, {c: n for n, c in enumerate(gcr.NIB)}
    ops = []
    (o1, f1, g1), (o3, f3, g3) = _rd_split(2, RD_TAU), _rd_split(4, RD_TAU)
    (o4, f4, g4), (o6, f6, g6) = _rd_split(1, RD_SIG), _rd_split(3, RD_SIG)
    assert (o1, o3, o4, o6) == ("adc", "eor", "eor", "adc")
    T = [{} for _ in range(8)]

    def put(k, i, v):
        i &= RD_MASK.get(k, 0xFF)
        assert T[k].get(i, v) == v, (k, i)
        T[k][i] = v
    for a in N:
        for b in N:
            put(0, a << 3 | b >> 2, RD_SIG[D[a]] << 4 | f1[b >> 2])               # o0 = q0 q1hi
            o2 = (a & 15) << 4 | b >> 1                                          # o2 = q3lo q4hi
            put(3, o2, g3[a & 15])
            put(4, o2, f4[b >> 1] << 4)
            put(7, (a & 7) << 5 | b, (g6[a & 7] << 4) + RD_TAU[D[b]])           # o4 = q6lo q7
            for c in N:
                o1 = (a & 3) << 6 | b << 1 | c >> 4                              # o1 = q1lo q2 q3hi
                put(1, o1, g1[a & 3])
                put(2, o1, RD_SIG[D[b]] << 4 | f3[c >> 4])
                o3 = (a & 1) << 7 | b << 2 | c >> 3                              # o3 = q4lo q5 q6hi
                put(5, o3, g4[a & 1] << 4 | RD_TAU[D[b]])
                put(6, o3, f6[c >> 3] << 4)
    for f, b in RD_BIAS.items():
        for i in T[f]:
            T[f][i] = (T[f][i] + b) & 255
        for i in T[f + 1]:
            T[f + 1][i] = (T[f + 1][i] - b - 1) & 255
    for a in N:                                 # the carry and overflow promises above
        for b in N:
            x, y = T[6][a >> 3 & RD_MASK[6]], T[7][(a & 7) << 5 | b]
            assert x + y + 1 >> 8 == 1
            for c in N:
                for e in N:
                    x, y = T[0][a << 3 | b >> 2], T[1][(b & 3) << 6 | c << 1 | e >> 4]
                    s = x + y + 1
                    assert s >> 8 == 1 and not (x ^ s) & (y ^ s) & 0x80
    return T


def rd_layout(base=RD_BASE):
    """Pack the eight tables into one block (overlapping where their entries agree; page crossings
    allowed, the per-byte sync absorbs the cycle): ({address: value}, {k: base address of T_k})."""
    T, mem, at = rd_tables(), {}, {}
    for k in RD_ORDER:
        t = T[k]
        off = -min(t)
        while not all(mem.get(off + i, v) == v for i, v in t.items()):
            off += 1
        for i, v in t.items():
            mem[off + i] = v
        at[k] = base + off
    return {base + a: v for a, v in mem.items()}, at


def write_rd(path):
    _, at = rd_layout()
    with open(path, "w") as f:
        for k in range(8):
            f.write("T%d = $%04x\n" % (k, at[k]))


def rd_image():
    """The tables as one contiguous block: {first address: bytes} (holes zero)."""
    mem, _ = rd_layout()
    lo, hi = min(mem), max(mem)
    return {lo: bytes(mem.get(a, 0) for a in range(lo, hi + 1))}


if __name__ == "__main__":
    write(sys.argv[1])
