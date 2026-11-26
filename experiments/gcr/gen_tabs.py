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


if __name__ == "__main__":
    write(sys.argv[1])
