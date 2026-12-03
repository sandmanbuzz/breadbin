#!/usr/bin/env python3
"""The ATN-link margin probe on real hardware (fast2.md): mping.s on a drive answers every ATN flip as
srv's ATNL loop does, mprobe.s on the C64 samples $DD00 G cycles after each flip; late answers show up
as wrong samples. Prints one JSON object: the machine (cycles a frame, top raster line) and, per G, the
errors split by line and edge.

    BREADBIN_ULTIMATE=host tools/with-lock -r ultimate -- python3 experiments/gcr/margin.py \
        [--gaps 10,12,13,14,15,16] [--system NTSC] [--bus "C64U <-> External"] [--dev 8] [--repeat 1]

--system and --bus change Ultimate config (System Mode, Serial Bus Mode), --drive-off disables a drive; all are put back afterwards,
also on an error. Flip to flip is --span cycles (49 by default) whatever G is. --sil81 DEV silences that 1581 by
sil81.s for the run and checks it comes back: an 8-byte marker in a second open "#" channel reads back
whole after B-P, the error channel answers. --sil41 DEV with it silences that 1541 by sil.s as well, after
the 1581 (the order is the rule), and reads its error channel back.
"""
import argparse, json, os, random, subprocess, sys, tempfile, time, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import ultimate  # noqa: E402

U64 = "U64 Specific Settings"
NSAMP = 16384
RB = 0x6000                 # mprobe.s RB: the drive's $0500-$06FF read back


def cfg_path(item, cat=U64):
    return "/v1/configs/" + urllib.parse.quote(cat) + "/" + urllib.parse.quote(item)


def get_cfg(u, item, cat=U64):
    return u.call("GET", cfg_path(item, cat))[cat][item]["current"]


def set_cfg(u, item, value, cat=U64):
    u.call("PUT", cfg_path(item, cat), {"value": value})


def build(tmp, g, dev, pat, sdev=0, sil=False, sdev2=0, span=49, late=False):
    with open(os.path.join(tmp, "pat.bin"), "wb") as f:
        f.write(pat)
    o = os.path.join(tmp, "mping.o")
    subprocess.run(["ca65", "-g", os.path.join(HERE, "mping.s"), "-o", o], check=True)
    subprocess.run(["ld65", "-t", "none", "-S", "0x0500", "-Ln", os.path.join(tmp, "mping.lbl"), "-o", os.path.join(tmp, "mping.bin"), o], check=True)
    o = os.path.join(tmp, "mute81.o")
    subprocess.run(["ca65", os.path.join(HERE, "mute81.s"), "-o", o], check=True)
    subprocess.run(["ld65", "-t", "none", "-S", "0x0300", "-o", os.path.join(tmp, "mute81.bin"), o], check=True)
    o = os.path.join(tmp, "sil81.o")
    subprocess.run(["ca65", os.path.join(HERE, "sil81.s"), "-o", o], check=True)
    subprocess.run(["ld65", "-t", "none", "-S", "0x0300", "-o", os.path.join(tmp, "sil81.bin"), o], check=True)
    o = os.path.join(tmp, "sil.o")
    subprocess.run(["ca65", os.path.join(HERE, "sil.s"), "-o", o], check=True)
    subprocess.run(["ld65", "-t", "none", "-S", "0x0300", "-o", os.path.join(tmp, "sil.bin"), o], check=True)
    o = os.path.join(tmp, "mprobe.o")
    lst = os.path.join(tmp, "mprobe.lbl")
    subprocess.run(["ca65", "-g", "-D", "P=%d" % (g - 4), "-D", "Q=%d" % (span - 23 - g), "-D", "DEV=%d" % dev, *(["-D", "SDEV=%d" % sdev] if sdev else []), *(["-D", "SIL"] if sil else []),
                    *(["-D", "SDEV2=%d" % sdev2] if sdev2 else []), *(["-D", "LATE"] if late else []),
                    "--bin-include-dir", tmp, os.path.join(HERE, "mprobe.s"), "-o", o], check=True)
    prg = os.path.join(tmp, "mprobe.prg")
    subprocess.run(["ld65", "-t", "none", "-S", "0x07ff", "-Ln", lst, "-o", prg, o], check=True)
    lbl = {}
    for line in open(lst):
        a, v, n = line.split()
        lbl[n.lstrip(".")] = int(v, 16)
    # what the drive's $0500-$06FF should read back after the probe: mping (its npass counted down to 0)
    # and the pattern
    mp = bytearray(open(os.path.join(tmp, "mping.bin"), "rb").read())
    npass = {n.lstrip("."): int(v, 16) for _, v, n in (l.split() for l in open(os.path.join(tmp, "mping.lbl")))}["npass"] - 0x500
    mp[npass] = 0
    lbl["want"] = bytes(mp) + bytes(256 - len(mp)) + pat
    lbl["npass"] = npass
    return open(prg, "rb").read(), lbl


