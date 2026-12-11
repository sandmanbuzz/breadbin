#!/usr/bin/env python3
# /// block
# name = "hw-stream-probe"
# summary = "Capture the Ultimate debug stream for a while: packets, sequence gaps with times, NIC deltas"
# effects = "network"
# example = ["--mode", "1541 Only", "--seconds", "2"]
#
# [returns]
# keys = ["mode", "packets", "gaps", "gap_sizes", "words_per_packet", "malformed", "gap_spacing", "words", "top_addr", "flags", "cadence", "window", "nic", "restored"]
# doc = "gap_spacing is words between gaps; window is the UTC time of the first and last packet; nic the receiving interface's counter deltas over the capture; top_addr is the 12 most frequent addresses with counts; flags the distinct flag bytes with counts; hold tools/with-lock -r ultimate around the call"
#
# [params]
# mode = { type = "str", required = true, help = "Debug Stream Mode value, e.g. '1541 Only', '6510 & 1541'" }
# seconds = { type = "float", default = 2.0, help = "Capture time" }
# raw = { type = "path", default = "", help = "Also write the raw words (u32 LE) here" }
# baseline = { type = "str", default = "", help = "Mode to restore afterwards (default: the mode found before the capture)" }
# gaplog = { type = "path", default = "", help = "Write one CSV line per sequence gap: UTC time of the packet after it, last seq, next seq, packets missed" }
# cadence = { type = "str", default = "", help = "Address (hex) whose reads mark a fixed period (e.g. fffe, the IRQ vector): word counts between them, apart for intervals spanning a sequence gap (data lost there)" }
# ///
"""Probe a debug stream mode. Host is BREADBIN_ULTIMATE; the interface is found by routing toward it."""
import argparse, collections, datetime, json, os, socket, struct, subprocess, sys, time, urllib.parse
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import ultimate

def utc(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).isoformat(timespec="milliseconds")


def nic(ip):
    """Name and counters of the interface holding ip."""
    for i in json.loads(subprocess.run(["ip", "-j", "addr"], capture_output=True, text=True).stdout):
        if any(x.get("local") == ip for x in i.get("addr_info", ())):
            d = "/sys/class/net/%s/statistics/" % i["ifname"]
            return i["ifname"], {k: int(open(d + k).read()) for k in sorted(os.listdir(d))}
    return None, {}


def mode_of(resp):
    s = json.dumps(resp)
    for k in ("current", "value"):
        j = s.find('"%s": "' % k)
        if j >= 0:
            return s[j + len(k) + 5:].split('"')[0]
    return None


GROUP, PORT = "239.0.1.66", 11002
CFG = "/v1/configs/" + urllib.parse.quote("Data Streams") + "/" + urllib.parse.quote("Debug Stream Mode")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", required=True)
    ap.add_argument("--seconds", type=float, default=2.0)
    ap.add_argument("--raw", default="")
    ap.add_argument("--baseline", default="")
    ap.add_argument("--gaplog", default="")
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
    started, bad, lens = False, 0, collections.Counter()
    cad = int(a.cadence, 16) if a.cadence else None
    hits, gapat, gsz = [], [], collections.Counter()   # word indices of cadence reads; word index of each gap
    rawf = open(a.raw, "wb") if a.raw else None
    glf = open(a.gaplog, "w") if a.gaplog else None
    if glf:
        glf.write("utc,last_seq,next_seq,missed\n")
    ifn, c0 = nic(me)
    t0 = t1 = None
    try:
        if not a.baseline:
            a.baseline = mode_of(u.call("GET", CFG))
        u.call("PUT", CFG, {"value": a.mode})
        u.stream_start("debug", GROUP)
        started = True
        end = time.time() + a.seconds
        while time.time() < end:
            try:
                d = rx.recv(2048)
            except socket.timeout:
                continue
            k = (len(d) - 4) >> 2
            if k <= 0 or len(d) & 3:
                bad += 1
                continue
            lens[k] += 1
            t1 = time.time()
            t0 = t0 or t1
            seq = struct.unpack_from("<H", d, 0)[0]
            if last is not None and seq != (last + 1) & 0xFFFF:
                if glf:
                    glf.write("%s,%d,%d,%d\n" % (utc(t1), last, seq, (seq - last - 1) & 0xFFFF))
                gaps += 1
                gapat.append(words)
                gsz[(seq - last - 1) & 0xFFFF] += 1
            last = seq
            w = struct.unpack_from("<%dI" % k, d, 4)
            pk += 1
            if rawf:
                rawf.write(d[4:4 + 4 * k])
            words += k
            for i, x in enumerate(w):
                addr[x & 0xFFFF] += 1
                flags[x >> 24] += 1
                if (x & 0xFFFF) == cad and x >> 24 & 1:
                    hits.append(words - k + i)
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
    if glf:
        glf.close()
    _, c1 = nic(me)
    nd = {k: c1[k] - c0[k] for k in c0 if c1.get(k, c0[k]) != c0[k] and k not in ("rx_bytes", "tx_bytes")}
    cadence = None
    if cad is not None:
        import bisect
        span, clean = collections.Counter(), collections.Counter()
        for h1, h2 in zip(hits, hits[1:]):
            k = bisect.bisect_right(gapat, h1)
            (span if k < len(gapat) and gapat[k] <= h2 else clean)[h2 - h1] += 1
        cadence = {"addr": a.cadence, "reads": len(hits), "clean": clean.most_common(5), "spanning_gap": span.most_common(5)}
    sp = collections.Counter(b - c for c, b in zip(gapat, gapat[1:]))
    print(json.dumps({"mode": a.mode, "packets": pk, "gaps": gaps, "words": words,
                      "gap_sizes": sorted(gsz.items()), "words_per_packet": lens.most_common(4), "malformed": bad, "gap_spacing": sp.most_common(4), "cadence": cadence,
                      "window": [utc(t0) if t0 else None, utc(t1) if t1 else None], "nic": {"if": ifn, **nd},
                      "top_addr": [[f"{k:04x}", v] for k, v in addr.most_common(12)],
                      "flags": [[f"{k:02x}", v] for k, v in flags.most_common(12)],
                      "restored": ok, **({"error": err} if err else {})}))
    sys.exit(0 if ok else 1)


main()
