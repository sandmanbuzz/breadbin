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


def rd_holes(minlen=8):
    """Runs of at least minlen bytes inside the packed tables that no entry uses, largest first (ties
    by address): [(address, length)]. A decode of an invalid GCR byte may read them; anything there is
    as good as the zeros the drive powered up with (the checksum catches the block)."""
    mem, _ = rd_layout()
    runs, s = [], None
    for a in range(min(mem), max(mem) + 2):
        if a not in mem and a <= max(mem):
            s = a if s is None else s
        elif s is not None:
            runs.append((s, a - s))
            s = None
    return sorted((r for r in runs if r[1] >= minlen), key=lambda r: (-r[1], r[0]))


def write_rd(path):
    _, at = rd_layout()
    with open(path, "w") as f:
        for k in range(8):
            f.write("T%d = $%04x\n" % (k, at[k]))
        for i, (a, n) in enumerate(rd_holes()):
            f.write("HOLE%d = $%04x\nHOLE%dE = $%04x\n" % (i, a, i, a + n))
        f.write("RDP0 = $%02x\n" % rd_perm(0))      # srv4's 'no header' checksum: the host unperms it to 0


# --- gen_rd.s: rd's tables built on the drive ---------------------------------------------------
# Every table entry is H[n] + V at address base + X + Y[n], n running over the 16 nibble codes in one
# role: Y is a shift of the code (zero page, built on the drive), H a 16-byte table (uploaded), and each
# (X, V) pair one pass of the inner loop. A table is (Y, H, its pairs); rd_gen derives V from the
# finished tables and checks every write against them and that the writes cover every entry.
RD_GEN_H = 0x0790                           # NIB, SIG<<4, TAU, H3, H4, then 16 zeros (built there)
RD_GEN_JOBS = 0x74                          # the jobs: zero page after the Y tables and gen_rd's $70-$73
RD_GEN_ZP = {"n": 0x00, "n1": 0x10, "n2": 0x20, "n3": 0x30, "n4": 0x40, "nr1": 0x50, "z": 0x60}


def rd_gen():
    """(jobs bytes, H block bytes at RD_GEN_H). Jobs: per table count, base lo, base hi, Y's zero-page
    address, H's low byte; then count pairs X, V; a zero count ends."""
    T, (_, at), N = rd_tables(), rd_layout(), gcr.NIB
    Y = {"n": list(N), "n1": [c << 1 for c in N], "n2": [c << 2 for c in N], "n3": [c << 3 for c in N],
         "n4": [c << 4 & 255 for c in N], "nr1": [c >> 1 for c in N], "z": [0] * 16}
    H = {"nib": list(N), "sig4": [x << 4 for x in RD_SIG], "tau": list(RD_TAU),
         "h3": [T[3][(c & 15) << 4 | N[0] >> 1] for c in N], "h4": [T[4][c >> 1] for c in N], "z": [0] * 16}
    hord = ("nib", "sig4", "tau", "h3", "h4", "z")
    plan = (
        (0, "n3", "sig4", {b >> 2 for b in N}),
        (1, "n1", "z", {(a & 3) << 6 | c >> 4 for a in N for c in N}),
        (2, "n1", "sig4", {(a & 3) << 6 | c >> 4 for a in N for c in N}),
        (3, "n4", "h3", {b >> 1 for b in N}),
        (4, "nr1", "h4", {0}),
        (5, "n2", "tau", {(a & 1) << 7 | c >> 3 for a in N for c in N}),
        (6, "z", "z", set(T[6])),
        (7, "n", "tau", {(a & 7) << 5 for a in N}),
    )
    jobs = []
    for k, y, h, xs in plan:
        base, hv, yv, done = at[k], H[h], Y[y], set()
        jobs += [len(xs), base & 255, base >> 8, RD_GEN_ZP[y], (RD_GEN_H + 16 * hord.index(h)) & 255]
        for x in sorted(xs):
            v = (T[k][yv[0] + x] - hv[0]) & 255
            for n in range(16):
                assert T[k][yv[n] + x] == (hv[n] + v) & 255, (k, x, n)
                done.add(yv[n] + x)
            jobs += [x, v]
        assert done == set(T[k]), k
    jobs.append(0)
    assert RD_GEN_JOBS + len(jobs) <= 0x100
    assert max(RD_GEN_ZP.values()) + 16 <= 0x70 <= RD_GEN_JOBS - 4   # Y tables, then ptr/cnt/xs
    assert max(at) + max(len(t) for t in T) - 1 < RD_GEN_H, "the tables would overwrite H"
    assert (RD_GEN_H + 16 * len(hord)) >> 8 == RD_GEN_H >> 8
    return bytes(jobs), bytes(b for h in hord[:-1] for b in H[h])