def scan(u, tmp):
    """Device numbers 4..30 that answer LISTEN; from 8 on, their M-R identification bytes and the kind
    they make (busscan.s): 1541 ($E5C6 '4'), 1581 ($A6E9 '8'), else other (no silencer: the CLK/DATA
    window, fast2.md). A read whose STATUS has more than EOI ($40) set identifies nothing."""
    o, prg, lst = (os.path.join(tmp, n) for n in ("busscan.o", "busscan.prg", "busscan.lbl"))
    subprocess.run(["ca65", "-g", os.path.join(HERE, "busscan.s"), "-o", o], check=True)
    subprocess.run(["ld65", "-t", "none", "-S", "0x07ff", "-Ln", lst, "-o", prg, o], check=True)
    lbl = {n.lstrip("."): int(v, 16) for _, v, n in (l.split() for l in open(lst))}
    u.run_prg(open(prg, "rb").read())
    time.sleep(10.0)                    # the scan and the M-Rs are over: no DMA during IEC traffic
    t0 = time.time()
    while not u.readmem(lbl["done"], 1)[0]:
        if time.time() - t0 > 20:
            return {"error": "timeout"}
        time.sleep(1.0)
    st, e5, a6, ms = (u.readmem(lbl[n], 31) for n in ("st", "e5", "a6", "ms"))
    out = {}
    for d in range(4, 31):
        if st[d] & 0x80:
            continue
        if d < 8:
            out[d] = {"kind": "other"}
            continue
        kind = "other" if ms[d] & 0xbf else "1541" if e5[d] == 0x34 else "1581" if a6[d] == 0x38 else "other"
        out[d] = {"e5c6": "%02x" % e5[d], "a6e9": "%02x" % a6[d], "status": "%02x" % ms[d], "kind": kind}
    return {"present": out}


def expected(pat):
    """(CLK in, DATA in) per flip, 1 = released, as $DD00 bits 6 and 7 read them."""
    out = []
    for b in pat:
        w = [b | 0x10, (b | 0x10) >> 4, ((b << 1) & 0xff) | 0x10, ((((b << 1) & 0xff) | 0x10) >> 4)]
        for v in w:
            out.append((0 if v & 0x08 else 1, 0 if v & 0x02 else 1))
    return out


