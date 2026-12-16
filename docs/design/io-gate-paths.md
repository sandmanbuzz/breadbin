# The 0.2 IO gate: paths, outcomes, and what each one does (prep, 2026-12-15)

Prep for `transition-0.2.md` section 5, written while the bench is busy. Nothing here is decided; it lays out
what the gate can come back with and the actions each outcome takes, so that the decision is a table lookup
and not a new study. Numbers are LP0's (`io-bench.md`, VICE, net read B/s unless said).

## 1. The rule (owner, 2026-12-13)

`JIFFY=1` is retired unless the new IO fails to beat it. If it fails, 0.2 ships without new IO.
"Existing `fast.km` and `JIFFY=1`" is a valid 0.2 IO, not the first choice. "Beat" is every row of LP0's table at
or above `JIFFY=1` on 1541 and 1581, 0 fallbacks, VICE stock and JiffyDOS ROMs, then the physical 1541 and the FNX.

"New IO" here means the **backport**: the loader's 1541 drive code (`srv5`, its write path, the bus probe and the
silencers) vendored from a loader tag as the OS's `fast` package, plus `fast2.km` renamed `1581.km` (LP4).

## 2. Where each path stands today (before the backport)

| row (LP0) | std | `JIFFY=1` (the bar) | existing module | today against the bar |
|---|---:|---:|---:|---|
| boot 1541, JiffyDOS ROMs | 301 | 603 | `fast.km` 799 | beats |
| boot 1541, stock ROMs | 286 | 299 | `fast.km` 796 | beats (the bar is no gain) |
| drive 9 1541, JiffyDOS | 287 | 577 | `fast.km` declines (582 is `JIFFY=1`'s) | **gap**: without `JIFFY=1` this row drops to 287 |
| drive 9 1541, stock | 275 | 277 | declines (297) | ties |
| 1581, JiffyDOS | 354 | 1,306 | `fast2.km` 4,051 to 4,638 | beats by 3x |
| 1581, stock | 339 | 336 | `fast2.km` 3,227 to 3,441 | beats by 10x |
| write, 1541 JiffyDOS (33 blocks, s, lower is better) | 244 | 114 (62 after LP3) | `fast.km` 131 | **gap**: `JIFFY=1` halves writes; nothing else does |
| 1571 / other JiffyDOS device | 279 | 552 | declines | T3 (owner): retiring `JIFFY=1` halves it |

So the 1581 already passes with code that ships in 0.2 regardless. The gate is about the 1541 **as a second
drive** and **writes**, which is exactly what the backport has to bring: a 1541 path that serves any device
number, writes at or above `JIFFY=1`, and is safe on a shared bus (LP2: silence the others, release before any
IEC to another drive). The boot floor (LP5) is mostly a filesystem cost and ships either way (LP3's cache
classes and the 8.5 s write-back are on main).

## 3. The outcomes and their actions

| # | what the gate sees | verdict | actions |
|---|---|---|---|
| O1 | backport beats every 1541 row, reads and writes, bus-safe, 0 bad | **go: retire `JIFFY=1`** | `JIFFY=0` default; `fast` (backport) and `1581.km` on the default disk; T3 to the owner with the 1571 row (retire anyway, or keep the byte protocol for non-1541/1581 devices only); release notes say what a JiffyDOS 157x/CMD/SD2IEC loses |
| O2 | reads beat, writes do not (or need the silencers that are not proven) | **partial: new IO, `JIFFY=1` kept** | ship the backport for reads and `JIFFY=1` underneath for writes and other devices; this is the owner's "not first choice" variant plus the new reads; `JIFFY=1` retirement moves to 0.3 with the write path as its gate |
| O3 | backport not ready when the release run-up needs the answer | **no-go: existing IO** | 0.2 ships `fast.km` + `fast2.km` (renamed) + `JIFFY=1` as today; the backport becomes 0.3's first item in the replan; the loader ships standalone and the README points at it |
| O4 | backport ready but unsafe anywhere (a bad byte, a hang on a shared bus, a ROM it mis-detects) | **no-go: existing IO** | as O3; the failing case goes to the loader repo's backlog with its evidence; never ship a path that is wrong once (cut criterion 1 applies to the OS as to the hook) |

**Decided (owner, 2026-12-15): O2 is in.** There is no reason left to ship a `JIFFY=0` build, so the floor is
"`JIFFY=1` kept underneath" (O2) whenever any of the new path ships, and `JIFFY=1` is gone only if the new path is
the whole default stack. The ambition stays "new path everywhere, slow path only for the unsupported (CMD, 1571
and the like)"; a coverage path that reaches O2 is taken as soon as it exists. The second drive sits on the
decision-critical path and goes to a worker as soon as it can (section 7).

## 4. What is the same in every outcome

- `fast2.km` becomes `1581.km` (LP4): removes the name collision with the loader. Mechanical, any time before
  the release tree.
