# Breadbox 0.2: release record (internal)

The tracking record for 0.2 and the source of [the release notes](../release-0.2.md). The notes are derived from it: change a fact here first, then carry what a user needs into the notes. Evidence, gates, owner calls and not-runs stay here. Not a user document.

Release notes: draft 3 approved by the owner on 2026-12-17.

Items come from the first-parent merge history since `v0.1`.

Scope (plan-0.2 5.4, D12): everything on main since `v0.1`, plus the 0.2 IO decision. Not in 0.2: the Ultimate-forward work, the research-first space pass (M0-7), the rename.

## Highlights

- **A compiled BASIC and a p-code VM.** The VM is a shared library (`/lib/pvm`, CX formats 2 and 3); `bas` compiles the MS-congruent dialect with strings, `INPUT`, arrays, `SAVE`/`LOAD`, and `BUILD` writes a `.bx` file that `brun` runs. Mini C (`cc.py --pcode`) targets the same VM. Acceptance: `tests/test_pvm_machine.py` (VICE, and on the Ultimate, 2026-12-16).
- **Write-back buffer cache** with `SYS_SYNC` and `/bin/sync`, and the **power-off-after-write fix** (data before metadata, frees before reuse; also on the standard path, so a pre-existing data-loss bug). Landed (e1c97b1; full sharded suite 181 of 181 on 8425513). A power-off right after a write no longer leaves a file claiming data it never got: writes go out data before metadata, a freed block is written before it is reused, the cache evicts file data before metadata, and the write-back delay went from 2 s to about 8.5 s. `cp` of 33 blocks plus `sync` went from 119 s to 62 s on a 1541 with JiffyDOS. VICE only; the JiffyDOS-ROM subset and hardware were not run for it.
- **80-column console** (`con80`, opt-in module, soft 80x25 on the hires bitmap) with `{ | } ~ @` glyphs (checked by the owner on the real machine, 2026-12-16). `{ } ~` display but cannot be typed: the C64 keyboard has no keys for them. Open: the backtick glyph and keyboard chords.
- **1571:** a 1571 on the bus is held at 1 MHz and silenced while the fast path runs, and its clock is restored afterwards; `fast.km` refuses a 1571 running at 2 MHz. VICE only.
- **New commands:** `calc`, `cut`, `uniq`, `sync`, `chess`, `tetris`, `eject`/`reattach` (single-drive swap, needs a REU), `bas`/`brun`. (`du` was merged and reverted; `lseek` is a syscall, not a command.)
- **New since 0.1, also in the notes:** JiffyDOS protocol (0.1 was standard protocol only); shell `&&`, `||`, `$?`; `edit` `^L`/CLR redraw; `tail` reads only the end of a long file.
- **`date` fix:** setting the hour to 12 (`date 12:30`) no longer reads back as 00:30; the 6526's AM/PM flip is detected and corrected. Checked on the real 6526.
- **Kernel and filesystem:** c64fs format 2 (v1 dropped), 1581 volumes (`d81.km`), `/dev` inodes in one block, `exec`, a 155-page user pool, boot-only code released to the pool, `fast.km` write path.
- **Smaller binaries:** library split into per-routine objects (library 29,503 to 26,296 B), pvm 1,992 to 1,789 B, `src/lib` sacred-byte pass.
- **Test and tooling:** sharded container suite, `with-lock` pool of 12.

## IO

0.2 ships `fast.km` (module, reads and the second-drive fix) with `JIFFY=1` kept underneath for writes and for other devices, and `fast2.km` renamed `1581.km` (still a `LAB=1` module, not on the default disk). The KERNAL loader (`fast2`) ships on its own track; the new block-IO backport moves to 0.3 and gates retiring `JIFFY=1`. Owner call O2, 2026-12-16; evidence `docs/design/io-gate-paths.md` section 8.

Measured on the Ultimate (hardware, fw 1.2.1, JiffyDOS KERNAL, `tests/iobench_hw.py --reps 2`, true seconds from the debug stream), drive A with a JiffyDOS 1541-II ROM, fast against JiffyDOS: null 5.48 s against 7.34 s, walk 28.1 against 34.5, read 16.0 against 21.2, readback 17.1 against 22.2 (18 to 25% quicker); **write is about 5% slower** (82.8 s against 78.5 s, mean of two reps). Physical 1541 as device 9: fast beat the plain bus on every op, writes included, net throughput 696 against 291 B/s. That drive's ROM was not established by the run, so quote the physical cell as "a physical 1541", not as a JiffyDOS result.

Known: the drive-A write gap, and a physical cell with a known JiffyDOS ROM, are open for 0.3.

What has been measured for `fast.km`, the basis for the wording in the notes and the README:

- Hardware, emulated 1541-II with the JiffyDOS ROM, against JiffyDOS: the figures above (`docs/design/io-gate-paths.md` section 8).
- Hardware, physical 1541 (drive ROM not recorded), against the standard protocol: faster on every operation, writes included.
- VICE only, stock 1541 ROM, against the standard protocol: about 1.4 to 1.7 times faster (`docs/design/fast-io.md` 17 and 18.17).
- VICE only, JiffyDOS ROM drive: within noise of plain JiffyDOS (18.17), so the emulation does not show the hardware read gain.
- Not run: a physical drive known to have the stock ROM; a physical drive known to have JiffyDOS.
- Seen earlier on the emulated 1541-II: 3 of 45 blocks of one file fell back to the standard path, data correct, cause not found (17.3).

