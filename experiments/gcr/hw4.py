#!/usr/bin/env python3
"""Path step 4's hardware gate (fast2.md): srv4, the resident server, booted on the physical 1541 the way
the module will boot it (M-W boot.s into $0500, M-E), then test_gcr_write.Srv4's sequence over the ATN link
with h4.s built -D HW on the C64. Media in drive 8 is sacrificial: a unique pattern is written to every
block of tracks 1, 19, 25 and 31 by the DOS (U2) first, the ground truth every read is compared with.

    BREADBIN_ULTIMATE=host tools/with-lock -r ultimate -- python3 experiments/gcr/hw4.py [--boot-track 18|17]

The Ultimate's own drives go off the bus (Serial Bus Mode "C64U <-> External", put back afterwards, also on
an error); the 1581 at --mute stays quiet by mute81.s (COUNT2: default 15, about 10 min, then it resets itself; hw4 stops before). No DMA
while IEC traffic may run: the debug stream (6510 w/IEC) gates every memory access on a cold bus and
shows each step's end (its write to done); the machine is rebooted (machine:reboot) before and after.
Prints one JSON object.
"""
import argparse, ftplib, json, os, random, signal, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, HERE)
import ultimate  # noqa: E402
import debugstream  # noqa: E402
import gcr  # noqa: E402
from margin import get_cfg, set_cfg  # noqa: E402
from test_gcr_write import Srv4, Srv5, Srv81, FFSEC, TGR, Seeker, rand_d81, d81_offset  # noqa: E402

TRACKS = (1, 19, 25, 31)
PAT, SCR, ERR, REC, DEST, IMG, SCRATCH = 0x4000, 0x9000, 0xc000, 0x1800, 0x2000, 0x4000, 0x3f
DEV = [8]                # the drive under test (--dev)
COLD = 100              # ms of a released bus before any memory access
JT = {"pboot": 1, "pstr": 2, "pss": 3, "prd": 4, "pex": 5, "pscr": 6, "pld": 7}
B_BLANK = "/SD/hw81-tmp.d81"
RESTORE_B = {}         # (category, item): the drive settings --mount-b changed (A off, B a 1581), put back after
LDB = 0x8c00             # a LOAD's bytes (--write: a block's GCR, 325), between the patterns and SCR


def pattern(seed, t, s):
    r = random.Random("%d/%d/%d" % (seed, t, s))
    return bytes(r.randrange(256) for _ in range(256))


class Retry:
    """The Ultimate's REST calls, retried on a timeout (every retry counted in the output: a timeout
    is evidence, not noise)."""
    def __init__(self, u, out):
        self.u, self.out = u, out

    def __getattr__(self, name):
        f = getattr(self.u, name)
        if name not in ("readmem", "writemem"):
            return f

        def g(*a):
            for i in range(3):
                try:
                    return f(*a)
                except ultimate.UltimateError as e:
                    if "timed out" not in str(e) or i == 2:
                        raise
                    self.out.setdefault("rest_retries", []).append("%s %s" % (name, hex(a[0])))
                    print("retry %s %s" % (name, hex(a[0])), file=sys.stderr, flush=True)
        return g


def load_run(u, prg):
    """The program in by DMA at READY (cold bus), read back, then RUN typed into the keyboard buffer. The
    firmware's run_prg once answered ok and loaded nothing (2026-12-01), and the old h4 left in memory ran."""
    body, end = prg[2:], 0x801 + len(prg) - 2
    u.writemem(0x801, body)
    if bytes(u.readmem(0x801, len(body))) != body:
        raise RuntimeError("h4 load: read back differs")
    u.writemem(0x2d, bytes([end & 255, end >> 8] * 3))  # VARTAB, ARYTAB, STREND
    u.writemem(0x277, b"RUN\r")
    u.writemem(0xc6, b"\x04")


class Gate:
    """Every memory access waits for a cold bus (the debug stream: no IEC line low for COLD ms, and h4
    spinning in disp); a step's end is its write to done, seen on the stream. No polling by DMA."""
    def __init__(self, u, c, w):
        self.u, self.c, self.hl, self.w, self.log = u, c, c["hl"], w, []

    def note(self, **kw):
        if self.w.mixed:
            kw["drive_resets"] = self.w.dr[0xFFFC]     # drive A reset-vector reads so far (6510 & 1541)
        self.log.append(kw)
        print(json.dumps(kw), file=sys.stderr, flush=True)

    def cold(self):
        self.w.cold(COLD, spin=self.hl["hgo"])

    def go(self, entry, tmo=60):
        """Start entry from disp; -> (ok, res, seconds). res is read only once the bus is cold again."""
        u, hl, w = self.u, self.hl, self.w
        self.cold()
        n0 = w.mark()
        t0 = time.time()
        u.writemem(hl["hgo"], bytes([JT[entry]]))
        if not w.wait(lambda: w.writes(hl["done"], n0), tmo):
            return False, None, round(time.time() - t0, 2)
        self.cold()
        return True, u.readmem(hl["res"], 1)[0], round(time.time() - t0, 2)

    def script(self, ops, tmo=300):
        u, hl = self.u, self.hl
        self.cold()
        u.writemem(SCR, bytes(ops) + b"\0")
        u.writemem(0xfb, bytes([SCR & 255, SCR >> 8]))
        u.writemem(ERR, bytes(256))
        ok, res, s = self.go("pscr", tmo)
        if not ok:
            return {"ok": ok, "res": res, "s": s, "err": []}
        ek = u.readmem(hl["ek"], 1)[0]
        err = bytes(u.readmem(ERR, ek)).decode("ascii", "replace") if ek else ""
        return {"ok": ok, "res": res, "s": s, "sts": u.readmem(hl["sts"], 1)[0],
                "kerr": u.readmem(hl["kerr"], 1)[0], "err": [err[i:i + 2] for i in range(0, len(err), 2)]}

    def stream(self, img, entry):
        u, hl = self.u, self.hl
        self.cold()
        u.writemem(IMG, img)
        u.writemem(0xfb, bytes([IMG & 255, IMG >> 8]))
        u.writemem(hl["cnt"], bytes([len(img) & 255, len(img) >> 8]))
        return self.go(entry)

    def read(self, cmd, nblk, load=None):
        """load: the bytes h4's pld sends after the command (a LOAD), then nblk records as prd's."""
        u, hl = self.u, self.hl
        self.cold()
        u.writemem(hl["cmdb"], cmd)
        u.writemem(hl["nblk"], bytes([nblk]))
        u.writemem(hl["n"], b"\0")
        if load is not None:
            u.writemem(LDB, load)
            u.writemem(hl["nld"], bytes([len(load) & 255, LDB & 255, LDB >> 8]))
        ok, res, polls = self.go("prd" if load is None else "pld")
        n = u.readmem(hl["n"], 1)[0] if ok else 0
        recs, per = [], 0
        if n:
            rec = u.readmem(REC, 5 * n)
            recs, per = Srv4.parse(rec, u.readmem(DEST, 256 * n), n)
            if n > 1 and "TGO" in self.c["t0"].H4X:
                self.tg = Srv4.tgo(u.readmem(TGR, 2 * n), rec, n)
        return ok, res, polls, recs, per


def op_cmd(lfn, s):
    s = s.encode("ascii") if isinstance(s, str) else s
    assert 0 < len(s) < 256
    return [1, lfn, len(s)] + list(s)


