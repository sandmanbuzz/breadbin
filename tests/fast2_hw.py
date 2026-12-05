"""Hardware bench of /lib/km/fast2 on a 1581 (no test_ prefix: not in the shards, needs the bench).

    BREADBIN_TARGET=ultimate BREADBIN_ULTIMATE_BUS=9 BREADBIN_D81_BUS=10 \\
        tools/with-lock -r ultimate -- python3 tests/fast2_hw.py [--quiet 30]

Boots tests' image from the Ultimate's drive A and mounts the 1581 on BREADBIN_D81_BUS (formats it when the
mount fails: the bench's media is ours). Writes /z (136 blocks of zeros), /s (1 block) and, if missing, /as (a copy of
/bin/as), then times `cp /mnt/z /dev/null` and `cp /mnt/s /dev/null` without and with fast2; the ms a block is
the difference over 135 blocks, the command's own load cancelling out. Times come from the machine's jiffy
clock (`zeros` alone prints it), bracketing the command on one line; while it runs nothing is read over REST
(a read halts the CPU) for --quiet seconds. Prints one JSON object and exits 0 when every check held.
"""
import argparse
import json
import os
import re
import sys
import time

import numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
from vicetest import make_target, command_end_row  # noqa: E402
from vprof import load_labels  # noqa: E402
from debugstream import Watch  # noqa: E402

IMAGE = os.path.join(ROOT, "build", "breadbin.d64")


def bsd_sum(b):
    """The BSD 16-bit checksum that src/bin/sum.s prints."""
    s = 0
    for c in b:
        s = ((s >> 1) | (s & 1) << 15) + c & 0xFFFF
    return s


def lbl_list(path, base=0, pre=""):
    """[(address, name)] of the global labels in an ld65 -Ln file."""
    with open(path, encoding="utf-8") as fh:
        return [(int(m.group(1), 16) + base, pre + m.group(2)) for m in (re.match(r"al ([0-9A-Fa-f]+) \.(\S+)", ln) for ln in fh)
                if m and not m.group(2).startswith(("@", "__"))]


def hwprof(h, mods, nz, top=40):
    """Cycles by label: kernel labels, module labels in their pages, else a page bucket. ms are per block of /z."""
    if h is None:
        return None
    import bisect
    lb = sorted(lbl_list(os.path.join(ROOT, "build", "kernel.lbl")))
    rng, kn = [], {x[1] for x in lb}
    for n, b, k in mods:
        f = os.path.join(ROOT, "build", "mod", n + ".lbl")
        if os.path.exists(f):
            src = os.path.join(ROOT, "src", "mod", n + ".s")
            drv = set()     # labels of code assembled for elsewhere (.org .. .reloc: a drive program)
            if os.path.exists(src):
                on = False
                for ln in open(src, encoding="utf-8"):
                    on = on or ln.startswith(".org")
                    if ln.startswith(".reloc"):
                        on = False
                    m = re.match(r"([A-Za-z_]\w*)\s*(:|=)", ln)
                    if on and m:
                        drv.add(m.group(1))
            ml = [(a, nm) for a, nm in lbl_list(f, b, n + ":") if nm[len(n) + 1:] not in kn | drv]
            rng.append((b, b + 256 * k, sorted(ml)))
    keys = [x[0] for x in lb]
    acc = {}
    for ad in [int(i) for i in np.flatnonzero(h)]:
        c = int(h[ad])
        if 0xD000 <= ad < 0xE000:
            name = "io $%03Xx" % (ad >> 4)
        elif ad < 0x0800:
            name = "zp" if ad < 0x100 else "stack" if ad < 0x200 else "low $%02Xxx" % (ad >> 8)
        else:
            name = None
            for b, e, ml in rng:
                if b <= ad < e:
                    j = bisect.bisect_right([x[0] for x in ml], ad) - 1
                    name = ml[j][1] if j >= 0 else "%s?" % ml[0][1]
                    break
            if name is None:
                j = bisect.bisect_right(keys, ad) - 1
                name = lb[j][1] if j >= 0 and ad >= 0xA300 else "pool $%02Xxx" % (ad >> 8)
        acc[name] = acc.get(name, 0) + c
    tot = sum(acc.values())
    ms = lambda c: round(c / 985.248 / nz, 2)
    return {"cycles": tot, "ms_block": ms(tot), "top": [[k, ms(c)] for k, c in sorted(acc.items(), key=lambda x: -x[1])[:top]],
            "raw": [[int(i), int(h[i])] for i in np.flatnonzero(h)]}   # every address's cycles: hwprof again offline