- LP3 and LP5 work already on main ships (cache classes, write-back 8.5 s, write order).
- The loader ships on its own track from its repo; 0.2 never waits on the loader's 1581 fault.
- The 1571: only the silencer comes back (owner), and only with the backport (it is loader code, `sil.s`).

## 5. Timebox

Owner (2026-12-13): the first days of the backport decide whether it goes in or moves to 0.3. Proposal: the
sizing read (section 6) plus two working days on the read path; if the drive-9 read row is not at or above 577
B/s in VICE by then, call O3 early rather than late, so the release run-up is never blocked on it.

## 6. Prep that does not need the bench (this thread, now)

1. **Backport sizing read** from the loader repo (no tag needed to read): which loader files become the OS
   module, the host-side bytes in the module pool against `fast.km`'s 3,473, kernel hooks needed (expected: the
   same three call sites in `blk.s` as `fast.km`), and the drive-RAM budget beside the kernel's `#` channel.
2. **The second-device gap**: `fast.km` declines drive 9 because the kernel's `#` channel there gets buffer 3,
   not 2. The backport must not inherit that; find whether it is a buffer-choice fix in the module or a kernel
   change (the latter costs kernel bytes: `make size`).
3. **The gate harness**: LP0 is VICE only. The gate's last leg is the physical 1541 and the FNX, so a hardware
   runner of the same cells (`iobench` against the Ultimate backend) is needed before the gate can be called.
   Build and dry-run it against the fake Ultimate; the real run waits for the bench.
4. **LP2's contract**: what the backport must expect from the kernel when another drive is on the bus; the
   design note is `bus-session.md` (no code until the silencer contract settles).

## 7. Work package: the second 1541 (handed off 2026-12-15)

**Goal.** A 1541 at drive 9 (or 10, 11) reads through the fast path, at or above `JIFFY=1`'s 577 B/s net in
LP0's `1541/jiffy/*` cells, with 0 bad bytes and the drive's DOS state intact afterwards (its other channels
still work). Stock-ROM cells must not regress (275 to 297 today).

**What is known.**
- `fast.km` declines every drive but the boot drive: its probe (`src/mod/fast.s`, `probe`) requires the
  kernel's `#` channel (secondary 2) to hold drive buffer 2 (`$0500`), and on drive 9 it holds buffer 3
  (`$A7` slot = 3; `io-bench.md`, "fast.km never serves a second drive"). Its drive code sits in buffers 0
  and 1 and uses buffer 2 plus the bytes up to `$078A` (`RB2`) for a raw sector, so buffer 3 is not a drop-in.
- `fast2.km` serves a second drive already (the `1581/*/fast2` cells, 270 carried, 0 fallback), so the kernel
  side of "fast path on a non-boot drive" works; the gap is the 1541 module's buffer assumption.
- Why drive 9's `#` gets buffer 3 is not found yet. Find that first: it decides between the two cheap fixes.

**The two cheap fixes to weigh (pick by evidence, not taste).**
1. Make the kernel's `#` land on buffer 2 everywhere (CBM DOS takes `#2` as a request for that buffer;
   `s_hash` in `src/kernel/blk.s`), or open it in the order the boot drive does. Kernel bytes: `make size`.
2. Make the module follow the buffer the probe finds (drive code and raw-sector layout keyed to it). Module
   bytes only, but the layout around `RB2` has to fit.

**Not in scope.** The loader backport (`srv5`, writes, silencers) and the 1571; this package is the read
path only, so O2 has its coverage.

**Gate for the package.** LP0 drive-9 cells in VICE, stock and JiffyDOS ROMs (`docs/design/io-bench.md` for
the runner), `make test-host`, `test-smoke`, and a drive-9 write and readback after a fast read (the DOS
state check). Hardware waits for the bench (triage holds it).

**Result (2026-12-15, tip 70d2fab; VICE only).** Met. Cause: a clean drive's `#` takes buffer 3; the boot
drive's took 2 only because the boot LOAD leaves 3 in use. Fix 2 (module follows the buffer): the probe takes 2
or 3, the module reserves `#2` itself when the kernel holds 3, and any standard-way block drops the drive's
overlay and zeroes its held key (`ft_stale`), so buffer-3 traffic cannot leave stale drive code or data. Kernel
bytes unchanged; `fast` 3,473 to 3,550. LP0 drive-9 net B/s, 0 bad: 1541 JiffyDOS 843 (bar 577), stock 907;
boot drive 828 / 849 (no regression); 1571 at 9 also served (910 / 829). `tests.test_fast.Fast9` (state, forced
write and read fallbacks), `make test-host`, smoke: OK. Two review rounds (blocked, then pass). Accepted
limits: drive 9 has no free DOS buffer while the module is installed; the stride predictor is shared across
drives (speed only). Open: a non-deterministic single fallback on the boot drive (block 319, also in the old
baseline); the full suite, the JiffyDOS-ROM subset and the hardware leg (item 3 of section 6) are not run.