def op_open(lfn, dev, sa, name=b""):
    return [5, lfn, dev, sa, len(name)] + list(name)


def op_flush(dev):
    """Script ops (lfn 15 open): U1 reads of tracks 1 and 2, so a 1581 writes back its dirty track cache, which a
    reset (every run starts with one) would lose: a DOS write (N, a file, S) stays in that cache until the head
    leaves the track. Harmless on a 1541. Two error-channel reads into ERR."""
    return op_open(2, dev, 2, b"#") + sum((op_cmd(15, "U1 2 0 %d 0" % t) + [4] for t in (1, 2)), []) + [6, 2]


def mw(lfn, addr, data):
    out = []
    for i in range(0, len(data), 32):
        p = data[i:i + 32]
        a = addr + i
        out += op_cmd(lfn, b"M-W" + bytes([a & 255, a >> 8, len(p)]) + p)
    return out


def me(lfn, addr):
    return op_cmd(lfn, b"M-E" + bytes([addr & 255, addr >> 8]))


def bam():
    """18/0 of an empty disk: a random one makes every write 73 (DOS mismatch, byte 2 must be 'A')."""
    b = bytearray([18, 1, 0x41, 0])
    for t in range(1, 36):
        n = gcr.sectors(t)
        b += bytes([n, 0xFF, 0xFF, (1 << (n - 16)) - 1]) if t != 18 else bytes(4)
    b += b"HW4".ljust(16, b"\xa0") + b"\xa0\xa0" + b"H4" + b"\xa0" + b"2A" + b"\xa0" * 4
    return bytes(b.ljust(256, b"\0"))


def bad_blocks(t, recs, pats, want, idx):
    """idx: the disk ID's two bytes XORed (the header checksum is s ^ t ^ idx)."""
    bad = []
    for s_, ck, blk, hk in recs:
        x = 0
        for b in blk:
            x ^= b
        if s_ not in want or blk != pats.get((t, s_)) or ck != x or hk not in (None, s_ ^ t ^ idx):
            p = pats.get((t, s_), bytes(256))
            bad.append({"s": s_, "data": blk == p, "ck": ck == x, "hk": hk == s_ ^ t ^ idx,
                        "ndiff": sum(u != v for u, v in zip(blk, p)),
                        "is": ["%d/%d" % k for k, v in pats.items() if v == blk][:1], "head": blk[:8].hex()})
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--boot-track", type=int, default=18, help="the track the DOS reads last before boot (U1): ph1's branch, and where srv4 starts")
    ap.add_argument("--mute", type=int, default=10, help="device number of the 1581 to keep quiet (0: none)")
    ap.add_argument("--count2", type=int, default=15, help="mute81's COUNT2: the 1581's silence, about (COUNT2 - 1) x 41 s + 6.5 s; a run that outlasts it fails on the next ATN (the 1581 answers it)")
    ap.add_argument("--bus", default="", help="Serial Bus Mode (default: 'C64U <-> Internal' with --mount-b, else 'C64U <-> External')")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--seq", default="", help="whole-track reads in this order instead of 19,25,31,1r,19 (r: recalibrate first; T@H: seek T, accept H's headers)")
    ap.add_argument("--map", default="", help="tracks (1,19,...) to read one sector a command instead of the sequence: which sectors srv4 finds")
    ap.add_argument("--hcap", default="", help="tracks to capture raw header bytes on by hcap.s under the DOS (no boot): what srv4's header decode sees")
    ap.add_argument("--fill", type=lambda x: int(x, 0), default=0, help="--map: this byte in the unused want slots")
    ap.add_argument("--dev", type=int, default=8, help="the drive's bus number (Ultimate drive A: 9)")
    ap.add_argument("--mount-a", action="store_true", help="mount a fresh image on the Ultimate's drive A first (random data on every track, unlinked; removed after): the reference run; with --bus 'C64U <-> Internal' --dev 9")
    ap.add_argument("--dos", default="", help="only these DOS commands (separated by ';': a command may hold commas, N0:NAME,ID), the error channel read before the first and after each: the drive's state")
    ap.add_argument("--raw", action="store_true", help="--seq: the drive's own count, no Seeker (T@H probes need it)")
    ap.add_argument("--dosread", action="store_true", help="only the slow path: the DOS reads sectors 0 and n-1 of every track (errors), then 1/0 against the pattern")
    ap.add_argument("--smode", default="6510 w/IEC", help="debug stream mode; '6510 & 1541' also traces drive A (its reset-vector reads noted per step)")
    ap.add_argument("--cycles", type=int, default=1, help="--seq/--map: this many boots, each ended by QUIT and the DOS's checks (the fallback's path: srv4 -> DOS -> srv4)")
    ap.add_argument("--srv", type=int, default=4, choices=(4, 5, 81), help="the server: srv4, srv5 (kr's reader, the writer), or srv81 (the 1581: --dev, --seq tracks, --mount-b)")
    ap.add_argument("--probe", action="store_true", help="--write: map each written track raw (probe5) before and after its write: where our block lands, the tail gap left")
    ap.add_argument("--write", default="", help="--srv 5: write these sectors (T/S,...: a pattern of seed + 500) after a read of their track, each read back by the drive; the DOS reads them after QUIT")
    ap.add_argument("--no-write", action="store_true", help="skip writing the patterns (they are on the disk from an earlier run, same seed)")
    ap.add_argument("--up", default="", help="--srv 5: W2's up-link (h4's sn, up5) after the session instead of reads: sets UP1,UP2,UP3,UP4 separated by ';' (all: Srv5.UP_SETS), slow to fast, --up-n random pages each besides 4 fixed")
    ap.add_argument("--up-n", type=int, default=4)
    ap.add_argument("--ring", type=int, default=0, help="--up: keep the last N IEC edges; a stuck page writes the edges of the page before it and of the stuck step to --ring-out")
    ap.add_argument("--ring-out", default="", help="--ring: the JSON file: {first, last}, each [(word index, lines, 6510 address)]")
    ap.add_argument("--system", default="", help="Ultimate System Mode for the run (NTSC: the NTSC clock; NTSC-50 runs the PAL clock), put back after")
    ap.add_argument("--tgo", action="store_true", help="h4 TGO: each track step gets tgo, the send's cycles and send end to the next ready ([min, max])")
    ap.add_argument("--mr", default="", help="only M-R of the drive (--dev) at START-END (hex, inclusive) into the file --mr-out, 128 bytes a command, read back between scripts (no boot; local evidence: a ROM dump stays out of the repo)")
    ap.add_argument("--mr-out", default="", help="--mr: the file; --srv 81: the DOS-read tracks appended to it")
    ap.add_argument("--jtest", type=int, default=0, help="--jload: first write a test file of this many pages (78: 79 blocks) by the DOS, LOAD and compare it, scratch it after")
    ap.add_argument("--jload", default="", help="only timed KERNAL LOADs from --dev (JiffyDOS on the owner's machine): the directory ('$' alone: just that), then each of these names (comma separated, 79 blocks at most) to $4000, each timed by CIA2's cycle counter (no boot)")
    ap.add_argument("--mount-b", action="store_true", help="--srv 81: the Ultimate's drive B as a 1581 at --dev with a random D81 (unlinked; drive A off for the run; both put back after); with --bus 'C64U <-> Internal'")
    ap.add_argument("--b-blank", action="store_true", help="--mount-b: a blank D81 the firmware creates in " + B_BLANK + " (deleted after) instead of an upload: a firmware that drops bulk TCP data (POST and FTP STOR reset)")
    ap.add_argument("--put-only", action="store_true", help="writemem by PUTs only (a firmware whose POST bodies went missing, or were written as nothing)")
    a = ap.parse_args()
    a.bus = a.bus or ("C64U <-> Internal" if a.mount_b else "C64U <-> External")
    if a.cycles > 1 and not (a.seq or a.map):
        ap.error("--cycles needs --seq or --map")
    DEV[0] = a.dev
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))     # a kill still runs the restore

    if (a.write or a.up) and a.srv != 5:
        ap.error("--write and --up need --srv 5")
    t0 = Srv5("test_write") if a.srv == 5 else Srv81("test_boot_and_read") if a.srv == 81 else Srv4("test_boot_and_read")
    if a.srv in (5, 81) and a.system in ("NTSC", "PAL-60", "PAL-60/L"):
        t0.H4X = ("RG=15",)
    if a.tgo:
        t0.H4X += ("TGO",)     # h4's reads 15 after a flip at the NTSC clock: 14 is 13.7 us, under the drive's reaction
    c = t0.build(hw=True)
    if a.up:                    # the resident h4 has the first set's waits
        c = t0.up_build(c, up_sets(t0, a.up)[0], hw=True)
    c["t0"] = t0
    g, hl = c["gen_tabs"], c["hl"]
    prg = bytes([0x01, 0x08]) + c["h4"]
    with tempfile.TemporaryDirectory() as tmp:
        o = os.path.join(tmp, "m.o")
        subprocess.run(["ca65", "-D", "COUNT2=%d" % a.count2, os.path.join(HERE, "mute81.s"), "-o", o], check=True)
        subprocess.run(["ld65", "-t", "none", "-S", "0x0300", "-o", os.path.join(tmp, "m.bin"), o], check=True)
        mute = open(os.path.join(tmp, "m.bin"), "rb").read()
    with tempfile.TemporaryDirectory() as tmp:
        o = os.path.join(tmp, "h.o")
        subprocess.run(["ca65", os.path.join(HERE, "hcap.s"), "-o", o], check=True)
        subprocess.run(["ld65", "-t", "none", "-S", "0x0300", "-o", os.path.join(tmp, "h.bin"), o], check=True)
        c["hcap"] = open(os.path.join(tmp, "h.bin"), "rb").read()
    pats = {(t, s): pattern(a.seed, t, s) for t in TRACKS for s in range(gcr.sectors(t))}
    known = dict(pats)          # every block whose content is known: the patterns, and with --mount-a the image
    img = None
    if a.mount_a:
        img = bytearray()
        for t in range(1, 36):
            for s in range(gcr.sectors(t)):
                img += pats.get((t, s)) or (bam() if (t, s) == (18, 0) else pattern(a.seed + 1000, t, s))
                known[(t, s)] = bytes(img[-256:])
        img = bytes(img)
    assert len(pats) * 256 <= 0x8b00 - PAT

    changed, out = {}, {"boot_track": a.boot_track, "steps": []}
    u = Retry(ultimate.Ultimate.from_env(timeout=60), out)     # run_prg can take over 20 s (a slow reset)
    u.u.post_ok = not a.put_only
    w = debugstream.Watch(u, (hl["hgo"], hl["done"]), mode=a.smode, dwatch=(0xFFFC,), ring=a.ring)
    gt = Gate(u, c, w)
    gt.log = out["steps"]
    try:
        run(a, u, c, g, hl, gt, out, changed, prg, mute, pats, known, img)
    except Exception as e:  # noqa: BLE001
        out["error"] = "%s: %s" % (type(e).__name__, e)
    finally:
        if img is not None and out.get("mounted"):
            u.remove("a")
        if out.get("mounted_b"):
            u.remove("b")
        if out.get("b_blank"):  # the files API has no delete: FTP, one connection (its replies drift)
            f = ftplib.FTP(u.host, timeout=30)
            f.login()
            out["b_blank"] = f.delete(B_BLANK)
            f.close()
        for (cat, k), v in RESTORE_B.items():
            set_cfg(u, k, v, cat)
        if RESTORE_B:
            out["restored_b"] = {"%s/%s" % ck: get_cfg(u, ck[1], ck[0]) for ck in RESTORE_B}
        if w.started:
            out["stream"] = {"mode_back": w.stop(), "gaps": w.gaps, "words": w.n, "edges": w.edges, "drive_resets": w.dr.get(0xFFFC)}
        for item, v in changed.items():
            set_cfg(u, item, v)
        if changed:
            out["restored"] = {k: get_cfg(u, k) for k in changed}
        u.reboot()
    print(json.dumps(out))
    sys.exit(0 if out.get("fails") == 0 and "error" not in out else 1)


