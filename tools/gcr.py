"""1541 GCR oracle for the fast-GCR lab: encode and decode as the DOS does, a whole track as
the drive writes it, and the zone table. Host side only; the drive-side code is tested against it.

Format (1541): a sector is a sync (five $FF or more), a header block, a gap, a sync and a data
block. Header block (8 bytes before GCR): $08, checksum, sector, track, ID2, ID1, $0F, $0F;
data block (260 bytes before GCR): $07, 256 data, checksum, $00, $00. Four bytes become five
GCR bytes (two nibbles become two 5-bit codes); a header is 10 GCR bytes, a data block 325.
Same nibble table as cc1541's NIBBLE_TO_GCR (MIT)."""

NIB = [0x0a, 0x0b, 0x12, 0x13, 0x0e, 0x0f, 0x16, 0x17,
       0x09, 0x19, 0x1a, 0x1b, 0x0d, 0x1d, 0x1e, 0x15]
DEC = {c: n for n, c in enumerate(NIB)}

# (first track, last track, sectors, cycles per byte at 1 MHz, gap after the data block in bytes)
ZONES = [(1, 17, 21, 26), (18, 24, 19, 28), (25, 30, 18, 30), (31, 42, 17, 32)]   # 36..42: the extended tracks (VICE stops at 42), same density as 31..35


def sectors(track):
    for lo, hi, n, _ in ZONES:
        if lo <= track <= hi:
            return n
    raise ValueError(track)


def cycles_per_byte(track):
    for lo, hi, _, c in ZONES:
        if lo <= track <= hi:
            return c
    raise ValueError(track)


def encode(data):
    """Bytes (a multiple of 4) -> GCR bytes (five per four)."""
    if len(data) % 4:
        raise ValueError("length must be a multiple of 4")
    out = bytearray()
    for i in range(0, len(data), 4):
        bits = 0
        for b in data[i:i + 4]:
            bits = (bits << 10) | (NIB[b >> 4] << 5) | NIB[b & 15]
        out += bits.to_bytes(5, "big")
    return bytes(out)


def decode(gcr, strict=True):
    """GCR bytes (a multiple of 5) -> bytes. Bad codes raise unless strict is False (then 0xFF
    nibbles, which a caller can spot)."""
    if len(gcr) % 5:
        raise ValueError("length must be a multiple of 5")
    out = bytearray()
    for i in range(0, len(gcr), 5):
        bits = int.from_bytes(gcr[i:i + 5], "big")
        for sh in (35, 25, 15, 5):
            hi, lo = DEC.get((bits >> sh) & 31), DEC.get((bits >> (sh - 5)) & 31)
            if hi is None or lo is None:
                if strict:
                    raise ValueError("bad GCR code at group %d" % (i // 5))
                hi = 15 if hi is None else hi
                lo = 15 if lo is None else lo
            out.append(hi << 4 | lo)
    return bytes(out)


def header(track, sector, id1, id2):
    cs = sector ^ track ^ id2 ^ id1
    return encode(bytes([0x08, cs, sector, track, id2, id1, 0x0f, 0x0f]))


def datablock(data):
    if len(data) != 256:
        raise ValueError("a sector is 256 bytes")
    cs = 0
    for b in data:
        cs ^= b
    return encode(bytes([0x07]) + bytes(data) + bytes([cs, 0, 0]))


def read_datablock(gcr):
    """325 GCR bytes -> (256 data bytes, checksum ok)."""
    raw = decode(gcr)
    if raw[0] != 0x07:
        raise ValueError("data block marker %02x" % raw[0])
    cs = 0
    for b in raw[1:257]:
        cs ^= b
    return raw[1:257], cs == raw[257]


def track_gcr(track, sector_data, id1, id2, header_gap=9, sync=5):
    """One track as the DOS formats it: for each sector, sync, header, header gap, sync, data,
    and a tail gap that pads the track to its capacity. sector_data: list of 256-byte blocks.
    Returns the bytes in disk order (the sync bytes are $FF)."""
    n = sectors(track)
    assert len(sector_data) == n
    cap = {26: 7692, 28: 7142, 30: 6666, 32: 6250}[cycles_per_byte(track)]
    out = bytearray()
    body = 0
    one = [b"\xff" * sync + header(track, s, id1, id2) + b"\x55" * header_gap
           + b"\xff" * sync + datablock(sector_data[s]) for s in range(n)]
    body = sum(len(x) for x in one)
    tail = (cap - body) // n
    for x in one:
        out += x + b"\x55" * tail
    return bytes(out)