def write_rdgen(path):
    with open(path, "w") as f:
        f.write("RD_GEN_H = $%04x\n" % RD_GEN_H)
        for k, v in RD_GEN_ZP.items():
            f.write("Y_%s = $%02x\n" % (k, v))
        f.write("JOBS = $%02x\n" % RD_GEN_JOBS)


# --- snd.s / rx64.s: the wire ----------------------------------------------------------------------
# The drive writes the byte b (as rd left it, permuted) with SAX and X = $0A: port bits 1 (DATA) and 3
# (CLK) of b, b>>3, b>>4, b<<1, so the pairs are (b1,b3) (b4,b6) (b5,b7) (b0,b2); a 1 pulls the line.
# The host's jif_rx window assembles the four reads with its bit 6/7 pairs into bits 1,0 / 3,2 / 5,4 /
# 7,6. U[what the host assembles] is the true byte: the scramble, the inversion and rd_perm undone.
SND_K = (0, 3, 4, -1)
SND_K2 = (0, 4, 3, -1)          # sndwin2.inc: the byte shifted in the window, b, b>>4, b>>3, b<<1
SND_KA = (0, 4, -1, 3)          # srv.s ATNL: b|ATNA, b>>4, b<<1|ATNA, (b<<1)>>4, one pair a flip


SND_KR = "kr"                   # srv5's Krill-shaped send: (b1,b3) (b0,b2) (b5 by ATNA,b4) (b7 by ATNA,b6)
SND_BR = "br"                   # srv5 RES's burst: the same pairs, ATN released throughout


def snd_wire(b, ks=SND_K):
    if ks in (SND_KR, SND_BR):  # host reads, DATA then CLK, 1 released: ATNA pulls DATA when it differs from ATN
        bit = lambda i: b >> i & 1
        pairs = ((bit(1) ^ 1, bit(3) ^ 1), (bit(0) ^ 1, bit(2) ^ 1), (bit(5) ^ 1, bit(4) ^ 1), (bit(7) ^ (ks == SND_BR), bit(6) ^ 1))
        return sum(d << (2 * i + 1) | c << (2 * i) for i, (d, c) in enumerate(pairs))
    r = 0
    for i, k in enumerate(ks):
        v = (b >> k if k >= 0 else b << -k) & 0x0A
        data, clk = (v >> 1) & 1, (v >> 3) & 1          # 1: the line pulled, the host reads 0
        r |= (data ^ 1) << (2 * i + 1) | (clk ^ 1) << (2 * i)
    return r


def snd_u(ks=SND_K):
    u = [None] * 256
    for b in range(256):
        u[snd_wire(b, ks)] = rd_unperm(b)
    assert None not in u
    return bytes(u)


def write_snd(path, d255, ck):
    with open(path, "w") as f:
        f.write("RD_D255 = $%04x\nRD_CK = $%04x\n" % (d255, ck))


def write_rx(path, ks=SND_K):
    u = snd_u(ks)
    with open(path, "w") as f:
        f.write(".macro rx_u\n")
        for i in range(0, 256, 16):
            f.write(".byte %s\n" % ",".join("$%02x" % x for x in u[i:i + 16]))
        f.write(".endmacro\n")


def rd_image():
    """The tables as one contiguous block: {first address: bytes} (holes zero)."""
    mem, _ = rd_layout()
    lo, hi = min(mem), max(mem)
    return {lo: bytes(mem.get(a, 0) for a in range(lo, hi + 1))}


if __name__ == "__main__":
    write(sys.argv[1])