def run(a, u, c, g, hl, gt, out, changed, prg, mute, pats, known, img):
    cur = get_cfg(u, "Serial Bus Mode")
    if cur != a.bus:
        changed["Serial Bus Mode"] = cur
        set_cfg(u, "Serial Bus Mode", a.bus)
    if a.system:
        cur = get_cfg(u, "System Mode")
        if cur != a.system:
            changed["System Mode"] = cur
            set_cfg(u, "System Mode", a.system)
    out["config"] = {"System Mode": get_cfg(u, "System Mode"), "Serial Bus Mode": get_cfg(u, "Serial Bus Mode")}
    img81 = None
    if a.mount_b:
        for cat, k, v in (("Drive A Settings", "Drive", "Disabled"), ("Drive B Settings", "Drive", "Enabled"),
                          ("Drive B Settings", "Drive Type", "1581"), ("Drive B Settings", "Drive Bus ID", a.dev)):
            cur = get_cfg(u, k, cat)
            if str(cur) != str(v):
                RESTORE_B[(cat, k)] = cur
                set_cfg(u, k, v, cat)
        if a.b_blank:  # no upload: the firmware makes the image, the DOS's reads are the reference
            f = ftplib.FTP(u.host, timeout=30)
            f.login()
            there = B_BLANK.rsplit("/", 1)[1] in [n.rsplit("/", 1)[-1] for n in f.nlst(B_BLANK.rsplit("/", 1)[0])]
            f.close()
            if there:
                raise RuntimeError(B_BLANK + " exists: not ours to overwrite")
            u.call("PUT", "/v1/files" + B_BLANK + ":create_d81", {"diskname": "HW81"})
            out["b_blank"] = True
            u.mount("b", B_BLANK, type="d81", mode="unlinked")
        else:
            img81 = bytes(rand_d81(a.seed))
            u.mount("b", img81, type="d81", mode="unlinked", name="hw81.d81")
        out["mounted_b"] = [d for d in u.drives()["drives"] if "b" in d]
    if img is not None:
        u.mount("a", img, mode="unlinked", name="hw4.d64")
        out["mounted"] = True
        out["drives"] = [d for d in u.drives()["drives"] if "a" in d]
    u.reboot()
    time.sleep(3.0)
    gt.w.start()
    gt.w.cold(COLD)
    load_run(u, prg)
    gt.cold()                           # h4 spinning in disp
    if u.readmem(hl["hgo"], 1)[0] != 0 or bytes(u.readmem(hl["start"], 3)) != c["h4"][hl["start"] - 0x801:hl["start"] - 0x801 + 3]:
        raise RuntimeError("h4 not resident")
    if a.srv in (5, 81):
        u.writemem(c["t0"].UT, c["t0"].up_tables())   # W2's sn: every command and LOAD goes by the up-link
    if a.hcap:
        return hcap(a, u, c, g, gt, out)
    if a.mr:
        return mread(a, u, gt, out)
    if a.jload:
        return jload(a, u, gt, out)
    if a.srv == 81:
        return run81(a, u, c, gt, out, img81)
    if a.dos:
        ops = op_open(15, DEV[0], 15) + [4] + [4]
        for x in a.dos.split(";"):
            ops += op_cmd(15, x) + [4]
        r = gt.script(ops + op_flush(DEV[0]) + [6, 15])
        gt.note(step="dos", **r)
        out["fails"] = int(not (r["ok"] and r["res"] == 0))
        return
    if a.dosread:                       # the slow path: the DOS reads sectors 0 and n-1 of every track, then 1/0
        ops = op_open(15, DEV[0], 15) + op_open(2, DEV[0], 2, b"#")
        rs = [(t, s) for t in range(1, 36) for s in (0, gcr.sectors(t) - 1)] + [(1, 0)]
        for t, s in rs:
            ops += op_cmd(15, "U1 2 0 %d %d" % (t, s)) + [3, SCRATCH] + [4]
        gt.cold()
        t0 = time.time()
        r = gt.script(ops + [6, 2, 6, 15])
        dt = time.time() - t0
        gt.cold()
        blk = bytes(u.readmem(SCRATCH << 8, 256))
        bad = [(rs[i] if i < len(rs) else i, e) for i, e in enumerate(r["err"]) if e != "00"]
        gt.note(step="dosread", ok=r["ok"], res=r["res"], s=round(dt, 2), nerr=len(r["err"]), err_not_00=bad[:8],
                t1s0_pattern=blk == pats[(1, 0)])
        out["fails"] = int(not (r["ok"] and r["res"] == 0) or bool(bad) or blk != pats[(1, 0)])
        return
    # script A: the patterns by the DOS, then the DOS's head and $22 on the boot track
    keys = sorted(pats)
    ops = op_open(15, DEV[0], 15) + op_open(2, DEV[0], 2, b"#")
    if not a.no_write:
        for i, (t, s) in enumerate(keys):
            u.writemem(PAT + 256 * i, pats[(t, s)])
        for i, (t, s) in enumerate(keys):
            ops += op_cmd(15, "B-P 2 0") + [2, (PAT >> 8) + i] + op_cmd(15, "U2 2 0 %d %d" % (t, s)) + [4]
    ops += op_cmd(15, "U1 2 0 18 0") + [3, SCRATCH - 1] + [4]     # the BAM's ID, noted only
    # the header checksums take the ID the headers carry, which the DOS compares (error 29): $12/$13 the ID
    # it learnt at init, $16/$17 the last header it read (18's): a disk whose BAM text says otherwise reads
    ops += op_cmd(15, b"M-R\x12\x00\x06") + [7, 15, 6, SCRATCH - 2]
    ops += op_cmd(15, "U1 2 0 %d 0" % a.boot_track) + [3, SCRATCH] + [4]
    gt.cold()
    r = gt.script(ops)
    if r["err"] == ["73"]:      # the power-up message (a System Mode change resets the drive): the script stopped there
        gt.note(step="script A", err=r["err"], again=True)
        gt.cold()
        r = gt.script(ops)
    gt.note(step="script A", **{k: v for k, v in r.items() if k != "err"},
            err_not_00=[(i, e) for i, e in enumerate(r["err"]) if e != "00"], nerr=len(r["err"]))
    if not (r["ok"] and r["res"] == 0) or any(e != "00" for e in r["err"]):
        raise RuntimeError("script A failed")
    gt.cold()
    hid = bytes(u.readmem((SCRATCH - 2) << 8, 6))
    ident = hid[4:6]
    idx = ident[0] ^ ident[1]
    out["disk_id"] = ident.hex()
    out["bam_id"] = bytes(u.readmem(((SCRATCH - 1) << 8) + 0xa2, 2)).hex()
    if hid[0:2] != ident:
        raise RuntimeError("the DOS's IDs disagree: $12/$13 %s, $16/$17 %s" % (hid[0:2].hex(), ident.hex()))
    fails = 0
    for cy in range(a.cycles):
        if cy:                          # the DOS back (the fallback's state): it reads the boot track, which
            gt.note(step="cycle %d" % cy)  # ph1's branch needs, and srv4 boots again
            gt.cold()
            r = gt.script([6, 2, 6, 15] + op_open(15, DEV[0], 15) + op_open(2, DEV[0], 2, b"#")
                          + op_cmd(15, "U1 2 0 %d 0" % a.boot_track) + [3, SCRATCH] + [4])
            gt.note(step="DOS read %d/0" % a.boot_track, **r)
            if not (r["ok"] and r["res"] == 0 and r["err"] == ["00"]):
                raise RuntimeError("the DOS's read before boot, cycle %d" % cy)
        # script B: the 1581 muted, boot into drive 8's $0500, M-E (no CLOSE after it: ATN)
        ops = []
        if a.mute and not cy:          # mute81 once: its silence lasts COUNT2's time
            ops += op_open(14, a.mute, 15) + mw(14, 0x0300, mute) + me(14, 0x0300)
        ops += mw(15, 0x0500, c["boot"]) + me(15, 0x0500)
        tm = time.time()
        if a.mute and not cy:
            a.mute_end = tm + (a.count2 - 1) * 41 + 6.5
        r = gt.script(ops)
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
        ok, res, polls = gt.go("pss", 10)
        gt.note(step="session", ok=ok, res=res, polls=polls)
        if not (ok and res == 0):
            raise RuntimeError("session")
        if a.up:
            fails += up_sweep(a, u, c, g, gt)
        if a.map:
            out["map"] = {}
            for t in [int(x) for x in a.map.split(",")]:
                row = []
                for s in range(gcr.sectors(t)):
                    ok, res, polls, recs, _ = gt.read(Srv4.cmd(g, 0x1f, t, [s], fill=a.fill), 1)
                    got = [r[0] for r in recs]
                    row.append("+" if ok and res == 0 and got == [s] and not bad_blocks(t, recs, pats, [s], idx) else
                               "-" if got == [FFSEC] else "?%s/%s" % (res, got))
                out["map"][t] = "".join(x if len(x) == 1 else "[%d:%s]" % (s, x) for s, x in enumerate(row))
                gt.note(step="map %d" % t, row=out["map"][t])
                fails += row.count("+") != len(row)
            tracks = ()
        else:
            tracks = () if a.write else (a.seq or "19,25,31,1r,19").split(",")
        pl = [0.0, 0.0, None]

        def rd(cm, n):
            gt.tg = None
            ok, res, polls, recs, per = gt.read(cm, n)
            pl[0], pl[1], pl[2] = polls, per, gt.tg
            return ok, res, recs, per
        sk = Seeker(g, rd, ident)
        learnt = set()
        for t in tracks:
            t, _, h = t.partition("@")          # T@H: seek T, take H's headers (and density): where the head is
            t, rc = int(t.rstrip("r")), t.endswith("r")
            ns = gcr.sectors(int(h) if h else t)
            op = 0x9f if rc else 0x1f
            if h and not a.raw:                 # raw by nature: the drive's count, not the Seeker's
                raise SystemExit("T@H needs --raw")
            if a.raw:
                h = int(h) if h else t
                ok, res, polls, recs, per = gt.read(Srv4.cmd(g, op, h, range(ns), b=t), ns)
                ncmd = 1
            else:
                h, n0 = t, len(sk.log)
                ok, res, recs, ncmd = sk.get(t, range(ns), recal=rc)
                polls, per = pl[0], pl[1] if ncmd == 1 else 0   # ms a block: a one-command read only
                out.setdefault("seeker", []).append(sk.log[n0:])
            for s_, ck, blk, hk in recs:         # a track nobody patterned: its first clean read is the reference
                x = 0                           # (checked by the DOS after QUIT)
                for b in blk:
                    x ^= b
                if s_ < ns and x == ck and hk == s_ ^ h ^ idx and (h, s_) not in known:
                    known[(h, s_)] = blk
                    learnt.add((h, s_))
            bad = bad_blocks(h, recs, known, range(ns), idx)
            good = ok and res == 0 and not bad and sorted(r[0] for r in recs) == list(range(ns))
            fails += not good
            gt.note(step="track %d%s%s" % (t, " recal" if op & 0x80 else "", "@%d" % h if h != t else ""), ok=ok, res=res, polls=polls, cmds=ncmd, sk=sk.log[-ncmd:] if not a.raw else None, n=len(recs),
                    ms=round(per, 2), order=[r[0] for r in recs], rescued=[r[0] for r in recs if r[3] is None], bad=bad[:4], nbad=len(bad), good=good,
                    **({"tgo": pl[2]} if a.tgo and ncmd == 1 else {}))
        sl = c["srvl"]
        for ts in (a.write.split(",") if a.write else ()):
            rc = ts.endswith("r")
            t, s_ = (int(x) for x in ts.rstrip("r").split("/"))
            ns = gcr.sectors(t)
            n0 = len(sk.log)
            ok, res, recs, ncmd = sk.get(t, range(ns), recal=rc)  # the head's count learnt first (a write never
            for r in recs:                                         # recalibrates: the Seeker does, at SAFE)
                if sk.good(t, r):
                    known.setdefault((t, r[0]), r[2])              # the neighbours' reference: this read
            gt.note(step="read %d before the write" % t, ok=ok, res=res, cmds=ncmd, sk=sk.log[n0:], n=len(recs),
                    nbad=len(bad_blocks(t, recs, known, range(ns), idx)) if (t, 0) in known else None)
            def probe(when):
                recs = []
                for cm, n, ld in c["t0"].probe_cmds(c, t, b=t - sk.off):
                    okp, resp, _, recs, _ = gt.read(cm, n, load=ld)
                    if not (okp and resp == 0):
                        break
                good = okp and resp == 0 and len(recs) == 1
                m = c["t0"].map_raw(g, recs[0][2]) if good else b""
                ents = c["t0"].map_parse(m) if good else []
                sec = c["t0"].map_sectors(ents)
                gt.note(step="map %d/%d %s" % (t, s_, when), ok=okp, res=resp, n=len(sec), it=sec.get(s_),
                        sec=sorted(sec.items()), ents=ents, raw=m.hex())
                return good
            if a.probe:
                fails += not probe("before")
            data = pattern(a.seed + 500, t, s_)
            gb = gcr.datablock(data)
            ok1, res1, p1, recs1, _ = gt.read(c["t0"].load(g, 0x02, t, [s_], 240, 0x0100, sl["idle"]), 0, load=gb[:240])
            ok, res, polls, recs, _ = gt.read(c["t0"].load(g, 0x1e, t, [s_], 85, 0x0600, sl["wr"], b=t - sk.off,
                                                           hk=s_ ^ t ^ idx), 1, load=gb[240:])
            bad = bad_blocks(t, recs, {(t, s_): data}, [s_], idx)
            good = ok1 and res1 == 0 and not recs1 and ok and res == 0 and len(recs) == 1 and not bad
            fails += not good
            gt.note(step="write %d/%d" % (t, s_), ok=(ok1, ok), res=(res1, res), s=(p1, polls), order=[r[:2] for r in recs], bad=bad[:2], good=good)
            if good:
                known[(t, s_)] = data
                learnt.add((t, s_))
            if a.probe:
                fails += not probe("after")
        for t in sorted({int(ts.split("/")[0]) for ts in a.write.split(",")} if a.write else ()):
            ns = gcr.sectors(t)                     # every written track again: the neighbours intact
            ok, res, recs, ncmd = sk.get(t, range(ns))
            bad = bad_blocks(t, recs, known, range(ns), idx)
            good = ok and res == 0 and not bad and sorted(r[0] for r in recs) == list(range(ns))
            fails += not good
            gt.note(step="track %d after the writes" % t, ok=ok, res=res, cmds=ncmd, n=len(recs), bad=bad[:4], nbad=len(bad), good=good)
        if not (a.map or a.seq or a.write or a.up):
            break
        ok, res, polls, _, _ = gt.read(Srv4.quit(g), 0)
        gt.note(step="quit", ok=ok, res=res, polls=polls)
        time.sleep(3.0)
        r = gt.script([6, 2, 6, 15] + op_open(15, DEV[0], 15) + [4])
        gt.note(step="dos back", **r)
        if learnt:                          # what srv4 alone vouched for, checked by the DOS's read
            al, per, diff, errs, sok, nck = sorted(learnt), (0x8b00 - PAT) >> 8, [], [], True, 0
            for c0 in range(0, len(al), per):   # every one of them, a buffer's worth a script
                lt = al[c0:c0 + per]
                ops = [6, 15] + op_open(15, DEV[0], 15) + op_open(2, DEV[0], 2, b"#")
                for i, (t, s) in enumerate(lt):
                    ops += op_cmd(15, "U1 2 0 %d %d" % (t, s)) + [3, (PAT >> 8) + i] + [4]
                gt.cold()
                r = gt.script(ops + [6, 2, 6, 15])
                gt.cold()
                dos = bytes(u.readmem(PAT, 256 * len(lt)))
                diff += ["%d/%d" % k for i, k in enumerate(lt) if dos[256 * i:256 * i + 256] != known[k]]
                errs += [(lt[i], e) for i, e in enumerate(r["err"]) if e != "00"]
                sok &= bool(r["ok"] and r["res"] == 0) and len(r["err"]) == len(lt)
                nck += len(lt)
            gt.note(step="learnt by DOS", ok=sok, n=nck, of=len(learnt), differ=diff[:8],
                    ndiffer=len(diff), err_not_00=errs[:8])
            fails += bool(diff) or bool(errs) or not sok or nck != len(learnt)
    if a.map or a.seq or a.write or a.up:
        out["fails"] = fails
        return
    ok, res, polls, recs, _ = gt.read(Srv4.cmd(g, 0x1f, 31, [3, 20, 5], b=31 - sk.off), 3)
    good = ok and res == 0 and sorted(r[0] for r in recs[:2]) == [3, 5] and not bad_blocks(31, recs[:2], pats, (3, 5), idx) \
        and [r[:2] for r in recs[2:]] == [(FFSEC, 31)]
    fails += not good
    gt.note(step="31 [3,20,5]", ok=ok, res=res, polls=polls, order=[r[0] for r in recs], good=good)
    ok, res, polls, recs, _ = gt.read(Srv4.cmd(g, 0x1f, 31, range(17), bad=True, b=31 - sk.off), 17)
    good = ok and res == 0 and [r[:2] for r in recs] == [(FFSEC, 0)]
    fails += not good
    gt.note(step="bad checksum", ok=ok, res=res, polls=polls, order=[r[0] for r in recs], good=good)
    for b, n in ((31 - sk.off, 0), (31 - sk.off, 22), (0, 2), (43, 2)):    # the drive's range check
        ok, res, polls, recs, _ = gt.read(Srv4.cmd(g, 0x1f, 31, [3, 5], b=b, n=n), 2)
        good = ok and res == 0 and [r[:2] for r in recs] == [(FFSEC, 0)]
        fails += not good
        gt.note(step="range trk %d nwant %d" % (b, n), ok=ok, res=res, polls=polls, order=[r[0] for r in recs], good=good)
    time.sleep(3.0)                     # srv4's idle timeout (about 1.5 s) ends the session: prd reopens it
    ok, res, polls, recs, _ = gt.read(Srv4.cmd(g, 0x1f, 19, [0, 7], b=19 - sk.off), 2)
    good = ok and res == 0 and len(recs) == 2 and not bad_blocks(19, recs, pats, (0, 7), idx)
    fails += not good
    gt.note(step="19 [0,7] after 3 s", ok=ok, res=res, polls=polls, order=[r[0] for r in recs], good=good)
    ok, res, polls = gt.go("pex", 10)
    gt.note(step="exit", ok=ok, res=res, polls=polls)
    fails += not (ok and res == 0)
    time.sleep(2.0)
    ok, res, polls = gt.go("pss", 10)
    gt.note(step="session 2", ok=ok, res=res, polls=polls)
    fails += not (ok and res == 0)
    ok, res, polls, recs, _ = gt.read(Srv4.cmd(g, 0x1f, 25, [1, 2], b=25 - sk.off), 2)
    good = ok and res == 0 and len(recs) == 2 and not bad_blocks(25, recs, pats, (1, 2), idx)
    fails += not good
    gt.note(step="25 [1,2]", ok=ok, res=res, polls=polls, order=[r[0] for r in recs], good=good)
    ok, res, polls, _, _ = gt.read(Srv4.quit(g), 0)
    gt.note(step="quit", ok=ok, res=res, polls=polls)
    fails += not (ok and res == 0)
    time.sleep(3.0)                     # the drive back in its ROM
    r = gt.script([6, 2, 6, 15] + op_open(15, DEV[0], 15) + [4])
    gt.note(step="dos back", **r)
    fails += not (r["ok"] and r["res"] == 0 and r["err"] and r["err"][0] in ("73", "00"))
    out["mute_s"] = round(time.time() - tm, 1)
    if a.mute and time.time() > a.mute_end:
        out["mute_expired"] = True      # the 1581 may have answered ATN: the run's results are suspect
        fails += 1
    out["fails"] = fails


