#!/usr/bin/env python3
# /// block
# name = "dis65"
# summary = "Disassemble a 6502 ROM or binary range (py65): N instructions from an address, as text lines in JSON."
# effects = "read"
# example = ["--path", "$ROMS/dos1541.bin", "--base", "0xc000", "--addr", "0xd1a3", "--n", "20"]
#
# [returns]
# keys = ["lines"]
# doc = "lines is a list of 'ADDR  BYTES  MNEMONIC' strings; stops at n instructions or the end of the image"
#
# [params]
# path = { type = "path", required = true, help = "Binary image" }
# base = { type = "str", default = "0", help = "Address of the image's first byte (hex with 0x or decimal); a 16 KB image's last 16 KB of a 64 KB space if 'top'" }
# addr = { type = "str", required = true, help = "Start address" }
# n = { type = "int", default = 24, help = "Instructions" }
#
# [provenance]
# created = "2026-12-09"
# source = "local"
# ///
"""Small 6502 disassembly without a monitor: one ROM routine at a time."""
import argparse
import json
import sys


def num(s):
    return int(s, 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", required=True)
    ap.add_argument("--base", default="0")
    ap.add_argument("--addr", required=True)
    ap.add_argument("--n", type=int, default=24)
    a = ap.parse_args()
    try:
        from py65.devices.mpu6502 import MPU
        from py65.disassembler import Disassembler
        data = open(a.path, "rb").read()
        base = 0x10000 - len(data) if a.base == "top" else num(a.base)
        mpu = MPU()
        mpu.memory[base:base + len(data)] = data
        d = Disassembler(mpu)
        pc, out = num(a.addr), []
        end = base + len(data)
        for _ in range(a.n):
            if not base <= pc < end:
                break
            ln, text = d.instruction_at(pc)
            out.append("%04X  %-8s  %s" % (pc, " ".join("%02X" % mpu.memory[pc + i] for i in range(ln)), text))
            pc += ln
        print(json.dumps({"lines": out}))
        return 0
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"error": str(e)}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
