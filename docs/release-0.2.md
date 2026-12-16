# Breadbox 0.2 release notes (draft)

Status: skeleton, started 2026-12-15 by the 0.2 release owner. Not final; nothing here is tagged or pushed. Source of every item is the first-parent merge history since `v0.1` (`git log --merges --first-parent v0.1..main`). Each item needs a figure or a test name before it ships; items marked TODO have none yet. Say plainly which numbers are VICE and which are hardware.

Scope (plan-0.2 5.4, D12): everything on main since `v0.1`, plus the 0.2 IO decision. Not in 0.2: the Ultimate-forward work, the research-first space pass (M0-7), the rename.

## Highlights

- **A compiled BASIC and a p-code VM.** The VM is a shared library (`/lib/pvm`, CX formats 2 and 3); `bas` compiles the MS-congruent dialect with strings, `INPUT`, arrays, `SAVE`/`LOAD`, and `BUILD` writes a `.bx` file that `brun` runs. Mini C (`cc.py --pcode`) targets the same VM. TODO: acceptance listings and manual status (`docs/manual/`).
- **Write-back buffer cache** with `SYS_SYNC` and `/bin/sync`, and the **power-off-after-write fix** (data before metadata, frees before reuse; also on the standard path, so a pre-existing data-loss bug). Landed (e1c97b1; full sharded suite 181 of 181 on 8425513). A power-off right after a write no longer leaves a file claiming data it never got: writes go out data before metadata, a freed block is written before it is reused, the cache evicts file data before metadata, and the write-back delay went from 2 s to about 8.5 s. `cp` of 33 blocks plus `sync` went from 119 s to 62 s on a 1541 with JiffyDOS. VICE only; the JiffyDOS-ROM subset and hardware were not run for it.
- **80-column console** (`con80`, opt-in module, soft 80x25 on the hires bitmap) with `{ | } ~ @` glyphs. Open: the backtick glyph and keyboard chords.
- **1571:** a 1571 on the bus is held at 1 MHz and silenced while the fast path runs, and its clock is restored afterwards; `fast.km` refuses a 1571 running at 2 MHz. VICE only.
- **New commands:** `calc`, `du`, `cut`, `uniq`, `chess`, `tetris`, `eject`/reattach (single-drive swap), `lseek`.
- **`date` fix:** setting the hour to 12 (`date 12:30`) no longer reads back as 00:30; the 6526's AM/PM flip is detected and corrected. VICE only; hardware not run.
- **Kernel and filesystem:** c64fs format 2 (v1 dropped), 1581 volumes (`d81.km`), `/dev` inodes in one block, `exec`, a 155-page user pool, boot-only code released to the pool, `fast.km` write path.
- **Smaller binaries:** library split into per-routine objects (library 29,503 to 26,296 B), pvm 1,992 to 1,789 B, `src/lib` sacred-byte pass.
- **Test and tooling:** sharded container suite, `with-lock` pool of 12.

## IO

0.2 ships `fast.km` (module, reads and the second-drive fix) with `JIFFY=1` kept underneath for writes and for other devices, and `fast2.km` renamed `1581.km` (still a `LAB=1` module, not on the default disk). The KERNAL loader (`fast2`) ships on its own track; the new block-IO backport moves to 0.3 and gates retiring `JIFFY=1`. Owner call O2, 2026-12-16; evidence `docs/design/io-gate-paths.md` section 8.

Measured on the Ultimate (hardware, fw 1.2.1, JiffyDOS KERNAL, `tests/iobench_hw.py --reps 2`, true seconds from the debug stream), drive A with a JiffyDOS 1541-II ROM, fast against JiffyDOS: null 5.48 s against 7.34 s, walk 28.1 against 34.5, read 16.0 against 21.2, readback 17.1 against 22.2 (18 to 25% quicker); **write is about 5% slower** (82.8 s against 78.5 s, mean of two reps). Physical 1541 as device 9: fast beat the plain bus on every op, writes included, net throughput 696 against 291 B/s. That drive's ROM was not established by the run, so quote the physical cell as "a physical 1541", not as a JiffyDOS result.

Known: the drive-A write gap, and a physical cell with a known JiffyDOS ROM, are open for 0.3.

## Platform notes

- Classic (stock C64, 1541, no REU) boots; Expanded adds the REU block cache; Recommended is an Ultimate with UCI (UCI v1 as a module).
- Which figures are VICE and which are hardware: TODO, from `docs/hardware-notes.md` at the final tip.

## Known issues and caveats