HOST_LABELS = ("hgo", "done", "res", "cmdb", "nblk", "n", "nld", "upt", "ek", "sts", "kerr", "cnt", "start", "disp")


def up_sets(t0, spec):
    return t0.UP_SETS if spec == "all" else [tuple(int(x) for x in z.split(",")) for z in spec.split(";")]


def up_sweep(a, u, c, g, gt):
    """W2 on the machine: up5 LOADed once; per set, sn's waits poked into the resident h4 (the layout is the
    same; only sn's bytes differ), then per page a 256-byte LOAD to $0100 jumping to up5, which sends the
    page back as a block. A step per set: exact pages, cycles a byte, ms for a 325-byte block."""
    t0, sl, hl, horg = c["t0"], c["srvl"], c["hl"], c["horg"]
    base = 0x801                        # the PRG's load address (horg is its start, past the BASIC stub)
    sets = up_sets(t0, a.up)
    rnd = random.Random(a.seed + 25)
    pats = [bytes(range(256)), bytes(256), b"\xff" * 256, bytes([0x55, 0xaa]) * 128]
    pats += [bytes(rnd.randrange(256) for _ in range(256)) for _ in range(a.up_n)]
    cur, fails, first, mk = c["h4"], 0, None, 0
    ok, res, _, _, _ = gt.read(t0.load(g, 0x02, 18, [0], len(c["up"]), 0x0600, sl["idle"]), 0, load=c["up"])
    if not (ok and res == 0):
        raise RuntimeError("up5's LOAD: ok %s res %s" % (ok, res))
    for ds in sets:
        cu = t0.up_build(c, ds, hw=True)
        # sn's waits move the code after it (and jt's entries); disp's loop, where the CPU spins, and the
        # host's labels must not move: then the whole image goes in while it spins (hgo 0 in it, as it is)
        dp, je = hl["disp"] - base, hl["jt"] - base
        if cu["horg"] != horg or len(cu["h4"]) != len(cur) or cu["h4"][dp:je] != cur[dp:je] \
                or any(cu["hl"][k] != hl[k] for k in HOST_LABELS + ("jt",)):
            raise RuntimeError("up %s: h4's disp or host labels moved" % (ds,))
        if cu["h4"] != cur:
            gt.cold()
            u.writemem(base, cu["h4"])
            cur = cu["h4"]
        bad, cycs, wrong, stuck = 0, [], [], None
        for k, d in enumerate(pats):
            if a.mute and time.time() > a.mute_end - 10:
                raise RuntimeError("the 1581's silence ends (--count2 %d): raise it" % a.count2)
            mprev, mk = mk or gt.w.mark(), gt.w.mark()
            if first is None and k == 1:
                first = gt.w.edges_since(mprev)
            ok, res, _, recs, _ = gt.read(t0.load(g, 0x02, 18, [0], 0, 0x0100, 0x0600), 1, load=d)
            if not ok:
                stuck = "page %d: no done" % k
                break
            tm = u.readmem(hl["upt"], 2)
            cycs.append(0xffff - (tm[0] | tm[1] << 8))
            page = t0.map_raw(g, recs[0][2]) if res == 0 and len(recs) == 1 else None
            if page != d:
                bad += 1
                wrong.append({"page": k, "res": res, "n": len(recs),
                              "diff": None if page is None else [i for i in range(256) if page[i] != d[i]][:12]})
                if page is None:
                    stuck = "page %d: no block (res %s)" % (k, res)
                    break
        cy = max(cycs) if cycs else 0
        good = bad == 0 and stuck is None
        fails += not good
        gt.note(step="up %s" % ",".join(map(str, ds)), good=good, pages=len(pats), bad=bad, wrong=wrong[:4],
                stuck=stuck, cycles=cycs, per_byte=round(cy / 256, 1), ms_325=round(cy / 256 * 325 / (1022.727 if a.system in ("NTSC", "PAL-60", "PAL-60/L") else 985.248), 1))
        if stuck:       # the drive is lost: the later sets would be too
            if a.ring_out:
                with open(a.ring_out, "w") as f:
                    json.dump({"first": first, "last": gt.w.edges_since(mprev), "stuck": stuck, "set": ds}, f)
            break
    return fails