**Correction (2026-12-15, later).** "Met" above was premature: the full suite at 6ec92b7 (184 tests, 1,725 s) was
red in `Fast9`, and two bugs in the drive code showed with a second 1541 on the bus.
1. **Write start taken for a handshake.** `d_go` pulled CLK, then took DATA low as the host's "seen"; a second
   drive still held DATA from acknowledging the command's ATN, so the CLK pulse was too short for the host,
   which marked the drive dead (about half the runs). Fix: `d_free` waits for DATA to be free (ATN leaves).
   Evidence: a breakpoint on the `ft_dead` sites hit in about half of the runs before, 0 of 8 after.
2. **Raw read with the motor off.** A raw-capture read (`d_cap`) waits on byte-ready with no escape; after the DOS
   has spun the motor down, SYNC reads present and no byte ever comes, so the drive hangs and wedges the bus
   (the remount hang, and likely the earlier `test_fallback_then_write` hang on `sync`). Fix: with `$1C00` bit 2
   clear the read takes the DOS job, which spins the motor up. Evidence: a remount probe hung in several of
   about 24 iterations before, 0 of 18 after.
Both in VICE only: `Fast9` x2, `tests.test_fast` (6), `make test-host`, smoke OK; full suite rerun pending;
hardware pending (the bench run stalls on the REST, under investigation).

**Update (2026-12-15, evening).** Full suite at 227afbf (fast.s as at e3e817e): 184 tests, 1,711 s sharded, all
shards green. The remount probe: 0 hangs in 42 iterations after fix 2. An adversarial review passed both fixes, with
one caveat: on real hardware a stopped disk would make `d_cap` time out rather than hang, so fix 2 is not evidence
of a hardware hang. D2 now has no free bytes.

## 8. Hardware leg and the gate call (2026-12-15)

`tests/iobench_hw.py --reps 2` on the Ultimate (fw 1.2.1, JiffyDOS KERNAL, `JIFFY=1` kernel). Cell `a` is drive A
with `JiffyDOS_1541-II.bin` (read off `/v1/drives` afterwards; the bench does not touch drive ROMs). Cell `1541`
is the physical 1541, renumbered to 9 in software. Each cell is timed by the debug stream (true seconds), and the
stream is opened per cell: one stream held across the whole bench wedged the Ultimate's HTTP server about 316 s in.
Runs 2 and 4 died there, while runs 5 (`--no-stream`) and 6 got past it. Run 6 ran dd7d3b8, with the 30 s timeout
and the readmem retry still in. Neither fired, and both were then reverted (ac0b258). Every check held in all
40 cells, fast carried on both drives, there were no stream gaps, and the config was restored.

Run 6, seconds per op (rep 0 / rep 1):

| op       | `a` JiffyDOS  | `a` fast      | 1541 `-`        | 1541 fast     |
|----------|---------------|---------------|-----------------|---------------|
| null     | 7.34 / 7.35   | 5.48 / 5.48   | 9.49 / 8.70     | 6.16 / 6.19   |
| walk     | 34.46 / 34.46 | 28.13 / 28.11 | 64.51 / 64.73   | 43.01 / 43.01 |
| read     | 21.20 / 21.20 | 15.96 / 15.97 | 37.24 / 37.22   | 17.93 / 17.96 |
| write    | 84.48 / 72.44 | 86.21 / 79.45 | 135.79 / 131.60 | 86.48 / 89.06 |
| readback | 22.20 / 22.19 | 17.14 / 17.14 | 40.17 / 40.15   | 20.61 / 20.66 |
| net B/s  | 591 / 592     | 781 / 781     | 295 / 287       | 696 / 696     |

- **Drive A, the deciding cell (fast against JiffyDOS):** fast wins on null, walk, read and readback, by 18 to
  25%. It loses on write by about 5% (82.8 s against 78.5 s, mean of two reps). That is an open item, not a block.
- **Physical 1541:** fast wins on every op, write included, and net throughput is 2.4 times as high. This drive's ROM
  is not established by the run. The `jif` flag on these rows comes from the trailing `zeros`, which loads from
  drive A with the cache off, so it describes drive A's session, not drive 9's. Run 5 (`--no-stream`, jiffy clock
  only) agrees in direction.

**Call: O2, on the existing module.** What ran is `fast.km` with section 7's second-drive fix, not the loader
backport (section 1's "new IO"), which has not been measured. It beats `JIFFY=1` on reads on the JiffyDOS drive.
It trails on writes there by about 5%, and the physical cell does not establish a JiffyDOS ROM. That is section 3's
O2 row: ship `fast.km` for reads and keep `JIFFY=1` underneath for writes and for other devices. Retiring `JIFFY=1`
moves to 0.3, gated on the write path, which is the backport's job (`srv5` writes, silencers). The 1541 chip swap
is not needed for this call. Open: the drive-A write gap, and a physical cell with a known JiffyDOS ROM.
