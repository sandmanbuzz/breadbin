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

O2 is the one the owner's rule does not cover by its words. My recommendation, if it happens: take it. It is
strictly better than O3 for the user (faster reads, nothing slower), keeps least surprise (no regression on any
device), and leaves the retirement decision to the evidence that is missing (writes). It is the owner's call.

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