def srv_decode(g, T, o):
    """srv4's header decode of o0..o4: (rd_unperm sector or None, rd_unperm track or None)."""
    a, b = T[4].get(o[2] & 0x0f), T[5].get(o[3])
    sec = g.rd_unperm(a ^ b) if a is not None and b is not None else None
    a, b = T[6].get(o[3] & 0x03), T[7].get(o[4])
    trk = g.rd_unperm((a + b + 1) & 255) if a is not None and b is not None else None
    return sec, trk


def hcap(a, u, c, g, gt, out):
    """Raw header bytes per track under the DOS: the true decode next to srv4's."""
    T = g.rd_tables()
    out["hcap"] = {}
    r = gt.script(op_open(15, DEV[0], 15) + [4] + op_open(2, DEV[0], 2, b"#"))
    gt.note(step="open", **r)
    for t in [int(x) for x in a.hcap.split(",")]:
        # the code after the read: the "#" buffer may be $0300
        r = gt.script(op_cmd(15, "U1 2 0 %d 0" % t) + [4] + mw(15, 0x0300, c["hcap"]) + me(15, 0x0300))
        time.sleep(1.0)
        ops = []
        for k in range(4):
            ad = 0x0400 + 128 * k
            ops += op_cmd(15, b"M-R" + bytes([ad & 255, ad >> 8, 128])) + [7, 15, 128, 0x36 + k]
        r2 = gt.script(ops, 20)
        raw = b"".join(bytes(u.readmem(0x3600 + 256 * k, 128)) for k in range(4))
        hdrs = []
        for i in range(0, 512, 8):
            rec = raw[i:i + 8]
            if rec[0] != 0x52:
                continue
            d = gcr.decode(rec[:5], strict=False)
            ss, st = srv_decode(g, T, rec)
            hdrs.append({"raw": rec.hex(), "true": [d[2], d[3]], "chk": d[1], "srv": [ss, st],
                         "ok": [ss, st] == [d[2], d[3]]})
        out["hcap"][t] = hdrs
        gt.note(step="hcap %d" % t, u1=r["err"], mr=r2["ok"], nhdr=len(hdrs),
                bad=sorted({h["true"][0] for h in hdrs if not h["ok"]}), good=sorted({h["true"][0] for h in hdrs if h["ok"]}))
    r = gt.script([6, 2, 6, 15] + op_open(15, DEV[0], 15) + [4])
    gt.note(step="dos back", **r)
    out["fails"] = 0