def analyse(samples, pat):
    exp = expected(pat)
    n = len(exp)
    c = {"clk_rise": 0, "clk_fall": 0, "data_rise": 0, "data_fall": 0, "data_steady": 0, "clk_steady": 0}
    edges = {"clk_rise": 0, "clk_fall": 0, "data_rise": 0, "data_fall": 0}
    bad_assert = bad_release = 0
    first, where = [], {}
    like = {"prev": 0, "next": 0, "either": 0, "neither": 0}         # a bad sample against the flips either side
    for i, s in enumerate(samples):
        ec, ed = exp[i % n]
        pc, pd = exp[(i - 1) % n] if i else (1, 1)
        gc, gd = (s >> 6) & 1, (s >> 7) & 1
        for name, e, p, g in (("clk", ec, pc, gc), ("data", ed, pd, gd)):
            kind = "steady" if e == p else ("rise" if e else "fall")
            if kind != "steady":
                edges[name + "_" + kind] += 1
            if g != e:
                c[name + "_" + kind] += 1
        if (gc, gd) != (ec, ed):
            if i % 2 == 0:
                bad_assert += 1
            else:
                bad_release += 1
            if len(first) < 6:
                first.append([i, "%02x" % s, [ec, ed]])
            k = "%d:%02x" % (i % n, s)              # place in the pattern pass, and the sample
            where[k] = where.get(k, 0) + 1
            p_, n_ = (gc, gd) == exp[(i - 1) % n], (gc, gd) == exp[(i + 1) % n]
            like["either" if p_ and n_ else "prev" if p_ else "next" if n_ else "neither"] += 1
    # the whole run against the pattern shifted by k flips: a drive k flips ahead matches at +k
    shift = {k: sum(((s >> 6) & 1, (s >> 7) & 1) == exp[(i + k) % n] for i, s in enumerate(samples))
             for k in range(-2, 3)}
    return {"bad": bad_assert + bad_release, "bad_on_assert": bad_assert, "bad_on_release": bad_release,
            "errors": c, "edges": edges, "first": first, "like": like, "shift": shift,
            "where": dict(sorted(where.items(), key=lambda kv: -kv[1])[:8])}


