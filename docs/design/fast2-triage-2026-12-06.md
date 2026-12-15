# fast2 triage and plan to a KERNAL-environment demo (2026-12-06)

Status: a recommendation for the owner, from reading the `fix/fast-held-swap` tree (fast2 lane), `docs/design/fast2.md`, and the swarm bus. Nothing was built or run for this note.

## Where fast2 is

Two different things share the name.

1. **The lab** (`experiments/gcr/`, on the fast2 branch): drive servers and a C64 host with cycle-exact wire code, measured on hardware. It is good.
   - 1541, `srv5` + `h4`: 31 to 35 ms a block on a physical PAL 1541, screen on, about 3 revolutions a track (track 19/25/31, 10 passes, 0 failures); NTSC 36 to 45 ms; zone 3 (tracks 1 to 17) about 4 revolutions, 40 ms; v1 was 113.
   - 1581, `srv81`: 20.4 ms a block on drive B, stock ROM and the FNX-1591, 12.5 KB/s; about twice JiffyDOS `LOAD` on the same drive (39 to 43 ms a block).
   - It already runs on a stock KERNAL: `h4.s -D HW` is a PRG with a BASIC stub and a KERNAL script for the DOS side, `h9.s` "on the stock KERNAL".
2. **The module** (`src/mod/fast2.s`, 1581 only): it hangs the lab's wire under the kernel's one-block-at-a-time `bread_io`. Result: 57 ms a block, 2.8 times the lab's 20.4. It has no 1541 path.

## Why it flailed (causes, with evidence)

1. **Wrong layer for the speed.** The servers earn their speed from whole-track passes in arrival order. The kernel asks for one block, so the module reconstructs read-ahead behind a block API. The lab's headline number is not reachable there. Since 2026-11-26 most effort has gone into that integration (K1, K2, K3a, the 1,343-commit branch), not into a loader.
2. **Breadbin-only work was folded into the goal.** c64fs write amplification (3.5 s a block), the write-back cache port and its 4 s per-command regression, `tee` ignoring close errors, test-disk ENOSPC: none of that is a loader, and all of it is on the fast2 branch's critical path.
3. **Bad instruments, repeatedly.** The jiffy clock stops with interrupts off, so hf38 to hf40 and the commit messages quoting them were wrong (fast2.md, 2026-12-05). The REST harness DMA halts the CPU mid-window (hf29 to hf31 looked like wire errors). The checks are weak (an `adc` sum, a rotate-xor), so a wire error cost days.
4. **The platform matrix.** 1541 on three rigs, 1581 on three, PAL and NTSC, JiffyDOS and stock, one hardware lock. Each hardware-only failure restarted a class of investigation.
5. **No deliverable of the target shape.** There is no artifact that does `LOAD"X",8,1:RUN`. `docs/design/fast2.md` puts "the standalone loader question" after the head-to-head, which is after the module.
6. **Format.** Transwarp's 16 KB/s reads a denser format of its own (`cc1541 -W`). The lab reads the standard format. On the 1541 the standard-format ceiling is the wire: 72 cycles a byte is about 13.7 KB/s PAL, and the lab is at about 8. "Fastest ever" against Transwarp needs a custom disk layout and a tool to write it. That is a decision to make, not a bug.

## Recommendation: KERNAL-first deliverable, on the lab core; the breadbin module waits

Evidence for: the lab core is KERNAL-independent already and hardware-proven; the module's 57 ms against the lab's 20.4 is the integration penalty; the owner's goal is a PRG on a stock machine. Evidence against halting breadbin outright: the module is built, merged, passing 178/178; leave it as is, do not extend it (1541 path, K3b) until the loader exists. Breadbin then consumes the loader's drive-side as a second wrapper.

Not "port someone else's loader": the target-speed sources are Krill's (BSD-3, already the base of `srv5`'s read loop) and Transwarp/Zipcode (check licence before reading deeper). The lab already is that.

## Plan

Gate each day by a number, in VICE first; hardware once per gate, under the `ultimate` lock.

- **Day 1: M1, a KERNAL-environment loader that loads and runs a PRG (1541, VICE).** A PRG with a BASIC stub: uploads `srv5` by `M-W`/`M-E` (the boot path `hw4` already has), asks the drive to walk a file's T/S chain itself (the drive decodes each block in the pass and knows the next link, so the host needs no per-block command), streams blocks to a destination, then jumps. Test: a stock-ROM D64 with a 177-block PRG, timed by CIA cycle counter (not the jiffy clock), emulated seconds, PAL, screen on, byte-compare after. Gate: bytes a second against the stock `LOAD` in the same run. Expected 5 to 8 KB/s from the lab numbers; Krill's own loader is the yardstick to run (`experiments/loader-poc` had the VICE harness; removed in the 0.2 tidy, see git history at 24ae624).
- **Day 2: `LOAD"X",8,1` shape.** Make it start from the KERNAL's own `LOAD`: a tiny bootstrap file, `:` or `*` loads at `$0801`, patches the KERNAL load vector, then installs. Error fallback to the ROM path on any bad block. Gate: byte-exact on 5 files including a sector chain that wraps zones; `RUN` works.
- **Day 3: hardware gate** (physical 1541 and FNX-1591) with the lock; the 1581 variant (`srv81`, already 12.5 KB/s) under the same bootstrap. Gate: faster than JiffyDOS `LOAD` on the same drive.
- **Day 4: speed to the ceiling.** Zone 3 (4 to 3 revolutions), NTSC. Then the format decision: a `cc1541`-style disk writer for a dense layout. Needs the owner's yes, since it is a new on-disk format that stock `LOAD` cannot read.
- **Day 5: write path as a save utility (WarpSpeed-adjacent)**, from the lab's W1/W2 (host sends GCR, raw verify), as a separate PRG. Not through c64fs.
- **Then:** breadbin takes the drive side as a module wrapper; the 4 s per-command read regression and `tee` close-error go back to the breadbin lane, where they belong.

## Parallel lanes

- **claude-fast2** (bus participant, on `fix/fast-held-swap`, uncommitted edits to `src/kernel/fs.s` and `tests/fast2_vice.py`): owns the 4 s regression request. Leave it there. This note asks it for the host receive code's known constraints (sprites, bad lines, NTSC pick) and to stay off the loader's files.

## Upstream tracking

Upstream `kpatr1981/breadbin` main last moved 2026-11-22 (0.9.1); nothing since. This repo last compared at `0b3f621` (2026-11-17). Missed since: 19 commits, 30 files, about 1,170 lines added: Elena's `tty`/`talk`/`mail`/`who`/`htop`/`fastfetch`/`chess`/`tetris`, non-blocking serial reads and `echo` bell, small `exec.s`/`con.s`/`tty.s` edits, `docs/reu-georam.md`. The write-back cache (upstream `6d45c40`) is already ported. Histories are unrelated (no merge base), so this is a hand port: about one day, low risk, no core-path conflict except `exec.s`. Tracking cost two weeks of drift on paper, but upstream was quiet, so the catch-up is small.