def mread(a, u, gt, out):
    """--mr: the drive's memory by M-R, 8 x 128 bytes a script into $3600-$3DFF."""
    lo, hi = (int(x, 16) for x in a.mr.split("-"))
    data = bytearray()
    r = gt.script(op_open(15, DEV[0], 15) + [4])
    gt.note(step="open", **r)
    for b0 in range(lo, hi + 1, 1024):
        ops, n = [], 0
        for k, ad in enumerate(range(b0, min(b0 + 1024, hi + 1), 128)):
            ln = min(128, hi + 1 - ad)
            ops += op_cmd(15, b"M-R" + bytes([ad & 255, ad >> 8, ln])) + [7, 15, ln, 0x36 + k]
            n += 1
        r = gt.script(ops, 60)
        if not (r["ok"] and r["res"] == 0):
            gt.note(step="mr $%04x" % b0, **r)
            out["fails"] = 1
            return
        for k in range(n):
            ad = b0 + 128 * k
            data += bytes(u.readmem(0x3600 + 256 * k, min(128, hi + 1 - ad)))
    r = gt.script([6, 15])
    with open(a.mr_out, "wb") as f:
        f.write(data)
    out["mr"] = {"start": lo, "bytes": len(data)}
    out["fails"] = 0


def jl_ld(u, gt, name):
    """LOAD name by h4's op 8 (lfn 1, sa 0, to PAT), timed by CIA2's cycle counter: (script result, bytes, ms;
    the clock PAL or NTSC by the KERNAL's flag $02A6)."""
    r = gt.script([8, DEV[0], PAT >> 8, len(name)] + list(name))
    gt.cold()
    tl, le, pal = bytes(u.readmem(gt.hl["tl"], 4)), u.readmem(gt.hl["le"], 2), u.readmem(0x2a6, 1)[0]
    ms = (0xFFFFFFFF - int.from_bytes(tl, "big")) * 1000 / (985248 if pal else 1022727)
    return r, le[0] + 256 * le[1] - PAT, round(ms, 1)


