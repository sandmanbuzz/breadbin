"""d64lay: build a 35-track D64 whose files are laid out as the 1541 DOS lays them, at any interleave.

The allocation is the DOS's as VICE's c1541 (vdrive) does it at its interleave of 10, which the lab
checks layout for layout (test_chain.D64LayC1541): the first block of a file on the track nearest the
directory track (17 before 19 at the same distance) at its first free sector; then on the same track
s + k, less the track's sector count and then one more when it wraps past the end, then the next free
sector upward; a full track moves one track further from 18 on the same side, with the sector carried
by the same rule (the new track's sector count), and past track 1 or 35 the other side starts next to 18
at sector 0 + k. `cc1541 -s k` writes the
same shape at interleave k (not checked here: cc1541 is not installed).

Module: Disk(name, ident).add(name, data, k) -> the file's T/S chain; Disk.img; dos_next (the
host's predictor uses it too). CLI (lab):
    python3 experiments/gcr/d64lay.py --out x.d64 --k 4 --rand BIG:177:1 --rand SMALL:40:2
prints {"out", "files": {name: {"blocks", "first", "tracks"}}}. A --rand file is a PRG of random
bytes (load address $1000) exactly BLOCKS blocks long, its last block full."""
import argparse
import json
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tools"))
import gcr  # noqa: E402

DIRT = 18


def offset(t, s):
    return (sum(gcr.sectors(x) for x in range(1, t)) + s) * 256


def dos_next(s, k, ns, used, dec=1):
    """The DOS's next sector on a track of ns sectors after s at interleave k, skipping used ones
    (None: the track is full). dec: what a wrap past the track's end takes off a result above 0: the
    stock DOS 1; JiffyDOS's 1541 ROM 0 (seen on DTB's file as it saved it, at k 6)."""
    if len(used) >= ns:
        return None
    s += k
    if s >= ns:
        s -= ns
        if s > 0:
            s -= dec
    while s in used:
        s = (s + 1) % ns
    return s