## Platform notes

- Classic (stock C64, 1541, no REU) boots; Expanded adds the REU block cache; Recommended is an Ultimate with UCI (UCI v1 as a module).
- The IO figures are hardware; the write-back, 1571 and size figures are VICE or build measurements.

## Known issues and caveats

- Formatting or writing a disk on a real 1541 fitted with the JiffyDOS ROM can fail with an i/o error; reads were not seen to fail. Drives emulated by a C64 Ultimate are not affected: on an Ultimate, format and write on its emulated drive instead. Otherwise, a retry may succeed; check the copy afterwards. Tracked for 0.3.
- **Deliberate break from 0.1: c64fs v1 is dropped.** Disks formatted by 0.1 are not readable by 0.2 (format 2 only, upstream's). Owner (2026-12-15): the drop stands; no practical dependency, the only v1 images are historical root volumes, and upstream gave up on it too. One plain line in the final notes; no read-only v1 path. Regression sweep 2026-12-15 (v0.1 to main): no command, `rootfs/bin` program or retired-stock behavior was removed; every stock-behavior retirement predates 0.1.

- **Process limit:** `MAXPROC` 10 in 0.1, 8 now.
- **Upgrade path:** `tools/mkimage.py upgrade` converts a 0.1 disk image (`docs/filesystem.md`); checked 2026-12-16 on an image built by the 0.1 tool (file read back); not booted.
- `brk` is not built.
- Tab completion with no match has been seen to misfire once in the keyboard tests (green since); please report it.
- A physical-1541 IO failure is new evidence against a passed gate; see `docs/design/io-attack-log.md`.

## Hardware run sheet

The standing list is `docs/hardware-notes.md`, "Hardware list" (boot, the five `Boot`/console tests, physical 1541 as device 8, `format` on expendable media). Add the 0.2 items, each under `tools/with-lock -r ultimate`, config restored by trap, a label echoed per step:

1. Power-off right after a write (the write-order fix): `cp` a file, kill power before `sync`, remount; the file is absent or complete, never claiming data it lacks. Drive 9 emulated, then the physical 1541. Physical 1541 passed 2026-12-16 (below); the emulated-drive cell was not run.

   The physical runs: 1541 with its stock ROM as a data volume (renumbered to device 11, Breadbox booted from the Ultimate's emulated drive), C64 switched off at its power switch with the drive left powered. Cut 1, after `cp` returned and before `sync`: both files complete, checksums as the originals (`sum`, `LAB=1` image). This one is weak, since close already writes a file out. Cut 2, during `cp` of a third file (disk activity had started, no prompt back): the third file is absent, the two earlier files keep their checksums, `df` blocks and inodes are as before the copy.
2. BASIC: `BUILD` a `.bx`, `brun` it (`Basic.test_hello`, `CompiledC`, `SharedVM`; passed on hardware 2026-11-24).
3. `con80` (`mod load`/`/etc/con80`) eyes-on, including `{ | } ~ @` glyphs (owner's eyes; hand-drawn). Passed 2026-12-16: all glyphs as intended, printed from a file.
4. The write-back cache: `sync`, `cache stat`, and a copy to the 1581 (FNX) with the JiffyDOS drive ROM. Passed 2026-12-16 with the FNX on its **OEM** ROM, not JiffyDOS: `format 10 c64fs`, two copies, `sync`, remount, checksums as the originals.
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
| hardware run sheet | partial. 2026-12-16 on the Ultimate (fw 1.2.1, drive A emulated 1541 on bus 9 with the JiffyDOS 1541-II ROM, JiffyDOS KERNAL), tree of a7abc92: `Boot.test_22_easy_commands` (includes `date 12:30:10` and `00:30:10` read back as set on the real 6526, and the `breadbox 0.2` banner), `test_02`, `test_13`, `test_07`, `test_10` and `tests.test_console`: 12 of 12 OK, 409 s; then `test_pvm_machine` `Basic` (hello, save/load, BUILD and brun), `CompiledC` and `SharedVM`: 7 of 7 OK, 701 s. con80 eyes-on (`cat` of a glyph file, 2026-12-16): green, owner's verdict. power-off after write on the physical 1541 and write-back with the FNX (OEM ROM): green, details under the run sheet. Boot from the physical 1541 as device 8 (2026-12-16, stock drive ROM, JiffyDOS KERNAL, 2 MB REU; image of the tree at c4ea54d written by `mcdup.py`, 683 sectors verified): shell reached, `echo`, `ls`, `wc`, `df`, and `mount 9 /mnt` of an emulated second disk: green, one boot. Not run, accepted by the owner for 0.2 (2026-12-16): power-off on the emulated drive, the FNX with the JiffyDOS ROM, a re-run of the IO benchmarks |