def jl_ls(u, gt):
    """The directory by LOAD "$": {name: (blocks, type)} (sa 0: its load address skipped)."""
    r, n, jif = jl_ld(u, gt, b"$")
    gt.note(step="LOAD $", ok=r["ok"], res=r["res"], sts=r.get("sts"), kerr=r.get("kerr"), bytes=n, ms=jif)
    if not (r["ok"] and r["res"] == 0) or not 0 < n < 0x5000:      # evidence: the same through a channel
        r = gt.script(op_open(15, DEV[0], 15) + [4] + op_open(2, DEV[0], 0, b"$") + [7, 2, 254, PAT >> 8, 6, 2, 4, 6, 15])
        gt.cold()
        gt.note(step="OPEN $", head=bytes(u.readmem(PAT, 40)).hex(), **r)
        raise RuntimeError("the directory")
    d, p, files = bytes(u.readmem(PAT, n)), 0, {}
    while p + 4 <= len(d) and d[p:p + 2] != b"\0\0":     # BASIC lines: link, blocks, text, 0
        e = d.index(0, p + 4)
        q = d[p + 4:e].split(b'"')
        if len(q) >= 3 and p > 0:
            files[q[1]] = (d[p + 2] + 256 * d[p + 3], q[2].strip().decode("ascii", "replace"))
        p = e + 1
    return files


JT_NAME = b"HW4JLT"


def jt_write(a, u, gt, out, files, flush=True):
    """--jtest: our own file of a.jtest pages, written by the DOS (refused if the name exists): its bytes.
    flush=False leaves the 1581's last track dirty in its cache (srv81's start must write it back)."""
    if JT_NAME in files:
        raise RuntimeError("%s is on the disk: not ours to overwrite" % JT_NAME.decode())
    body = bytes([PAT & 255, PAT >> 8]) + random.Random(a.seed).randbytes(256 * a.jtest - 2)
    gt.cold()
    u.writemem(PAT, body)
    out["jt_written"] = True
    r = gt.script(op_open(15, DEV[0], 15) + op_open(2, DEV[0], 2, JT_NAME + b",P,W")
                  + sum(([2, (PAT >> 8) + k] for k in range(a.jtest)), []) + [6, 2, 4] + (op_flush(DEV[0]) if flush else [4, 4]) + [6, 15], 600)
    gt.note(step="write " + JT_NAME.decode(), **r)
    if not (r["ok"] and r["res"] == 0 and r["err"][-3:] == ["00"] * 3):
        raise RuntimeError("the DOS's write of " + JT_NAME.decode())
    return body


def jt_scratch(u, gt, out):
    r = gt.script(op_open(15, DEV[0], 15) + op_cmd(15, b"S0:" + JT_NAME) + [4] + op_flush(DEV[0]) + [6, 15])
    gt.note(step="scratch " + JT_NAME.decode(), **r)
    out["jt_left"] = sorted(k.decode("ascii", "replace") for k in jl_ls(u, gt))


