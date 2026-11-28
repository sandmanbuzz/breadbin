#!/usr/bin/env python3
"""Path step 4's hardware gate (fast2.md): srv4, the resident server, booted on the physical 1541 the way
the module will boot it (M-W boot.s into $0500, M-E), then test_gcr_write.Srv4's sequence over the ATN link
with h4.s built -D HW on the C64. Media in drive 8 is sacrificial: a unique pattern is written to every
block of tracks 1, 19, 25 and 31 by the DOS (U2) first, the ground truth every read is compared with.

    BREADBIN_ULTIMATE=host tools/with-lock -r ultimate -- python3 experiments/gcr/hw4.py [--boot-track 18|17]

The Ultimate's own drives go off the bus (Serial Bus Mode "C64U <-> External", put back afterwards, also on
an error); the 1581 at --mute stays quiet by mute81.s (COUNT2: about 170 s, then it resets itself). No DMA
while IEC traffic may run: each step sleeps its expected length, then polls one byte (polls counted).
Prints one JSON object.
"""
import argparse, json, os, random, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, HERE)
import ultimate  # noqa: E402
import gcr  # noqa: E402
from margin import get_cfg, set_cfg  # noqa: E402
from test_gcr_write import Srv4, FFSEC  # noqa: E402

TRACKS = (1, 19, 25, 31)
PAT, SCR, ERR, REC, DEST, IMG, SCRATCH = 0x4000, 0x9000, 0xc000, 0x1800, 0x2000, 0x4000, 0x3f
JT = {"pboot": 1, "pstr": 2, "pss": 3, "prd": 4, "pex": 5, "pscr": 6}


def pattern(seed, t, s):
    return bytes(random.Random("%d/%d/%d" % (seed, t, s)).randrange(256) for _ in range(256))


class Gate:
    def __init__(self, u, c):
        self.u, self.c, self.hl, self.log = u, c, c["hl"], []

    def note(self, **kw):
        self.log.append(kw)
        print(json.dumps(kw), file=sys.stderr, flush=True)

    def go(self, entry, sleep, tmo=60):
        """Start entry from disp, sleep, then 1-byte polls of done; -> (ok, res, polls)."""
        u, hl = self.u, self.hl
        d0 = u.readmem(hl["done"], 1)[0]
        u.writemem(hl["hgo"], bytes([JT[entry]]))
        time.sleep(sleep)
        polls, t0 = 0, time.time()
        while True:
            polls += 1
            if u.readmem(hl["done"], 1)[0] != d0:
                return True, u.readmem(hl["res"], 1)[0], polls
            if time.time() - t0 > tmo:
                return False, None, polls
            time.sleep(1.0)

    def script(self, ops, sleep, tmo=120):
        u, hl = self.u, self.hl
        u.writemem(SCR, bytes(ops) + b"\0")
        u.writemem(0xfb, bytes([SCR & 255, SCR >> 8]))
        u.writemem(ERR, bytes(256))
        ok, res, polls = self.go("pscr", sleep, tmo)
        ek = u.readmem(hl["ek"], 1)[0]
        err = bytes(u.readmem(ERR, ek)).decode("ascii", "replace") if ek else ""
        r = {"ok": ok, "res": res, "polls": polls, "sts": u.readmem(hl["sts"], 1)[0],
             "kerr": u.readmem(hl["kerr"], 1)[0], "err": [err[i:i + 2] for i in range(0, len(err), 2)]}
        return r

    def stream(self, img, entry):
        u, hl = self.u, self.hl
        u.writemem(IMG, img)
        u.writemem(0xfb, bytes([IMG & 255, IMG >> 8]))
        u.writemem(hl["cnt"], bytes([len(img) & 255, len(img) >> 8]))
        return self.go(entry, 3.0)

    def read(self, cmd, nblk, sleep=3.0):
        u, hl = self.u, self.hl
        u.writemem(hl["cmdb"], cmd)
        u.writemem(hl["nblk"], bytes([nblk]))
        ok, res, polls = self.go("prd", sleep)
        n = u.readmem(hl["n"], 1)[0] if ok else 0
        recs, per = [], 0
        if n:
            rec = u.readmem(REC, 4 * n)
            got = bytes(u.readmem(DEST, 256 * n))
            ends = []
            for k in range(n):
                s_, ck, ahi, blo = rec[4 * k:4 * k + 4]
                recs.append((s_, ck, got[256 * k:256 * k + 256]))
                ends.append(65536 * (255 - blo) + 256 * (255 - ahi))
            per = (ends[-1] - ends[0]) / (n - 1) / 985.248 if n > 1 else 0
        return ok, res, polls, recs, per