- **Deliberate break from 0.1: c64fs v1 is dropped.** Disks formatted by 0.1 are not readable by 0.2 (format 2 only, upstream's). Owner (2026-12-15): the drop stands; no practical dependency, the only v1 images are historical root volumes, and upstream gave up on it too. One plain line in the final notes; no read-only v1 path. Regression sweep 2026-12-15 (v0.1 to main): no command, `rootfs/bin` program or retired-stock behavior was removed; every stock-behavior retirement predates 0.1.

- TODO from `docs/wip.md` at the final tip (keyboard test watch item, `brk` not built, the `$CF00` page full, tiny high-region room).
- A physical-1541 IO failure is new evidence against a passed gate; see `docs/design/io-attack-log.md`.

## Gate before a tag

`make test-host`; smoke; the full sharded suite with stock ROMs and the JiffyDOS-ROM subset; the hardware list in `docs/hardware-notes.md`; an owner go for the tag and any push.

## Triage of `docs/wip.md` open items (2026-12-15)

Ship as is (no 0.2 work): `test_tab_no_match` (green in the 175-of-175 run; watch only, list under known issues), con80 backtick and chords (listed under known issues), exclusivity measurement, `claude-quota` trim, `sharded.sh` cleanup race, physical-disk compare, UCI disk-full and Q9, held `feat/cp2-sh-bss`, wart list (list under known issues), the block-I/O profiler's open split, the 25-minute 1541 image write.
Done: `tools/land.sh` independence from the clone's location and branch was already built and tested (1fddfdf, `tools.test_land` 2 OK); the stale wip.md backlog line is removed. Do before the tag: a wip.md refresh at the final tip so the notes' known-issues list matches it.
Decide with the owner at the IO gate: banner bump to `breadbox 0.2`, the breadbin/breadbox doc sweep, and `fast.km`/`JIFFY=1` retire-or-keep.

## Next actions (release owner)

1. (done, see triage) `land.sh` independence.
2. Run smoke (started 2026-12-15, result in the thread) (`tools/ci/run.sh test-smoke`) on main as the pre-tag baseline.
3. Draft the `docs/hardware-notes.md` list to run at the final tip; the JiffyDOS-ROM subset and the hardware run are the open milestone gates.
4. Fill the TODO figures in the notes once the tip is fixed. Hold banner, sweep and IO section for the gate.

## Hardware run sheet for the final tip (draft)

The standing list is `docs/hardware-notes.md`, "Hardware list" (boot, the five `Boot`/console tests, physical 1541 as device 8, `format` on expendable media). Add the 0.2 items, each under `tools/with-lock -r ultimate`, config restored by trap, a label echoed per step:

1. Power-off right after a write (the write-order fix): `cp` a file, kill power before `sync`, remount; the file is absent or complete, never claiming data it lacks. Drive 9 emulated, then the physical 1541.
2. BASIC: `BUILD` a `.bx`, `brun` it (`Basic.test_hello`, `CompiledC`, `SharedVM`; passed on hardware 2026-11-24).
3. `con80` (`mod load`/`/etc/con80`) eyes-on, including `{ | } ~ @` glyphs (owner's eyes; hand-drawn).
4. The write-back cache: `sync`, `cache stat`, and a copy to the 1581 (FNX) with the JiffyDOS drive ROM.
5. `date 12:30:10`, `date 00:30:10`, `date 13:30:10` read back as set (the 6526 AM/PM flip; the 6526A on some machines does not flip, so run it on the real chip). Quick, no drive needed.
6. The IO section's rows, only after the gate.

Not hardware-testable by us: a 1571 (VICE only so far).

## Final-tip gates, status

| gate | state |
|---|---|
| `make test-host` | 1049 OK (4 skipped) on the tip a7abc92 (2026-12-16; the loader tests left with the split, 1090 before) |
| smoke | 4 of 4 OK on the tip (2026-12-16, transition thread, before the history rewrite; same tree as a7abc92) |
| full sharded suite, stock ROMs | 184 of 184 PASS, wall 1,657 s, run on 9ac4a77 (2026-12-16); a7abc92 is the same tree after the trailer strip, so it covers it exactly. A rerun is needed after any later code change |
| JiffyDOS-ROM full sharded run | 184 of 184 PASS, wall 1,246 s, run on 9ac4a77 (2026-12-16; same tree as a7abc92); drive ROMs JiffyDOS 1541-II, KERNAL JiffyDOS C64 |
| hardware run sheet | partial. 2026-12-16 on the Ultimate (fw 1.2.1, drive A emulated 1541 on bus 9 with the JiffyDOS 1541-II ROM, JiffyDOS KERNAL), tree of a7abc92: `Boot.test_22_easy_commands` (includes `date 12:30:10` and `00:30:10` read back as set on the real 6526, and the `breadbox 0.2` banner), `test_02`, `test_13`, `test_07`, `test_10` and `tests.test_console`: 12 of 12 OK, 409 s. Not run: power-off after write, BASIC BUILD/brun, con80 eyes-on, write-back with the FNX, IO rows, physical 1541 as device 8 |