def jl(u, gt, files, names, body):
    """Timed LOADs (79 blocks at most: PAT up to SCR); body: the test file's bytes, its LOAD compared. -> fails"""
    fails = 0
    for name in names:
        if name not in files or files[name][0] > 79:
            raise RuntimeError("%s: not on the disk, or over 79 blocks" % name)
        r, n, jif = jl_ld(u, gt, name)
        good = r["ok"] and r["res"] == 0 and jif > 0
        if name == JT_NAME:
            gt.cold()
            good = good and n == len(body) - 2 and bytes(u.readmem(PAT, n)) == body[2:]
        fails += not good
        gt.note(step="LOAD %s" % name.decode(), ok=r["ok"], res=r["res"], sts=r.get("sts"), blocks=files[name][0],
                bytes=n, ms=jif, kbs=round(n / 1.024 / jif, 2) if jif else None,
                ms_block=round(jif / files[name][0], 1) if jif else None, good=good)
    return fails


def jload(a, u, gt, out):
    """--jload: the directory, then timed LOADs of the names (and with --jtest our own file, three times)."""
    files, names = jl_ls(u, gt), [x.encode("ascii") for x in a.jload.split(",") if x != "$"]
    out["dir"] = {k.decode("ascii", "replace"): v for k, v in files.items()}
    body = None
    try:
        if a.jtest:
            body = jt_write(a, u, gt, out, files)
            files = jl_ls(u, gt)
            names += [JT_NAME] * 3
        out["fails"] = jl(u, gt, files, names, body)
    finally:
        if out.get("jt_written"):
            jt_scratch(u, gt, out)


def run81(a, u, c, gt, out, img):
    """--srv 81: srv81 on the 1581 at --dev by M-W and M-E (no CLOSE after it: ATN), its tracks' reference
    first: the mounted image (--mount-b), else the DOS's U1 reads (their seconds a track: a sector-read
    baseline by the C64's KERNAL, JiffyDOS here). Then the session, each --seq track (default 1,39,40,41,80)
    as two commands of 20 sectors, a sector the track lacks, QUIT and the DOS's error channel and a U1."""
    t0, dev = c["t0"], DEV[0]
    tracks = [int(x) for x in (a.seq or "1,39,40,41,80").split(",")]
    ref = {}
    r = gt.script(op_open(15, dev, 15) + [4])
    gt.note(step="dos open", **r)
    if not (r["ok"] and r["res"] == 0):
        raise RuntimeError("the drive's error channel")
    for t in tracks:
        if img is not None:
            ref[t] = [img[d81_offset(t, s):d81_offset(t, s) + 256] for s in range(40)]
            continue
        ops = op_open(2, dev, 2, b"#")
        for s in range(40):
            ops += op_cmd(15, "U1 2 0 %d %d" % (t, s)) + [3, (PAT >> 8) + s] + [4]
        t1 = time.time()
        r = gt.script(ops + [6, 2])
        dt = time.time() - t1
        bad = [(s, e) for s, e in enumerate(r["err"]) if e != "00"]
        gt.note(step="dos track %d" % t, ok=r["ok"], res=r["res"], s=round(dt, 2), err_not_00=bad[:8])
        if not (r["ok"] and r["res"] == 0) or bad or len(r["err"]) != 40:
            raise RuntimeError("the DOS's reads of track %d" % t)
        gt.cold()
        blk = bytes(u.readmem(PAT, 40 * 256))
        ref[t] = [blk[256 * s:256 * s + 256] for s in range(40)]
        if a.mr_out:                    # --mr-out: the DOS's tracks, in --seq order (local evidence)
            with open(a.mr_out, "ab") as f:
                f.write(blk)
    body = None
    if a.jtest:     # a DOS write just before the session: what the 1581 still caches must survive QUIT's reset
        if {39, 40, 41} & set(tracks):
            raise RuntimeError("--srv 81 --jtest: not tracks 39-41 (the file's and the directory's: their reference is older)")
        gt.script([6, 15])
        body = jt_write(a, u, gt, out, jl_ls(u, gt), False)
        r = gt.script(op_open(15, dev, 15) + [4])
        gt.note(step="dos open", **r)
    ops = []
    for org, data in c["srv"]:
        ops += mw(15, org, data)
    r = gt.script(ops + me(15, c["srvl"]["start"]))
    gt.note(step="upload", **r)
    if not (r["ok"] and r["res"] == 0):
        raise RuntimeError("upload")
    time.sleep(0.5)
    ok, res, polls = gt.go("pss", 10)
    gt.note(step="session", ok=ok, res=res, polls=polls)
    if not (ok and res == 0):
        raise RuntimeError("session")
    fails = 0
    for t in tracks:
        for half in (range(20), range(20, 40)):
            ok, res, polls, recs, per = gt.read(t0.cmd81(1, t, half), len(half))
            bad = [{"s": s_, "data": blk == ref[t][s_] if s_ < 40 else None, "hk": hk, "head": blk[:8].hex()}
                   for s_, ck, blk, hk in recs if s_ not in half or blk != ref[t][s_] or hk != 0
                   or ck != _xor(blk)]
            good = ok and res == 0 and not bad and [r_[0] for r_ in recs] == list(half)
            fails += not good
            gt.note(step="track %d %d-%d" % (t, half[0], half[-1]), ok=ok, res=res, polls=polls, n=len(recs),
                    ms=round(per, 2), bad=bad[:4], nbad=len(bad), good=good)
    ok, res, polls, recs, per = gt.read(t0.cmd81(1, tracks[0], [3, 40]), 2)
    good = (ok and res == 0 and [r_[:2] for r_ in recs[1:]] == [(FFSEC, tracks[0])]
            and len(recs) == 2 and recs[0][2] == ref[tracks[0]][3])
    fails += not good
    gt.note(step="sector 40", ok=ok, res=res, recs=[r_[:2] for r_ in recs], good=good)
    ok, res, polls, recs, per = gt.read(t0.cmd81(0, 0, []), 0)
    gt.note(step="QUIT", ok=ok, res=res)
    fails += not (ok and res == 0)
    time.sleep(3.0)
    r = gt.script([4] + op_open(2, dev, 2, b"#") + op_cmd(15, "U1 2 0 %d 5" % tracks[0]) + [3, SCRATCH] + [4] + [6, 2, 6, 15])
    gt.cold()
    blk = bytes(u.readmem(SCRATCH << 8, 256))
    good = r["ok"] and r["res"] == 0 and r["err"][-1:] == ["00"] and blk == ref[tracks[0]][5]
    gt.note(step="DOS after QUIT", ok=r["ok"], res=r["res"], err=r["err"], block=blk == ref[tracks[0]][5], good=good)
    fails += not good
    if body is not None:
        files = jl_ls(u, gt)
        out["dir_after"] = {k.decode("ascii", "replace"): v for k, v in files.items()}
        fails += jl(u, gt, files, [JT_NAME], body) if JT_NAME in files else 1
        if JT_NAME in files:
            jt_scratch(u, gt, out)
    out["fails"] = fails


def _xor(b):
    x = 0
    for v in b:
        x ^= v
    return x


if __name__ == "__main__":
    main()