def op_cmd(lfn, s):
    s = s.encode("ascii") if isinstance(s, str) else s
    assert 0 < len(s) < 256
    return [1, lfn, len(s)] + list(s)


def op_open(lfn, dev, sa, name=b""):
    return [5, lfn, dev, sa, len(name)] + list(name)


def mw(lfn, addr, data):
    out = []
    for i in range(0, len(data), 32):
        p = data[i:i + 32]
        a = addr + i
        out += op_cmd(lfn, b"M-W" + bytes([a & 255, a >> 8, len(p)]) + p)
    return out


def me(lfn, addr):
    return op_cmd(lfn, b"M-E" + bytes([addr & 255, addr >> 8]))


def bad_blocks(t, recs, pats, want):
    bad = []
    for s_, ck, blk in recs:
        x = 0
        for b in blk:
            x ^= b
        if s_ not in want or blk != pats.get((t, s_)) or ck != x:
            bad.append({"s": s_, "data": blk == pats.get((t, s_)), "ck": ck == x})
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--boot-track", type=int, default=18, choices=(17, 18), help="the DOS's last track before boot: ph1's branch")
    ap.add_argument("--mute", type=int, default=10, help="device number of the 1581 to keep quiet (0: none)")
    ap.add_argument("--count2", type=int, default=5, help="mute81's COUNT2: about (COUNT2 - 1) x 41 s + 6.5 s")
    ap.add_argument("--bus", default="C64U <-> External")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--no-write", action="store_true", help="skip writing the patterns (they are on the disk from an earlier run, same seed)")
    a = ap.parse_args()

    t0 = Srv4("test_boot_and_read")
    c = t0.build(hw=True)
    g, hl = c["gen_tabs"], c["hl"]
    prg = bytes([0x01, 0x08]) + c["h4"]
    with tempfile.TemporaryDirectory() as tmp:
        o = os.path.join(tmp, "m.o")
        subprocess.run(["ca65", "-D", "COUNT2=%d" % a.count2, os.path.join(HERE, "mute81.s"), "-o", o], check=True)
        subprocess.run(["ld65", "-t", "none", "-S", "0x0300", "-o", os.path.join(tmp, "m.bin"), o], check=True)
        mute = open(os.path.join(tmp, "m.bin"), "rb").read()
    pats = {(t, s): pattern(a.seed, t, s) for t in TRACKS for s in range(gcr.sectors(t))}
    assert len(pats) * 256 <= 0x8b00 - PAT

    u = ultimate.Ultimate.from_env(timeout=60)
    changed, out = {}, {"boot_track": a.boot_track, "steps": []}
    gt = Gate(u, c)
    gt.log = out["steps"]
    try:
        cur = get_cfg(u, "Serial Bus Mode")
        if cur != a.bus:
            changed["Serial Bus Mode"] = cur
            set_cfg(u, "Serial Bus Mode", a.bus)
        out["config"] = {"System Mode": get_cfg(u, "System Mode"), "Serial Bus Mode": get_cfg(u, "Serial Bus Mode")}
        u.run_prg(prg)
        time.sleep(4.0)
        if u.readmem(hl["hgo"], 1)[0] != 0 or bytes(u.readmem(hl["start"], 3)) != c["h4"][hl["start"] - 0x801:hl["start"] - 0x801 + 3]:
            raise RuntimeError("h4 not resident")
        # script A: the patterns by the DOS, then the DOS's head and $22 on the boot track
        keys = sorted(pats)
        ops = op_open(15, 8, 15) + op_open(2, 8, 2, b"#")
        if not a.no_write:
            for i, (t, s) in enumerate(keys):
                u.writemem(PAT + 256 * i, pats[(t, s)])
            for i, (t, s) in enumerate(keys):
                ops += op_cmd(15, "B-P 2 0") + [2, (PAT >> 8) + i] + op_cmd(15, "U2 2 0 %d %d" % (t, s)) + [4]
        ops += op_cmd(15, "U1 2 0 %d 0" % a.boot_track) + [3, SCRATCH] + [4]
        r = gt.script(ops, 5.0 if a.no_write else 60.0, 240)
        gt.note(step="script A", **{k: v for k, v in r.items() if k != "err"},
                err_not_00=[(i, e) for i, e in enumerate(r["err"]) if e != "00"], nerr=len(r["err"]))
        if not (r["ok"] and r["res"] == 0) or any(e != "00" for e in r["err"]):
            raise RuntimeError("script A failed")
        # script B: the 1581 muted, boot into drive 8's $0500, M-E (no CLOSE after it: ATN)
        ops = []
        if a.mute:
            ops += op_open(14, a.mute, 15) + mw(14, 0x0300, mute) + me(14, 0x0300)
        ops += mw(15, 0x0500, c["boot"]) + me(15, 0x0500)
        tm = time.time()
        r = gt.script(ops, 4.0)
        gt.note(step="script B", **r)
        if not (r["ok"] and r["res"] == 0):
            raise RuntimeError("script B failed")
        ok, res, polls = gt.stream(c["imga"], "pboot")
        gt.note(step="pboot", ok=ok, res=res, polls=polls, bytes=len(c["imga"]))
        if not (ok and res == 0):
            raise RuntimeError("pboot")
        time.sleep(2.0)                     # gen_rd
        ok, res, polls = gt.stream(c["imgb"], "pstr")
        gt.note(step="pstr", ok=ok, res=res, polls=polls, bytes=len(c["imgb"]))
        if not (ok and res == 0):
            raise RuntimeError("pstr")
        ok, res, polls = gt.go("pss", 1.0, 10)
        gt.note(step="session", ok=ok, res=res, polls=polls)
        if not (ok and res == 0):
            raise RuntimeError("session")
        fails = 0
        for t in (19, 25, 31, 1, 19):
            ns = gcr.sectors(t)
            op = 0x9f if t == 1 else 0x1f
            ok, res, polls, recs, per = gt.read(Srv4.cmd(g, op, t, range(ns)), ns)
            bad = bad_blocks(t, recs, pats, range(ns))
            good = ok and res == 0 and not bad and sorted(r[0] for r in recs) == list(range(ns))
            fails += not good
            gt.note(step="track %d%s" % (t, " recal" if op & 0x80 else ""), ok=ok, res=res, polls=polls, n=len(recs),
                    ms=round(per, 2), order=[r[0] for r in recs], bad=bad[:4], nbad=len(bad), good=good)
        ok, res, polls, recs, _ = gt.read(Srv4.cmd(g, 0x1f, 31, [3, 20, 5]), 3)
        good = ok and res == 0 and sorted(r[0] for r in recs[:2]) == [3, 5] and not bad_blocks(31, recs[:2], pats, (3, 5)) \
            and [r[0] for r in recs[2:]] == [FFSEC]
        fails += not good
        gt.note(step="31 [3,20,5]", ok=ok, res=res, polls=polls, order=[r[0] for r in recs], good=good)
        ok, res, polls, recs, _ = gt.read(Srv4.cmd(g, 0x1f, 31, range(17), bad=True), 17)
        good = ok and res == 0 and [r[0] for r in recs] == [FFSEC]
        fails += not good
        gt.note(step="bad checksum", ok=ok, res=res, polls=polls, order=[r[0] for r in recs], good=good)
        ok, res, polls, recs, _ = gt.read(Srv4.cmd(g, 0x1f, 19, [0, 7]), 2)
        good = ok and res == 0 and len(recs) == 2 and not bad_blocks(19, recs, pats, (0, 7))
        fails += not good
        gt.note(step="19 [0,7]", ok=ok, res=res, polls=polls, order=[r[0] for r in recs], good=good)
        ok, res, polls = gt.go("pex", 1.0, 10)
        gt.note(step="exit", ok=ok, res=res, polls=polls)
        fails += not (ok and res == 0)
        time.sleep(2.0)
        ok, res, polls = gt.go("pss", 1.0, 10)
        gt.note(step="session 2", ok=ok, res=res, polls=polls)
        fails += not (ok and res == 0)
        ok, res, polls, recs, _ = gt.read(Srv4.cmd(g, 0x1f, 25, [1, 2]), 2)
        good = ok and res == 0 and len(recs) == 2 and not bad_blocks(25, recs, pats, (1, 2))
        fails += not good
        gt.note(step="25 [1,2]", ok=ok, res=res, polls=polls, order=[r[0] for r in recs], good=good)
        ok, res, polls, _, _ = gt.read(bytes(26), 0, 1.0)
        gt.note(step="quit", ok=ok, res=res, polls=polls)
        fails += not (ok and res == 0)
        time.sleep(3.0)                     # the drive back in its ROM
        r = gt.script([6, 2, 6, 15] + op_open(15, 8, 15) + [4], 3.0)
        gt.note(step="dos back", **r)
        fails += not (r["ok"] and r["res"] == 0 and r["err"] and r["err"][0] in ("73", "00"))
        out["mute_s"] = round(time.time() - tm, 1)
        out["fails"] = fails
    except Exception as e:  # noqa: BLE001
        out["error"] = "%s: %s" % (type(e).__name__, e)
    finally:
        for item, v in changed.items():
            set_cfg(u, item, v)
        if changed:
            out["restored"] = {k: get_cfg(u, k) for k in changed}
            u.reset()
    print(json.dumps(out))
    sys.exit(0 if out.get("fails") == 0 and "error" not in out else 1)


if __name__ == "__main__":
    main()
