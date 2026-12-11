#!/usr/bin/env python3
# /// block
# name = "wr-margin"
# summary = "Where srv5's writes land: per written sector, probe5's map against its unwritten neighbours."
# effects = "read"
# example = ["--path", "hw4.log", "--dos-tracks", "1,19,25,31"]
#
# [returns]
# keys = ["writes", "worst"]
# doc = "writes: per 'map T/S after' step (in log order; the neighbours leave out sectors written by an earlier step), the sector's (header stretch, data sync polls, data stretch, next sync polls) before and after; ref dos when the track is in --dos-tracks (the DOS rewrote it just before); start: our data sync's detection against the same sector's before, bytes (negative earlier), start_nb against the other sectors' median; sync, sync_before, sync_nb: the data sync's length in 9-cycle polls (detection to its end); left: old tail gap after our block (data stretch less 326: the 325 bytes and our $55), left_before and left_nb behind the old block and the others (less 325), left_nb_range the others' least and most (the DOS's spread on a --dos-tracks track); none for a track's last sector (its tail follows); worst: errors (writes not mapped, left out of the rest), the least left, and the least left less left_before"
#
# [params]
# path = { type = "path", required = true, help = "hw4.py's stderr log with --probe (JSON lines with a step)" }
# dos-tracks = { type = "str", default = "", help = "tracks whose every sector the DOS wrote before the run's writes (hw4's TRACKS)" }
#
# [provenance]
# created = "2026-11-30"
# ///
"""Summarise hw4 --probe's maps: where each written sector's sync and end land against the sectors the
write did not touch (DOS-written, or older writes of ours), and how much of the old tail gap is left."""
import argparse
import json
import statistics
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", required=True)
    ap.add_argument("--dos-tracks", default="")
    a = ap.parse_args()
    maps = {}
    try:
        with open(a.path, encoding="utf-8") as f:
            for ln in f:
                if not ln.startswith("{"):
                    continue
                try:
                    d = json.loads(ln)
                except ValueError:
                    continue
                st = d.get("step", "")
                if st.startswith("map "):
                    _, ts, when = st.split()
                    maps[(ts, when)] = {int(k): v for k, v in d.get("sec", [])}
    except OSError as e:
        print(json.dumps({"error": str(e)}))
        return 1
    dos = {int(x) for x in a.dos_tracks.split(",") if x}
    out = []
    done = set()    # sectors written earlier in the log: not the DOS's any more
    for (ts, when), aft in maps.items():
        if when != "after":
            continue
        t, s = (int(x) for x in ts.split("/"))
        ours = {k for (tt, k) in done if tt == t}
        done.add((t, s))
        bef = maps.get((ts, "before"), {})
        b = bef.get(s)
        # the neighbours: every other sector mapped before the write, the last (the track's tail) and
        # the ones an earlier step wrote aside
        last = (21 if t <= 17 else 19 if t <= 24 else 18 if t <= 30 else 17) - 1
        nb = [bef[k] for k in bef if k != s and k != last and k not in ours]
        if s not in aft or not nb:
            out.append({"ts": ts, "error": "not mapped" if s not in aft else "no neighbours"})
            continue
        med = [statistics.median(v[i] for v in nb) for i in range(4)]
        h, sy, dd, nx = aft[s]
        w = {"ts": ts, "ref": "dos" if t in dos else "unknown", "before": b, "after": aft[s], "nb": med,
             "n": len(nb), "start_nb": h - med[0], "sync": sy, "sync_nb": med[1], "next_sync": nx,
             "next_sync_nb": med[3]}
        if b:   # against this sector's own block before the write: the DOS's where ref is dos
            w.update(start=h - b[0], sync_before=b[1], next_sync_before=b[3])
        if s == last:   # the track's tail gap follows: no next sync to measure against
            w.update(tail=True, left=None)
        else:
            nl = [v[2] - 325 for v in nb]
            w.update(left=dd - 326, left_before=(b[2] - 325) if b else None, left_nb=med[2] - 325,
                     left_nb_range=[min(nl), max(nl)])
        out.append(w)
    ok = [w for w in out if "error" not in w]
    worst = {"errors": len(out) - len(ok), "left": min(((w["left"], w["ts"]) for w in ok if w["left"] is not None), default=None),
             "left_less_before": min(((w["left"] - w["left_before"], w["ts"]) for w in ok
                                      if w.get("left_before") is not None), default=None)}
    print(json.dumps({"writes": out, "worst": worst}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
