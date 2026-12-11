# fast2 gap analysis: where our KERNAL loader stands against Krill, and what to build

Status: analysis, 2026-12-08. No code changed by this document. Target: a
guide to tranches of work, not a plan of record.

Evidence lives on branch `loader/int` (not yet on main): `docs/design/fast2.md`
(the lab record, cited below as "fast2.md"), `docs/wip.md` (the state block),
and `experiments/gcr/` (srv5, h4, ld, hook, quit5, fs5). Krill is the v194
source tree, studied and not copied. Krill is BSD-3 (Copyright 2022 Gunnar
Ruthenberg; the shrydar stepping credit goes to Shrydar as Krill credits it).

Labels: **READ** means we checked it in a file or a measured run. **INFERRED**
means arithmetic or reasoning on top of those.

## 1. Bottom line

1. **Per zone, we already match Krill's published native interleave.** Krill's
   README gives 4 revolutions a track on tracks 1 to 17 and 3 on tracks 18 and
   up, for uncompressed loads. We measure the same: 4 revolutions in zone 3
   (tracks 1 to 17), 3 in zones 2 to 0 (READ, fast2.md lane C, E, F; hardware
   tracks 19, 25 and 31 at 3.0 to 3.1 revolutions with the screen on, wip.md).
   Per byte we are level too: our blanked two-byte window costs about 73 cycles
   against Krill's 72 to 75 (READ). Drive-side GCR decode is also on the drive
   in both designs (READ, `experiments/gcr/srv5.s`, fast2.md "Step 1").
2. **Our gap is one zone and a fixed cost.** The 177-block DTB file lies on
   tracks 17 to 9, all zone 3, so it pays 4 revolutions for every block. Every
   LOAD also pays about 1.6 s of work outside the file (READ, lane G).
3. **7k B/s is reachable; 23x is not, in the standard format.** The steady
   ceiling in zone 3 with 3 revolutions is 254 / 28.6 ms = about 8.9 kB/s, and
   3 revolutions is the floor for a 1541 send at our per-byte cost. Reaching
   9.3 kB/s (23x of 403 B/s) needs a faster link or two revolutions a track,
   which the send time rules out (INFERRED, section 3).
4. **Two tranches reach the owner's target.** Zone 3 at 3 revolutions, then
   less fixed cost (section 5). On the headline DTB 1.1 clock, that is about
   7.5 to 8.9 kB/s; T1 alone is about 7.5 kB/s (section 4). T1 is the one that
   matters most for the target.

## 2. Where we stand

| measure | figure | conditions | source |
|---|---|---|---|
| LOAD, 44,958-byte DTB file | 5,838 B/s, 14.6x | VICE PAL, hook, screen blanked, commit 4102dc2 | READ, fast2.md "DTB 1.1" |
| same file, `Hook.test_dtb` | 9.12 s total (about 4,930 B/s) | VICE, two LOADs, the second after QUIT | READ, lane G |
| file phase alone | 7.55 s (5,953 B/s) | same as above | READ, lane G |
| fixed cost per LOAD | about 1.57 s | QUIT 0.26, stream and session 0.63, `M-R`/`M-W`/`M-E` 0.27, directory 0.47 to 0.67 | READ, lane G |
| physical 1541, track 19 | 31.2 to 31.7 ms a block, 3 revolutions | screen on, R rescue, JiffyDOS drive | READ, wip.md (fast2 line) |
| physical 1541, tracks 1 to 17 | about 4.2 revolutions | rescue not run there | READ, wip.md |
| Krill, published | 7.7 kB/s max, about 7 typical (19x and 17x of 403 B/s) | 1541, README claim | READ, Krill README |

**The clock.** The headline is the DTB 1.1 number: LOAD takes 7.7 s for 44,958
bytes (owner, 2026-12-08). The `Hook.test_dtb` run on the same file takes 9.12 s,
and lane G counts 7.55 s for the file phase alone. That run is a different
clock, and its fixed-cost figures are kept below for reference only.

## 3. Ceilings in zone geometry

Per block: 1541 zones by sectors per track, and ms a block at N revolutions
(one revolution = 200 ms at 300 rpm): block time = N × 200 / sectors (INFERRED,
checked against measured cells in fast2.md).

