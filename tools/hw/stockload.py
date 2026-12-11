"""The control: with the STOCK KERNAL (Kernal ROM = "" in the Ultimate config, then machine:reboot;
a plain reset does not apply it) load the boot program from device 8 five times by BASIC's
LOAD"*",8,1 (standard protocol, ROM receive code) and compare every byte with the file.

    BREADBIN_ULTIMATE=host python3 stockload.py build/breadbin.prg [TIMES]
    BREADBIN_ULTIMATE=host python3 stockload.py build/loadkit/kit.d64:h [TIMES [WAIT]]   (a file in an image; WAIT: seconds
    before the first screen read, which halts the CPU: give a stock-speed LOAD of a big file its time)

On a bad load it also reads the drive's error channel with the JiffyDOS wedge "@".
2026-10-31, physical 1541 (JiffyDOS 5.0 drive ROM), screen on: 5 of 5 identical (14,362 bytes each).
"""
import sys
import time

from bench_basic import feed, screen, u



def from_d64(path, name):
    d = open(path, "rb").read()
    spt = lambda t: 21 if t <= 17 else 19 if t <= 24 else 18 if t <= 30 else 17
    sec = lambda t, s: d[256 * (sum(map(spt, range(1, t))) + s):][:256]
    t, s = 18, 1
    while t:
        b = sec(t, s)
        for e in range(0, 256, 32):
            if b[e + 2] & 7 == 2 and b[e + 5:e + 21].rstrip(b"\xa0") == name.upper().encode():
                t, s, out = b[e + 3], b[e + 4], b""
                while t:
                    b = sec(t, s)
                    t, s = b[0], b[1]
                    out += b[2:] if t else b[2:s + 1]
                return out
        t, s = b[0], b[1]
    sys.exit("no such file in the image: " + name)


arg, _, name = sys.argv[1].partition(":")
prg = from_d64(arg, name) if name else open(arg, "rb").read()
times = int(sys.argv[2]) if len(sys.argv) > 2 else 5
wait = int(sys.argv[3]) if len(sys.argv) > 3 else 40
addr, body = prg[0] | prg[1] << 8, prg[2:]
print(f"file: load addr ${addr:04x}, {len(body)} bytes", flush=True)
ok = 0
for n in range(1, times + 1):
    u.resume()
    u.reset()
    time.sleep(6)
    t0 = time.time()
    feed('load"%s",8,1\n' % (name or "*"))
    time.sleep(wait)
    done = False
    while time.time() - t0 < wait + 160:
        sc = [l for l in screen().split("\n") if l.strip()]
        if sc[-1].strip() == "ready." and any(l.startswith("load") for l in sc):
            done = True
            break
        time.sleep(10)
    if not done:
        print(f"load {n}: HUNG after {time.time() - t0:.0f}s; screen tail {sc[-3:]}", flush=True)
        continue
    got = u.readmem(addr, len(body))
    # $A000-$BFFF reads back as BASIC ROM, not the RAM under it: not checked
    bad = [i for i in range(len(body)) if got[i] != body[i] and not 0xa000 <= addr + i < 0xc000]
    print(f"load {n}: {'IDENTICAL (outside $A000-$BFFF)' if not bad and addr + len(body) > 0xa000 else 'IDENTICAL' if not bad else f'{len(bad)} bytes differ, first at +{bad[0]}'}",
          flush=True)
    ok += not bad
    if bad:
        feed("@\n")
        time.sleep(4)
        print("drive:", screen().split("\n")[-3:], flush=True)
print("identical loads:", ok, "of", times)
