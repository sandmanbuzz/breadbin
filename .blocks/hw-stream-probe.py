#!/usr/bin/env python3
# /// block
# name = "hw-stream-probe"
# summary = "Capture the Ultimate debug stream in a given mode for a few seconds and summarise it: packets, sequence gaps, top addresses, flag values. Restores the mode."
# effects = "exec"
# example = ["--mode", "1541 Only", "--seconds", "2"]
#
# [returns]
# keys = ["mode", "packets", "gaps", "gap_sizes", "gap_spacing", "words", "top_addr", "flags", "cadence", "restored"]
# doc = "top_addr is the 12 most frequent addresses with counts; flags the distinct flag bytes with counts; hold tools/with-lock -r ultimate around the call"
#
# [params]
# mode = { type = "str", required = true, help = "Debug Stream Mode value, e.g. '1541 Only', '6510 & 1541'" }
# seconds = { type = "float", default = 2.0, help = "Capture time" }
# raw = { type = "path", default = "", help = "Also write the raw words (u32 LE) here" }
# baseline = { type = "str", default = "6510 Only", help = "Mode to restore afterwards" }
# cadence = { type = "str", default = "", help = "Address (hex) whose reads mark a fixed period (e.g. fffe, the IRQ vector): word counts between them, apart for intervals spanning a sequence gap (data lost there: short by 360 words a missed packet)" }
# ///
"""Probe a debug stream mode. Host is BREADBIN_ULTIMATE; the interface is found by routing toward it."""
import argparse, collections, json, os, socket, struct, sys, time, urllib.parse
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import ultimate

GROUP, PORT = "239.0.1.66", 11002
CFG = "/v1/configs/" + urllib.parse.quote("Data Streams") + "/" + urllib.parse.quote("Debug Stream Mode")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", required=True)
    ap.add_argument("--seconds", type=float, default=2.0)
    ap.add_argument("--raw", default="")
    ap.add_argument("--baseline", default="6510 Only")
    ap.add_argument("--cadence", default="")
    a = ap.parse_args()
    u = ultimate.Ultimate.from_env()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.connect((u.host, 80))
    me = s.getsockname()[0]
    s.close()
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    rx.bind(("", PORT))
    rx.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(GROUP) + socket.inet_aton(me))
    rx.settimeout(1.0)
    addr, flags, pk, gaps, words, last = collections.Counter(), collections.Counter(), 0, 0, 0, None
    started = False
    cad = int(a.cadence, 16) if a.cadence else None
    hits, gapat, gsz = [], [], collections.Counter()   # word indices of cadence reads; word index of each gap
    rawf = open(a.raw, "wb") if a.raw else None
    try:
        u.call("PUT", CFG, {"value": a.mode})
        u.stream_start("debug", GROUP)
        started = True
        end = time.time() + a.seconds
        while time.time() < end:
            try:
                d = rx.recv(2048)
            except socket.timeout:
                continue
            if len(d) < 1444:
                continue
            seq = struct.unpack_from("<H", d, 0)[0]
            if last is not None and seq != (last + 1) & 0xFFFF:
                gaps += 1
                gapat.append(words)
                gsz[(seq - last - 1) & 0xFFFF] += 1
            last = seq
            w = struct.unpack_from("<360I", d, 4)
            pk += 1
            if rawf:
                rawf.write(d[4:1444])
            words += 360
            for i, x in enumerate(w):
                addr[x & 0xFFFF] += 1
                flags[x >> 24] += 1
                if (x & 0xFFFF) == cad and x >> 24 & 1:
                    hits.append(words - 360 + i)
    finally:
        err = None
        try:
            if started:
                u.stream_stop("debug")
            u.call("PUT", CFG, {"value": a.baseline})
            got = u.call("GET", CFG)
            ok = a.baseline in json.dumps(got)
        except Exception as e:  # report, still exit non-zero
            ok, err = False, str(e)
    cadence = None
    if cad is not None:
        import bisect
        span, clean = collections.Counter(), collections.Counter()
        for h1, h2 in zip(hits, hits[1:]):
            k = bisect.bisect_right(gapat, h1)
            (span if k < len(gapat) and gapat[k] <= h2 else clean)[h2 - h1] += 1
        cadence = {"addr": a.cadence, "reads": len(hits), "clean": clean.most_common(5), "spanning_gap": span.most_common(5)}
    sp = collections.Counter((b - c) // 360 for c, b in zip(gapat, gapat[1:]))
    print(json.dumps({"mode": a.mode, "packets": pk, "gaps": gaps, "words": words,
                      "gap_sizes": sorted(gsz.items()), "gap_spacing": sp.most_common(4), "cadence": cadence,
                      "top_addr": [[f"{k:04x}", v] for k, v in addr.most_common(12)],
                      "flags": [[f"{k:02x}", v] for k, v in flags.most_common(12)],
                      "restored": ok, **({"error": err} if err else {})}))
    sys.exit(0 if ok else 1)


main()