| zone | tracks | sectors | 3 revs, ms a block | 4 revs, ms a block | ceiling at 3 revs (254 B) |
|---|---|---|---|---|---|
| 3 | 1 to 17 | 21 | 28.6 | 38.1 (measured 38.6, lane C) | 8.9 kB/s |
| 2 | 18 to 24 | 19 | 31.6 (measured 31.2 to 31.8) | 42.1 | 8.0 kB/s |
| 1 | 25 to 30 | 18 | 33.3 (measured about 34.6) | 44.4 | 7.6 kB/s |
| 0 | 31 to 35 | 17 | 35.3 (measured 35.2) | 47.1 | 7.2 kB/s |

Two consequences:

- Krill's "7 kB/s typical" is roughly our zone 0 to 2 steady state at 3
  revolutions. The owner's "7k-ish" target is therefore the zone 3 problem,
  not a new protocol.
- 23x (9.3 kB/s) is above the zone 3 ceiling at 3 revolutions (8.9 kB/s), with
  zero overhead. The only way up is two revolutions a track, which needs a
  block sent in one sector time (9.5 ms). At 72 to 75 cycles a byte a 258-byte
  send takes about 19.6 ms (fast2.md, Krill's shape), so two revolutions is out
  of reach at this link speed. A 23x result therefore needs a faster link or a
  denser format, which is the non-DOS route we are not taking.

## 4. Gap decomposition for the DTB file

The DTB file is 177 blocks on tracks 17 to 9 (zone 3, READ fast2.md lane F).
Two steady-state projections:

- Zone 3 at 4 revolutions: 177 × 38.1 ms = 6.74 s. The measured file phase is
  7.55 s, so about 0.8 s is per-track cost (nine tracks, about 90 ms each: the
  seek between tracks, the first wanted header, the session start). INFERRED.
- Zone 3 at 3 revolutions: 177 × 28.6 ms = 5.06 s, saving 1.68 s on the file.
  The per-track cost stays. INFERRED.

Fixed cost, from lane G (READ): QUIT 0.26, stream and session 0.63, `M-*`
0.27, directory 0.47 to 0.67.

Projections on the headline clock, DTB 1.1 (owner, 2026-12-08: this is the
number we quote; stock DTB 1.1, out of the box):

| scenario | LOAD total | B/s (14.6x now) | basis |
|---|---|---|---|
| now | 7.7 s | 5,838 | READ, fast2.md "DTB 1.1" |
| T1: zone 3 at 3 revs | 6.0 s | about 7,470 (18.5x) | INFERRED: the 1.68 s file saving carries over |
| T2 alone: keep the drive | 6.74 s at most | 6,670 at most (16.5x) | INFERRED: floor is the zone 3 file at 4 revs, 6.74 s |
| T1 + T2 | 5.06 to 6.0 s | 7,470 to 8,880 | INFERRED: T2's saving is bounded by the zone 3 ceiling |

The T2 bound comes from section 3: with T1 in place the file cannot finish
under 5.06 s, so T2 can save at most about 0.96 s on this clock. Lane G's fixed
costs (1.57 s, section 4 above) were measured on `Hook.test_dtb`, a different
clock, so T2's real saving on DTB 1.1 is not known until we measure it there.

The 16x band (6,450 B/s) needs a LOAD of 6.97 s or less: T1 alone clears it,
and T2 alone clears it only if it saves at least 0.73 s on this clock. The 7k
target needs T1 with at least part of T2.

## 5. Levers, ranked

Each lever: what it is, gain, cost, gate, where in code, state.

### T1. Zone 3 at 3 revolutions (the send must fit about 19.4 ms)

- **What.** The send of a block (258 bytes at 75 cycles) must finish within the
  gap to the header that comes three sectors on. At 72 cycles a byte PAL the
  send is about 19.6 ms, just over the window. At 70 or under it fits (READ,
  fast2.md "Why not 3 revolutions everywhere": 19.4 ms budget, 20.3 ms send at
  77 cycles). The host's receive loop sets the cycle count (`h4`), not the
  drive, so this is host work.
- **Gain.** About 1.7 s on the DTB file (22% on zone 3). Largest single lever.
- **Cost.** Host receive loop at 70 cycles or less (wire-order bytes, fixed
  flip registers; fast2.md lane E gives the same ask). The late-data rescue in
  `srv5` already holds track 19 at 3 revolutions on hardware (READ, wip.md), so
  the remaining work is the host loop and the zone 3 window.
- **Gate.** Physical 1541, drive A and drive 8 with the JiffyDOS ROMs, tracks 1
  to 17 at 3.0 to 3.2 revolutions, screen off and screen on, byte-exact.
- **Risk.** NTSC costs 76 cycles a byte as its floor (fast2.md, the NTSC
  section), so zone 3 on NTSC stays at 4 revolutions unless the send shrinks by
  another route. That is 2.5% a byte more and a known limit. Track 25 already
  loses a revolution when the receive loop is 84 cycles (READ, fast2.md
  "Path step 4"); the same loop governs T1.
- **Where.** `experiments/gcr/h4.s` (receive loop), `srv5.s` (window and
  rescue, zone 3 constants), `hook`/`ld.s` (the block plan).
- **State.** Not built for zone 3. Zones 2 to 0 are at 3 revolutions in the
  lab (READ).

### T2. Keep the drive between LOADs (contract change, owner decision)

- **What.** Leave srv5 resident after a LOAD instead of QUIT. That drops the
  QUIT (0.26 s), the stream and session (0.63 s) and the `M-R`/`M-W`/`M-E`
  setup (0.27 s): about 1.2 s (READ, lane G figures; INFERRED for the saving).
  Caching the directory T/S by disk ID saves a further 0.2 to 0.4 s
  (INFERRED; the ID check still reads 18/0).
- **Cost and risk.** The bus belongs to srv5 between LOADs. Every other KERNAL
  access to drive 8 (`OPEN`, `SAVE`, the DOS's own `$` and error channel) would
  have to QUIT first, and the state the DOS keeps (`$22`, the BAM, channels)
  must survive a session the user did not expect. Drive 8 must be alone on the
  bus for the whole time, as the ATN link already requires (READ, lane F
  notes). This changes what a user's program sees between LOADs, so it is a
  decision for the owner, not a tuning step.
- **Gate.** The DOS-compatibility rules in `docs/design/fast-io.md`; stock
  `SAVE` and `$` after a hook LOAD, byte-exact; hardware with JiffyDOS.
- **Where.** `quit5.s`, `fs5.s`, `ld.s` (session start), the hook's stub.
- **State.** Not built. Lane F lists it as the largest lever; lane G did the
  cheaper parts first.

### T3. Smaller fixed-cost items

- **Stream and session (0.63 s).** The fast stage carries srv5's page 5 and
  kr's tables. A smaller set would shave some of this. INFERRED: under 0.1 s.
- **QUIT (0.26 s).** The stub's own work. The motor and the head park are the
  rest. INFERRED: little left once T2 is decided.
- **Directory (0.47 to 0.67 s).** The seek to 18 and back plus the read. Partly
  covered by T2's cache. A faster in-command seek (Krill's 6 to 4 ms half-steps,
  fast2.md "Not built, by the numbers") saves 30 to 50 ms a LOAD, which is not
  worth the settle risk until hardware shows the head's settle time (READ).

### T4. Krill's ATN shape on the read send

- **What.** Krill clocks every bit pair on ATN (no raster guard). Our lab
  measured an ATN-clocked send against the CLK/DATA two-byte window, and it
  saves one revolution a track screen on and nothing screen off (READ,
  fast2.md "Path step 1").
- **Why it is low for us.** The owner accepts blanking in the KERNAL loader
  (coordinator note, 2026-12-08). Blanked, the CLK/DATA window already matches
  Krill's per-byte rate. The ATN link also needs every other device silenced, which
  breaks stock multi-drive buses. Note the product hook already uses the ATN
  up-link for commands and LOAD (wip.md, fast2 line), so the silencing contract
  is already paid for; confirm in `ld.s` whether the read send uses it.
- **Gate.** None needed for blanked loading. Revisit only if the owner
  reverses the blanking decision.

### T5. Interleave in the written disk (corrected; was over-ranked)

- **Earlier claim, withdrawn.** My first report ranked a lower interleave on
  the writer as item 2 with a large gain.
- **What the lab shows.** The loader reads a track's wanted sectors in drive
  order, in one command, so the chain's interleave hardly matters to the set
  read. A chain walk at stock interleave 10 is 2.5 times slower than the set
  read (READ, fast2.md lane A), but the product path reads sets. Stock
  interleave 10 costs 1 to 2% on a 177-block file (READ, lane A, "Best
  interleave"). Interleave 4 or 5 in zone 3 is the best value (3 would
  miss headers, READ lane A).
- **Verdict.** Low. Not a tranche. Keep the stock writer and the set read.

### T6. Drive send-loop cycles

- Under 2% (fast2.md, my earlier estimate). Not worth a tranche.

## 6. Tranches

**Tranche A: zone 3 at 3 revolutions (T1).** Work: the host receive loop to 70
cycles or less at PAL, then the zone 3 window and the rescue checked on tracks 1
to 17. Gate: hardware, drive A and drive 8 (JiffyDOS ROMs), 3.0 to 3.2
revolutions on tracks 1 to 17 with the screen off, plus the DTB file end to end.
Projected: about 7,470 B/s on the DTB 1.1 headline (6.0 s), 18.5x. Owner
checkpoint: the NTSC answer (76 cycles is its floor).

**Tranche B: fixed cost (T2 and T3).** Approved by the owner (2026-12-08):
keep the drive resident between LOADs, and plan for the next command after a
LOAD being another LOAD. Work: the resident session with QUIT and the stream
removed for a repeat LOAD, and a directory cache keyed by disk ID. Gate: stock
`SAVE`, `$`, `OPEN` after a hook LOAD, byte-exact; VICE, then hardware. The saving
is measured on DTB 1.1, not inferred from lane G (section 4 bounds it at about
0.96 s when T1 has landed).

**Tranche C: measurement.** Run stock DTB 1.1, out of the box, on the headline
clock, for the file in section 2. Owner (2026-12-08): this is equivalent to the
leaderboard runs, which we believe use DTB defaults. Measure the fixed cost on
that same clock first, since T2's saving depends on it. Gate: the numbers quoted
in one place, with the file, the revolution count and the conditions named.

**Not a tranche: 23x in the standard format.** Section 3 puts it out of reach at
this link speed. If the owner wants it, the route is a faster link, which is a
different product.

## 7. Decisions for the owner

1. **Keep-drive contract (T2).** Leave srv5 resident between LOADs, with
   QUIT-first for every other drive 8 access? Recommendation: yes, but only
   with the DOS-compatibility gate in Tranche B.
   **Owner call:** Approved. Optimistically assume that the work following a LOAD is another LOAD.
2. **The clock (section 2).** Which number is the headline: the DTB 1.1 total
   or the `Hook.test_dtb` total?
   **Owner call:** Our DTB number is the headline. It's independently verifiable and represents the user expected performance.
3. **The benchmark file (Tranche C).** The leaderboard does not name a file.
   Use the DTB file (all zone 3, the worst case) or a file spread over zones?
   **Owner call:** Stock DTB 1.1, out of the box, equivalent to the leaderboard runs; I believe those are predicated on test practice being DTB defaults.

## 8. Corrections to the earlier report

- Item 2 (interleave writer) was over-ranked, as section 5 T5 explains.
- Items 1, 3 and 4 stand, with the ceilings in section 3 replacing the
  "about 13.7 kB/s" figure, which assumed one revolution a track.
- "Krill is not reachable at 23x" was framed as a loader gap. It is a ceiling of
  the standard format at this link speed (section 3).

## 9. Evidence index

- fast2.md (branch `loader/int`): lane A (chain and interleave), lane C (chain
  loader; zone 3 38.6 ms at 4 revolutions), lane D (first stage), lane E (read
  levers, Shrydar pre-step), lane F (resident LOAD and the fixed-cost table), lane
  G (fixed cost; the 9.12 s measurement), "Krill's shape" (v194 read),
  "Path step 1" (ATN link), "Why not 3 revolutions everywhere", "W2 measured".
- wip.md (branch `loader/int`): the fast2 status line (hardware tracks 19, 25,
  31 at 3 to 3.1 revolutions; tracks 1 to 17 at about 4.2).
- Krill README and `src/drives/drivecode1541.s` (local copy, not in the repo):
  the 4/3 revolution figures, 7.7 kB/s claim, and the drive-side decode.
