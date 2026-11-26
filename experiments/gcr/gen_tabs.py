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


def write(path):
    with open(path, "w") as f:
        for k, v in enc_tables().items():
            f.write("%s: .byte %s\n" % (k, ",".join("$%02x" % x for x in v)))


if __name__ == "__main__":
    write(sys.argv[1])