def main(argv=None, target=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--bus", type=int, default=int(os.environ.get("BREADBIN_D81_BUS", "10")))
    ap.add_argument("--quiet", type=float, default=30.0, help="seconds left alone after a timed command")
    ap.add_argument("--wquiet", type=float, default=200.0, help="the same for the 136-block write (about 130 s on the FNX)")
    ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--sparse", type=float, default=15.0, help="s between screen reads around fast2 (0: poll as v.run)")
    ap.add_argument("--stream", action="store_true", help="IEC lines from the debug stream around the cp of /s x3")
    ap.add_argument("--blocks", type=int, default=136, help="blocks in /z (c64fs keeps at most 140)")
    ap.add_argument("--stress", type=int, default=0, help="with fast2 only: N rounds of cp /bin/as /mnt/as2, sum /mnt/as2, cp /mnt/z /dev/null; counters each round")
    ap.add_argument("--ro", action="store_true", help="with --stress: reads only (sum /mnt/as in place of the copy)")
    ap.add_argument("--check", action="store_true", help="only read what is there after the mount (ls, df, sums): no writes")
    ap.add_argument("--wr", action="store_true", help="time a rewrite of /z and a copy of /as, std then fast2 (writes); the copy is read back")
    ap.add_argument("--ring", type=int, default=600000, help="with --stream: IEC edges kept")
    ap.add_argument("--ring-out", default="", help="with --stream --stress: a round that fell back saves its edges to PREFIX<round>.json")
    ap.add_argument("--hist", action="store_true", help="with --stream: cycles by label in fast2's read of /z (the bus, every cycle)")
    a = ap.parse_args(argv)
    NZ = a.blocks
    steps, ok, out = [], True, {}

    def step(name, r, good=True):
        nonlocal ok
        ok = ok and good
        steps.append({"step": name, "ok": good, "out": r[-200:] if isinstance(r, str) else r})

    with target or make_target(IMAGE) as v:
        v.wait_shell()

        W, wire = [None], {}

        def timed(cmd, quiet=None, label="", k=1, arm=False):
            """Seconds by the machine's clock for cmd (k > 1: cmd k times in one line, a list of k), nothing read
            while it runs (if the quiet covers it). The label goes on screen first and to stderr with the wall
            time, for whoever watches the drive."""
            line = "zeros;" + ";zeros;".join([cmd] * k) + ";zeros"
            n0 = W[0].n if W[0] else 0
            v.type("clear\n")
            v._pause(1.0)
            if label:
                print(f"{time.strftime('%H:%M:%S')} {label}: {cmd}", file=sys.stderr, flush=True)
                v.type(f"echo {label}\n")
                v._pause(1.0)
            if arm:
                W[0].hist_arm(0xD020)
            v.type(line + "\n")
            v._pause(quiet or a.quiet)

            def nums(ls):
                at = next((i for i in range(len(ls) - 1, -1, -1) if "$ zeros;" in ls[i]), None)  # the line may wrap
                return [] if at is None else [int(x) for x in ls[at + 1:] if re.fullmatch(r"\d+", x)][:k + 1]
            lines = v.screen_lines()
            if len(nums(lines)) < k + 1:          # not done in the quiet: poll (noted)
                v._wait(lambda ls: len(nums(ls)) >= k + 1, 900, what=cmd)
                lines = v.screen_lines()
                step(f"{cmd}: outran the quiet, polled", "\n".join(lines), True)
            n = nums(lines)
            if len(n) < k + 1:
                step(f"{cmd}: no clock", "\n".join(lines), False)
                return None
            d = [round(((n[i + 1] - n[i]) & 0xFFFF) / 60.0, 3) for i in range(k)]
            if W[0]:  # the true time: zeros' $D020 writes, cycle-stamped by the stream (985,248 Hz)
                W[0].wait(lambda: len(W[0].writes(0xD020, after=n0)) >= k + 1, 5)
                mk = [i for i, _ in W[0].writes(0xD020, after=n0)][:k + 1]
                if len(mk) == k + 1:
                    wire[label or cmd] = ([round((mk[i + 1] - mk[i]) / 985248, 3) for i in range(k)], mk)
            return d[0] if k == 1 else d

        def qrun(cmd, timeout=300, first=None, gap=None):
            """v.run with sparse screen reads: type, leave the machine alone first s, then read every gap s.
            A REST read halts the CPU (DMA); spacing them keeps the harness out of the fallback count."""
            if not a.sparse:
                return v.run(cmd, timeout=timeout)
            v.type("clear\n")
            v._pause(1.0)
            v.type(cmd + "\n")
            v._pause(first or a.sparse)
            want, t0 = "$ " + cmd.strip(), time.monotonic()
            while True:
                if W[0]:    # every REST read halts the CPU (rx misses its window): wait for a quiet bus on the stream
                    W[0].cold(ms=3000, tmo=max(5, timeout - (time.monotonic() - t0)))
                ls = v.screen_lines()
                i = command_end_row(ls, want)
                if i is not None:
                    for j in range(i + 1, len(ls)):
                        if v.PROMPT.match(ls[j]):
                            return "\n".join(ls[i + 1:j])
                if time.monotonic() - t0 > timeout:
                    raise TimeoutError(f"{cmd}: {ls}")
                v._pause(gap or a.sparse)

        r = v.run("mod load /lib/km/d81")
        step("mod load d81", r, r == "")
        mnt = f"mount {a.bus} /mnt"
        r = v.run(mnt)
        if r != "":
            step("mount (failed: formatting)", r, True)
            v.type(f"clear\nformat {a.bus} c64fs vol\n")
            v.wait_for("(y/n)")
            v.type("y\n")
            step("format", v.wait_for("done", timeout=3600)[-200:], True)
            r = v.run(mnt)
        step("mount", r, r == "")
        if r != "":
            print(json.dumps({"ok": False, "steps": steps}))
            return 1
        if a.check:
            for c in ("ls -l /mnt", "df", "wc /mnt/z", "sum /mnt/z", "wc /mnt/as", "sum /mnt/as"):
                out[c] = qrun(c)
            print(json.dumps({"ok": ok, "results": out, "steps": steps}))
            return 0
        have = v.run("ls -l /mnt")
        if not re.search(rf"\b{NZ * 256} z\b", have):
            v.run("rm /mnt/z")
            out["write_z_s"] = timed(f"zeros {NZ} >/mnt/z", a.wquiet, "std write z")
        if not re.search(r"\b256 s\b", have):
            v.run("rm /mnt/s")
            out["write_s_s"] = timed("zeros 1 >/mnt/s", label="std write s")
        if "7527" not in v.run("ls -l /mnt"):
            v.run("rm /mnt/as")
            r = v.run("cp /bin/as /mnt/as", timeout=1800)
            step("cp /bin/as /mnt/as", r, r == "")
        def readback():  # wc and the BSD sum of /mnt/as (src/bin/sum.s): each a full read
            return [qrun("wc /mnt/as"), qrun("sum /mnt/as")]

        truth = ["102 2065 7527 /mnt/as", str(bsd_sum(open(os.path.join(ROOT, "build", "root", "bin", "as"), "rb").read()))]
        r = qrun("sum /bin/as")
        step("sum /bin/as on the boot drive", [r, truth[1]], r == truth[1])
        for i in range(2):  # a stale /mnt/as (an older build's, same size) is copied again
            ref = readback()
            ref[0] = " ".join(ref[0].split())
            if ref == truth or i:
                break
            v.run("rm /mnt/as")
            r = v.run("cp /bin/as /mnt/as", timeout=1800)
            step("cp /bin/as /mnt/as (stale)", r, r == "")
        step("as read back by the std path", ref, ref == truth)
        step("ls", v.run("ls -l /mnt"), True)

        def atn(ring, gaps):
            """ATN-low periods on the wire, each [ms from the first fall, ms held low, line changes until the next
            fall, the longest ms between changes after the rise (the job), ms from the last change to the next fall
            (the host's own work)], and the stream's gaps."""
            r, prev, last = [], 0x40, None
            for i, ln, pc in ring:
                if prev & 0x40 and not ln & 0x40:
                    if r:
                        r[-1][5] = i - last
                    r.append([i, None, 0, 0, i, 0])
                elif ln & 0x40 and not prev & 0x40 and r:
                    r[-1][1] = i
                elif r:
                    r[-1][2] += 1
                    if r[-1][1] is not None:
                        r[-1][3] = max(r[-1][3], i - last)
                last, prev = i, ln
            t0 = r[0][0] if r else 0
            f = lambda c: round(c / 985.248, 1)
            return {"gaps": gaps, "n": len(r), "atn": [[f(i - t0), f((e or i) - i), k, f(g), f(t)] for i, e, k, g, _, t in r]}

        def mods():  # [(name, base, pages)] of the loaded modules (an idle read of the screen)
            return [(n, int(p) << 8, int(k)) for n, p, k in re.findall(r"\((\w+)\): page (\d+), pages (\d+)", qrun("mod ls"))]

        def bench(tag):
            for i in range(a.reps):
                hz = bool(a.hist and W[0] and i == 0)
                out[f"{tag}_z_s_{i}"] = timed("cp /mnt/z /dev/null", label=f"{tag} read z {i + 1}/{a.reps}", arm=hz)
                if hz:
                    out[f"{tag}_hist_z"] = hwprof(W[0].hist_counts(), mods(), NZ)
                if W[0] and i == 0 and f"{tag} read z 1/{a.reps}" in wire:
                    m = wire[f"{tag} read z 1/{a.reps}"][1]
                    out[f"{tag}_atn_z"] = atn([e for e in list(W[0].ring) if m[0] <= e[0] <= m[-1]], W[0].gaps)
                out[f"{tag}_s_s_{i}"] = timed("cp /mnt/s /dev/null", label=f"{tag} read s {i + 1}/{a.reps}")
            c0 = ctr() if tag == "fast2" else None
            out[f"{tag}_s_x3"] = timed("cp /mnt/s /dev/null", k=3, label=f"{tag} read s x3")   # first use vs warm
            if W[0]:
                m = wire[f"{tag} read s x3"][1]
                out[f"{tag}_atn"] = atn([e for e in list(W[0].ring) if m[0] <= e[0] <= m[-1]], W[0].gaps)
            if c0:
                out["fast2_ctr_s_x3"] = [c0, ctr()]
            out[f"{tag}_echo_x3"] = timed("echo", k=3, label=f"{tag} echo x3")                   # the load of a command
            zs = [out[f"{tag}_z_s_{i}"] for i in range(a.reps)]
            ss = [out[f"{tag}_s_s_{i}"] for i in range(a.reps)]
            if None not in zs + ss:
                out[f"{tag}_ms_block"] = round((min(zs) - min(ss)) * 1000 / (NZ - 1), 1)
                out[f"{tag}_B_s"] = round(254 * (NZ - 1) / (min(zs) - min(ss)))

        try:  # whatever fails, the results so far are printed
            if a.stream:
                W[0] = Watch(v.u, watch=(0xD020,), ring=a.ring).start()
            if not a.stress:
                bench("std")
            def wbench(tag):
                v.run("rm /mnt/z")
                c0 = ctr() if tag == "fast2" else None
                out[f"{tag}_rewrite_z_s"] = timed(f"zeros {NZ} >/mnt/z", a.wquiet, f"{tag} rewrite z")
                v.run("rm /mnt/as2")
                if c0:
                    out["fast2_ctr_rewrite"] = [c0, ctr()]
                out[f"{tag}_cp_as_s"] = timed("cp /bin/as /mnt/as2", 60, label=f"{tag} cp as")  # 31 s std: a REST read inside it halts the CPU mid-byte
                r = qrun("sum /mnt/as2")
                step(f"{tag} as2 read back", [r, truth[1]], r == truth[1])
                v.run("rm /mnt/as2")
                out[f"{tag}_ls"] = v.run("ls -l /mnt")
            if a.wr and not a.stress:
                wbench("std")
            r = v.run("mod load /lib/km/fast2")
            step("mod load fast2", r, r == "")
            ls = qrun("mod ls")
            m = re.search(r"fast2\S*[^\n]*?page (\d+)", ls)
            step("mod ls", ls, m is not None)
            lb = load_labels(os.path.join(ROOT, "build", "mod", "fast2.lbl"))

            def ctr():  # state, carried, fell back, why (M-E refused, timeout, job status, checksum); read idle only
                if not m:
                    return None
                b = (int(m.group(1)) << 8) + lb["state"]
                x = list(v.mem(b, max(lb["f2_ri"], lb.get("f2_dg", 0) + 11) - lb["state"] + b))
                o, w, t = lb["f2_ng"] - lb["state"], lb["f2_why"] - lb["state"], lb["f2_tj"] - lb["state"]
                return {"state": x[:4], "carried": x[o] | x[o + 1] << 8, "fell_back": x[o + 2] | x[o + 3] << 8,
                        "why": x[w:w + 5], "s_to_job_end": round((x[t] | x[t + 1] << 8) / 60, 2),
                        "s_in_one": round((x[t + 2] | x[t + 3] << 8) / 60, 2),
                        "ring": ring(x), "fl": x[lb["f2_fl"] - lb["state"]:lb["f2_fl"] - lb["state"] + 10], "dg": x[lb["f2_dg"] - lb["state"]:lb["f2_dg"] - lb["state"] + 11]}

            def ring(x):  # the last 16 blocks, oldest first: [jiffies to the job's end, track, sector]
                r, i = lb["f2_rd"] - lb["state"], x[lb["f2_ri"] - lb["state"]]
                return [[x[r + j], x[r + 16 + j], x[r + 32 + j]] for j in [(i + k) % 16 for k in range(16)]]
            if a.stress:
                rounds, bad = [], 0
                out["stress"] = rounds              # kept round by round: a later failure keeps them
                nf0 = ctr()["fell_back"]
                for i in range(a.stress):
                    m0, g0 = (W[0].mark(), W[0].gaps) if W[0] else (0, 0)
                    qrun("rm /mnt/as2", first=10)    # no REST read while fast2 moves a block: a read halts the CPU
                    print(f"{time.strftime('%H:%M:%S')} stress {i + 1}/{a.stress}", file=sys.stderr, flush=True)
                    r = "" if a.ro else qrun("cp /bin/as /mnt/as2", first=60)
                    s2 = qrun("sum /mnt/as" if a.ro else "sum /mnt/as2", first=20)
                    r2 = qrun("cp /mnt/z /dev/null", first=20)
                    c = ctr()
                    bad += s2 != truth[1]
                    rounds.append([s2, r, r2, c["carried"], c["fell_back"], c["why"], c["fl"], c.get("dg")])
                    if W[0]:
                        rounds[-1].append(W[0].gaps - g0)
                        if a.ring_out and c["fell_back"] > nf0:
                            e = W[0].edges_since(m0)
                            with open(f"{a.ring_out}{i + 1}.json", "w") as f:
                                json.dump([[int(x) for x in t] for t in e], f)
                            rounds[-1].append(len(e))
                    nf0 = c["fell_back"]
                    print(f"round {i + 1}: {json.dumps(rounds[-1])}", file=sys.stderr, flush=True)
                step("stress: every as2 sums right", bad, bad == 0)
                c = ctr()
                step("stress: none fell back", c, c["fell_back"] == 0)
                v.run("rm /mnt/as2")
                v.run("umount /mnt")
            else:
                bench("fast2")
                ctr_bench = ctr()
                if a.wr:
                    wbench("fast2")
                got = readback()
                got[0] = " ".join(got[0].split())
                bad = [(i, truth[i], got[i]) for i in range(len(truth)) if truth[i] != got[i]]
                step("as read back through fast2", bad or got[0], not bad)
                out["fast2_ctr_bench"] = ctr_bench
                out["fast2_ctr_end"] = ctr()
                ok_ctr = out["fast2_ctr_end"] and out["fast2_ctr_end"]["carried"] > 0 and out["fast2_ctr_end"]["fell_back"] == 0
                step("fast2 carried, none fell back", out["fast2_ctr_end"], bool(ok_ctr))
                v.run("umount /mnt")
        except Exception as e:
            step("exception", f"{type(e).__name__}: {str(e)[-1500:]}", False)
        finally:
            if W[0]:
                out["stream_mode_back"] = W[0].stop()
                out["stream_gaps"] = W[0].gaps
                out["wire_s"] = {k2: v2[0] for k2, v2 in wire.items()}
                for t in ("std", "fast2"):
                    z, s1 = wire.get(f"{t} read z 1/{a.reps}"), wire.get(f"{t} read s 1/{a.reps}")
                    if z and s1:
                        out[f"{t}_wire_ms_block"] = round((z[0][0] - s1[0][0]) * 1000 / (NZ - 1), 1)
    print(json.dumps({"ok": ok, "results": out, "steps": steps}))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