def run_one(u, prg, lbl, pat):
    u.run_prg(prg)
    # no DMA while IEC traffic may run (a readmem halts the CPU, mid-byte it hangs the bus): the drive
    # wakes, the M-Ws, the probe; with silencers their installs (up to a few seconds each) and the
    # reads back at the end too
    time.sleep(25.0 if "silup" in lbl else 6.0)
    # a poll that finds the C64 not done may have halted it mid-IEC: the run is then suspect ("polls" > 1)
    t0, polls = time.time(), 0
    while time.time() - t0 < 20:
        polls += 1
        if u.readmem(lbl["done"], 1)[0]:
            break
        time.sleep(1.0)
    else:
        return {"error": "timeout", "polls": polls, "res": u.readmem(lbl["res"], 1)[0]}
    res = u.readmem(lbl["res"], 1)[0]
    tim = u.readmem(lbl["tim"], 2)
    maxl = u.readmem(lbl["maxl"], 2)
    err = bytes(u.readmem(lbl["err"], 41)).split(b"\r")[0].decode("ascii", "replace")
    r = {"res": res, "drive": err, "frame_cycles": 0xFFFF - (tim[0] | tim[1] << 8),
         "top_line": maxl[0] | maxl[1] << 8, "polls": polls}
    if res == 0:
        # the upload as the drive holds it after the run: code bytes and pattern bytes that differ
        rb = bytes(u.readmem(RB, 512))
        bad = [i for i in range(512) if rb[i] != lbl["want"][i]]
        r["upload"] = {"code_bad": ["%03x:%02x/%02x" % (0x500 + i, rb[i], lbl["want"][i]) for i in bad if i < 256][:8],
                       "pat_bad": ["%d:%02x/%02x" % (i - 256, rb[i], lbl["want"][i]) for i in bad if i >= 256][:16],
                       "n_bad": len(bad)}
    if "err2" in lbl:
        mk = bytes(u.readmem(lbl["mk2"], 8))
        r["sil81"] = {"buffer": u.readmem(lbl["bufn"], 1)[0], "hash_byte": "%02x" % u.readmem(lbl["hash"], 1)[0],
                      "marker_buffer": u.readmem(lbl["bufm"], 1)[0], "marker_ok": mk == b"SILMARK\xa5",
                      "marker_status": "%02x" % u.readmem(lbl["mks"], 1)[0],
                      "drive": bytes(u.readmem(lbl["err2"], 41)).split(b"\r")[0].decode("ascii", "replace")}
    if "err3" in lbl:
        r["sil41"] = {"buffer": u.readmem(lbl["bufn2"], 1)[0],
                      "drive": bytes(u.readmem(lbl["err3"], 41)).split(b"\r")[0].decode("ascii", "replace")}
    if res == 0:
        samples = b""
        for a in range(0x2000, 0x2000 + NSAMP, 4096):
            samples += bytes(u.readmem(a, 4096))
        r.update(analyse(samples, pat))
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gaps", default="10,12,13,14,15,16")
    ap.add_argument("--system", default="")
    ap.add_argument("--bus", default="C64U <-> External")
    ap.add_argument("--dev", type=int, default=8)
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--mute81", type=int, default=0, help="device number of a 1581 to keep quiet (mute81.s)")
    ap.add_argument("--sil81", type=int, default=0, help="device number of a 1581 to silence by sil81.s and get back")
    ap.add_argument("--sil41", type=int, default=0, help="with --sil81: device number of a 1541 to silence by sil.s as well, after it")
    ap.add_argument("--late", action="store_true", help="the old order: upload mping and the pattern after the silencers (a control)")
    ap.add_argument("--span", type=int, default=49, help="flip to flip in cycles (P + Q + 27)")
    ap.add_argument("--drive-off", default="", help="an Ultimate drive (a, b) to disable for the run, enabled again after")
    ap.add_argument("--scan", action="store_true", help="only list the devices on the bus")
    a = ap.parse_args()
    if a.sil41 and not a.sil81:
        ap.error("--sil41 needs --sil81 (the 1581 is silenced first)")
    if a.mute81 and a.sil81:
        ap.error("--mute81 and --sil81 are one device slot: give one")
    rnd = random.Random(a.seed)
    pat = bytes(rnd.randrange(256) for _ in range(256))
    u = ultimate.Ultimate.from_env(timeout=60)     # run_prg can take over 10 s (a slow reset)
    changed = {}
    out = {"gaps": {}}
    try:
        for item, want in (("Serial Bus Mode", a.bus), ("System Mode", a.system)):
            if want:
                cur = get_cfg(u, item)
                if cur != want:
                    changed[item] = cur
                    set_cfg(u, item, want)
        if a.drive_off:
            d = {k: v for e in u.drives()["drives"] for k, v in e.items()}[a.drive_off]
            if d["enabled"]:
                changed["drive " + a.drive_off] = True
                u.call("PUT", "/v1/drives/%s:off" % a.drive_off)
        out["config"] = {"System Mode": get_cfg(u, "System Mode"), "Serial Bus Mode": get_cfg(u, "Serial Bus Mode")}
        with tempfile.TemporaryDirectory() as tmp:
            if a.scan:
                out["scan"] = scan(u, tmp)
                a.gaps = ""
            for g in [int(x) for x in a.gaps.split(",") if x]:
                prg, lbl = build(tmp, g, a.dev, pat, a.mute81 or a.sil81, bool(a.sil81), a.sil41, a.span, a.late)
                out["gaps"][g] = [run_one(u, prg, lbl, pat) for _ in range(a.repeat)]
                print(json.dumps({g: out["gaps"][g]}), file=sys.stderr, flush=True)
    finally:
        for item, v in changed.items():
            if item.startswith("drive "):
                u.call("PUT", "/v1/drives/%s:on" % item[6:])
            else:
                set_cfg(u, item, v)
        if changed:
            dr = {k: v for e in u.drives()["drives"] for k, v in e.items()}
            out["restored"] = {k: (dr[k[6:]]["enabled"] if k.startswith("drive ") else get_cfg(u, k)) for k in changed}
            u.reset()
    print(json.dumps(out))


if __name__ == "__main__":
    main()