class Disk:
    def __init__(self, name=b"LAB9", ident=b"L9", tracks=35):
        self.tracks = tracks
        self.img = bytearray(offset(tracks + 1, 0))
        self.used = {t: set() for t in range(1, tracks + 1)}
        self.used[DIRT] |= {0, 1}
        self.name, self.ident, self.ents, self.dsec = name, ident, [], [1]
        self._bam()
        o = offset(DIRT, 1)
        self.img[o:o + 2] = b"\x00\xff"

    def _bam(self):
        bam = bytearray(256)
        bam[0:4] = bytes([DIRT, 1, 0x41, 0])
        for t in range(1, 36):
            n = gcr.sectors(t)
            free = set(range(n)) - self.used.get(t, set(range(n)))
            bits = sum(1 << s for s in free)
            bam[4 * t:4 * t + 4] = bytes([len(free), bits & 255, bits >> 8 & 255, bits >> 16 & 255])
        bam[0x90:0xab] = self.name.ljust(16, b"\xa0") + b"\xa0\xa0" + self.ident + b"\xa0" + b"2A" + b"\xa0" * 4
        o = offset(DIRT, 0)
        self.img[o:o + 256] = bam

    def _free(self, t):
        return gcr.sectors(t) - len(self.used[t])

    def _first(self):
        for d in range(1, 36):
            for t in (DIRT - d, DIRT + d):
                if 1 <= t <= 35 and self._free(t):
                    return t, dos_next(-1, 1, gcr.sectors(t), self.used[t])     # the first free from 0
        raise OSError("disk full")

    def _next(self, t, s, k, dec=1):
        """After (t, s) is taken: the next block's T/S."""
        for _ in range(70):
            if self._free(t):
                return t, dos_next(s, k, gcr.sectors(t), self.used[t], dec)
            if t < DIRT:
                t, s = (t - 1, s) if t > 1 else (DIRT + 1, 0)
            else:
                t, s = (t + 1, s) if t < 35 else (DIRT - 1, 0)
        raise OSError("disk full")

    def add(self, name, data, k=10, at=None, dec=1):
        """Write a file (data: the PRG's bytes, load address included); at: the first T/S instead of the
        DOS's choice (the rest still the DOS's). Returns the chain [(t, s)]."""
        n = max(1, (len(data) + 253) // 254)
        chain, t, s = [], None, None
        for i in range(n):
            if i == 0:
                t, s = at or self._first()
            else:
                t, s = self._next(t, s, k, dec)
            if s in self.used[t]:
                raise OSError("%d/%d already used" % (t, s))
            self.used[t].add(s)
            chain.append((t, s))
        for i, (t, s) in enumerate(chain):
            part = data[254 * i:254 * i + 254]
            o = offset(t, s)
            if i + 1 < n:
                self.img[o:o + 2] = bytes(chain[i + 1])
            else:
                self.img[o:o + 2] = bytes([0, len(part) + 1])
            self.img[o + 2:o + 2 + len(part)] = part
        e = bytearray(32)
        e[2] = 0x82
        e[3:5] = bytes(chain[0])
        e[5:21] = name.ljust(16, b"\xa0")
        e[30:32] = bytes([n & 255, n >> 8])
        self.entry(e)
        self.ents.append(name)
        self._bam()
        return chain

    def entry(self, e):
        """The next directory entry (32 bytes, its first two ignored); a new directory block when the last
        is full, on track 18 by the DOS's rule at interleave 3 (1, 4, 7, ...), linked from the last."""
        i = len(self.ents)
        if i and i % 8 == 0:
            last = self.dsec[-1]
            s = dos_next(last, 3, gcr.sectors(DIRT), self.used[DIRT])
            if s is None:
                raise OSError("directory full")
            self.used[DIRT].add(s)
            o = offset(DIRT, last)
            self.img[o:o + 2] = bytes([DIRT, s])
            o = offset(DIRT, s)
            self.img[o:o + 2] = b"\x00\xff"
            self.dsec.append(s)
        o = offset(DIRT, self.dsec[-1]) + 32 * (i % 8)
        self.img[o + 2:o + 32] = e[2:]


def chain_of(img, name):
    """(chain [(t, s)], file bytes) of a file in the D64's directory."""
    t, s = DIRT, 1
    while t:
        blk = img[offset(t, s):offset(t, s) + 256]
        for e in range(8):
            ent = blk[32 * e:32 * e + 32]
            if ent[2] & 0x80 and ent[5:21].rstrip(b"\xa0") == name:
                ch, out, ft, fs = [], b"", ent[3], ent[4]
                while ft:
                    ch.append((ft, fs))
                    d = img[offset(ft, fs):offset(ft, fs) + 256]
                    out += d[2:] if d[0] else d[2:d[1] + 1]
                    ft, fs = d[0], d[1]
                return ch, out
        t, s = blk[0], blk[1]
    raise KeyError(name)


def validate(img):
    """What the DOS's V would find wrong ([] for none): every closed file's chain and the directory's
    blocks used once each, the BAM marking exactly those used, each track's count its bitmap's, each entry's
    block count its chain's length."""
    bad, used = [], {(DIRT, 0)}

    def take(t, s, who):
        if not (1 <= t <= 35 and s < gcr.sectors(t)):
            bad.append("%s: %d/%d off the disk" % (who, t, s))
            return False
        if (t, s) in used:
            bad.append("%s: %d/%d used twice" % (who, t, s))
            return False
        used.add((t, s))
        return True
    t, s = DIRT, 1
    while t and take(t, s, "directory"):
        blk = img[offset(t, s):offset(t, s) + 256]
        for e in range(8):
            ent = blk[32 * e:32 * e + 32]
            if not ent[2] & 0x80:
                continue
            who, n, ft, fs = ent[5:21].rstrip(b"\xa0").decode("latin-1"), 0, ent[3], ent[4]
            while ft and take(ft, fs, who):
                n += 1
                ft, fs = img[offset(ft, fs)], img[offset(ft, fs) + 1]
            if n != ent[30] + 256 * ent[31]:
                bad.append("%s: %d blocks, the entry says %d" % (who, n, ent[30] + 256 * ent[31]))
        t, s = blk[0], blk[1]
    bam = img[offset(DIRT, 0):offset(DIRT, 0) + 256]
    for t in range(1, 36):
        e = bam[4 * t:4 * t + 4]
        bits = e[1] | e[2] << 8 | e[3] << 16
        for s in range(gcr.sectors(t)):
            if bool(bits >> s & 1) == ((t, s) in used):
                bad.append("BAM: %d/%d %s" % (t, s, "free but used" if (t, s) in used else "used but free"))
        if e[0] != bin(bits).count("1"):
            bad.append("BAM: track %d count %d, bitmap %d" % (t, e[0], bin(bits).count("1")))
    return bad


def rand_prg(blocks, seed, load=0x1000):
    """A PRG exactly `blocks` blocks long, its last block full."""
    rnd = random.Random(seed)
    return bytes([load & 255, load >> 8]) + bytes(rnd.getrandbits(8) for _ in range(254 * blocks - 2))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--k", type=int, default=10, help="interleave")
    ap.add_argument("--rand", action="append", default=[], help="NAME:BLOCKS:SEED, a random PRG")
    ap.add_argument("--file", action="append", default=[], help="NAME=PATH, a PRG from the host")
    a = ap.parse_args(argv)
    d, info = Disk(), {}
    try:
        for f in a.rand:
            nm, b, sd = f.split(":")
            info[nm] = d.add(nm.encode(), rand_prg(int(b), int(sd)), a.k)
        for f in a.file:
            nm, p = f.split("=", 1)
            with open(p, "rb") as h:
                info[nm] = d.add(nm.encode(), h.read(), a.k)
    except (OSError, ValueError) as e:
        print(json.dumps({"error": str(e)}))
        return 1
    with open(a.out, "wb") as h:
        h.write(d.img)
    print(json.dumps({"out": a.out, "files": {nm: {"blocks": len(c), "first": c[0],
                      "tracks": sorted({t for t, _ in c})} for nm, c in info.items()}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
