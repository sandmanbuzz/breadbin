# 1571 support: feasibility and sizing (2026-12-13)

Study first (no code changed, nothing run); the silencer pass and the VICE results at the end came after the owner's call. Base: local `main` at ef8949d (the hook with the S0 guard `hty`, `fast2-1581-plan.md`), `plan-0.2.md` on `claude/project-thread-ux5ova` (59dffc3), `src/mod/fast.s`, `fast2.s`, `d81.s`, `experiments/gcr/srv5.s`, `hookres.s`, and Krill's loader 1.94 (`ref/krill-loader-v194`, BSD-3, whose `drivecode1571.s` and `install.s` support the 1570, 1571 and 1571CR, single- and double-sided). No `repo-split.md` exists on any local branch; the split is taken as stated in the brief (the loader in its own repo, 0.2 possibly without it).

A *unit* below is one focused thread-day including its VICE gate. Hardware time is counted separately because it needs the lock and, for a 1571, the owner's hands (see "Bench").

## The owner's assumptions, checked

| assumption | verdict | evidence |
|---|---|---|
| T1 (1571 as a 1541) is already covered | **Safe, not fast.** The PRG refuses a 1571 and gives the ROM's LOAD/SAVE; the OS treats it as a slow 1541. Nothing gives a 1571 the fast path today. | `hty` (hookres.s:428) accepts only `'4'` at `$E5C6`; a 157x reads `'7'` there (Krill `install.s`, `not1541: cmp #'7'`). `fast.km`'s probe wants `$FE67` at `$FFFE`, the 1541's IRQ vector, **which a 1571's ROM has too**: see the correction at the end. srv5's resident path calls 1541 ROM addresses (`$EB25`, `$EB22`, `$FF49`, `$C194`, quit5's `$EAA0-$EB21`). |
| T2 (GCR double-sided) is not painful on top of T1 | **True for LOAD and for the OS, not for SAVE.** | LOAD is a side bit and a track offset. SAVE has to commit a BAM split over 18/0 and 53/0, by its own rule, with the failure atomicity fast SAVE already guarantees for one sector. |
| T3 (MFM) is a long stretch | **Worse: for the loader it has no use case, and nothing on the bench can test it.** | The 1571 DOS reaches MFM only through burst commands, whose data comes back on fast serial (SRQ), which a C64 cannot take. There are no CBM files on an MFM disk to LOAD. |

## T1: a 1571 (or 1570) in 1541 mode, D64, 35 or 40 tracks

What is the same: VIA1 `$1800` port B (DATA, CLK, ATNA, the device-number bits, ATN in), VIA2 `$1C00` (stepper, motor, LED, density, SYNC, byte-ready on SO), the speed zones, 300 rpm, 2 KB of RAM with the buffers at `$0300-$07FF`. A 1571 powers up in 1541 mode at 1 MHz.

What differs: the 32 KB ROM (every ROM address), some DOS zero page, VIA1 port A (bit 2 side select, bit 5 the 1/2 MHz clock, bit 7 byte-ready), a track-0 sensor, the 1571CR's ROM (Krill tells it apart by `$E5C2`).

**PRG (loader) changes.**
- Guard: accept `'7'`, so 1 to 2 host bytes in `hty`, in an area recorded as full. The bytes need to be found first (the plan-0.2 byte ledger).
- Drive side, cheapest form: run the **cold (non-RES) srv5 path only** on a 157x. Upload per LOAD and quit by `JMP ($FFFC)`, which needs no ROM address. The resident path's ROM touch points get 1571 equivalents later or never.
- Zero-page facts srv5 and the host read from the DOS: the current track (`BTRK`, the 1541's `$22`), the disk ID (`$12/$13`, `$16/$17`) and the device number (`$77/$78`). Krill's 1571 code keeps `$12/$13` as the ID. The others are unknown (spike S3).
- Clock: force 1 MHz on entry (VIA1 PA bit 5, on a 157x only). A drive that a C128 or a `U0>M1` left in 1571 mode runs at 2 MHz and would break every cycle-counted loop. srv5 is link-bound (about 8 kB/s against about 26 kB/s off the disk), so 2 MHz buys LOAD nothing. Krill uses 2 MHz for its own GCR decode and drops to 1 MHz for the transfer.
- SAVE: the writer and the D64 BAM rule are unchanged. A 1571 in 1541 mode allocates like a 1541. That is unchecked: compare its layout with `d64lay.dos_next`.

**Size:** 2 to 3 units for LOAD and SAVE on the cold path, plus a hardware session. **Risk: low to medium.** The one real unknown is whether srv5's Krill-shaped 1 MHz reader keeps its margins on the 1571's gate-array byte-ready. VICE answers it in an hour once it has the ROM (spike S2), but only a real 1571 settles it (see Bench).

**OS.** It works today through the standard `U1`/`U2` path (README: "a real 1541 or 1571"), untested because the container has no 1571 ROM. `fast.km` does not refuse a 1571 (corrected below). Whatever 1541 block driver 0.2 builds (plan-0.2 B1/B2) inherits the PRG's T1 answers.

## T2: 1571 native GCR, double-sided (D71, 70 tracks)

**PRG LOAD (low-hanging once T1 exists).** Seek: a track over 35 sets the side bit and steps to `t - 35`. That is about 20 to 30 drive bytes, the same shape as Krill's `trackseek`. The host planner maps `t > 35` to `t - 35` for zones and sector counts, a few host bytes. Directory and BAM reads stay on track 18. The DOS mode does not matter for LOAD, because we read the chain ourselves. **About 1 unit, low risk.**

**PRG SAVE (the painful part).**
- BAM: the free counts for tracks 36 to 70 are in 18/0 (`$DD-$FF`), and their bitmaps are in 53/0. The commit becomes two sectors. A failure between them must still leave a valid file and no leaked blocks, which is the guarantee fast SAVE gives today with one sector.
- Allocation: any valid allocation passes `V`, but SAVE must not use side 1 when the DOS is in 1541 mode on a single-sided view, and it must say what it does on a disk that the DOS formatted as double-sided while in 1541 mode.
- The DOS caches the BAM. The `I0` after the commit has to drop both halves.
- **2 to 4 units, medium risk** (metadata). A sane first cut: D71 SAVE allocates on side 0 only and hands the call to the ROM when side 0 is full. That is about 1 unit, with no 53/0 write.

**OS (the lowest fruit in this study).** A `d71.km` geometry module cloned from `d81.km` (159 lines: four hooks, a probe, no resident bytes). Block n maps to a track and sector over 70 tracks with the 1541 zone table doubled. `mount` sends `U0>M1` so the DOS's `U1`/`U2` reach side 1. The module also needs a probe that tells a 1571 from a 1541 (`U1` of track 36 works only on a two-sided drive in 1571 mode), `mkimage.py d71`, and `format` support. A c64fs volume is 1,366 blocks with a one-block bitmap. **About 1 to 1.5 units, low risk**, and it needs no loader code at all. Least surprise: `U0>M1` changes the user's drive mode, so `umount` should put back `U0>M0`.

**OS fast path for a 1571 (optional, after 0.2's 1541 driver).** `fast2.km`'s shape (the DOS's own job read, then a 2 MHz two-bytes-a-handshake send) fits a 1571 in 1571 mode almost as it stands. The 1571's job queue is 1541-shaped (`$00+n`, headers `$06+2n`), and its `$1800` DATA/CLK bits sit where the 1581's CIA `$4001` bits are. What changes is the job addresses, the port address, VIA versus CIA write timing (to check), and dropping the 1581 track-cache calls (`STROBE` `$FF54`, `CTRK` `$95`). Expect reads like `fast2.km` on the 1581 (4 to 5 times the standard path), not srv5's rate. **2 to 3 units, medium risk.** It stays OS-owned, so it does not tie 0.2 to the loader repo.

## T3: MFM (the 1571's WD1770)

- **PRG:** no use case. LOAD and SAVE name CBM files, and an MFM disk has none: the 1571 DOS uses MFM only for the C128's CP/M and foreign formats, through burst commands. Inventing a CBM-on-MFM layout would give disks that no other software reads. Recommend a **non-goal**.
- **OS:** a new block device. That means our own drive code for the WD1770 (`$2000-$2003` in the 1571: restore, seek, read and write sector, write track for a format), plus the switch between the GCR path and the controller (which bit does it is unknown), a geometry module, and a format. At 300 rpm and 250 kbit/s, a side holds 9 x 512 or 16 x 256 bytes a track. Over 40 tracks and two sides that is about 1,440 blocks against D71's 1,366, so **about 5% more space and no speed gain**, because the link is the limit and not the disk. The only real value is interchange (reading CP/M or PC 360 KB disks), which is a filesystem product of its own.
- **Bench: none.** No physical 1571, and whether the Ultimate's or VICE's 1571 emulates the WD1770 is unknown (spike S6).
- **Size: 6 to 10 units after a bench exists, high risk.** Confirmed as a stretch. The stronger reason to park it is value, not effort.

## Bench and testing

- **VICE:** the container has no 1571 ROM (`fast2.md`: "VICE's drive 9 never answered"). `tools/setup-vice-roms.sh` fetches its ROMs from VICE's own mirror, so adding the 1571's ROM (and the 1570's, if wanted) is one line. That one line unlocks T1 and T2 in CI: a Hook variant with drive 8 as a 1571 (rst 12 today, fast after T1), D71 images.
- **Ultimate:** `tools/ultimate.py set_mode(drive, 1571)` exists and loads the 1571 ROM. Whether firmware 1.1.0 on this machine accepts it, and whether it runs a D71 with side select and 2 MHz faithfully, is unchecked (spike S4).
- **Mixed bus:** fast2's up-link is ATN, so `hbus` gives rst 11 (ROM speed) whenever another device answers. A 1571 test as device 8 on the Ultimate needs the physical 1541 and the FNX-1591 **powered off**: renumbering is not enough, because a renumbered drive still answers ATN. That takes the owner's hands, the same as the 1581 runs, until silencers land (plan-0.2 D2). The OS paths (`d71.km`, the standard path) do not care.
- **No physical 1571.** Without one, the evidence for "works on a 1571" tops out at VICE plus the Ultimate's emulation. The gate-array byte-ready margin in T1 is exactly what only real hardware can show. Name this in any release note, or borrow or buy a 1571 before claiming it.

## Repo split and the 0.2 backport

- With the loader in its own repo, PRG T1 and T2 live there. The shared knowledge (157x detection, the zero-page addresses, the side-select seek) should be written down once, as `hardware-notes.md` entries, not as code both repos copy.
- With 0.2 shipped without the loader, the OS still gets the best 1571 return: `d71.km` (T2 geometry) on the standard path is independent of the loader, small, and fits plan-0.2 8.5's "polish, gaps closed".
- Do not build the OS's 1571 fast path on srv5. That would make 0.2 depend on the loader repo's drive code. The `fast2.km` shape is OS-owned already.
- Ordering: the hook's host bytes are recorded as full, and the 1581 S2 to S4 plus the silencers are queued for the same bytes. PRG T1 should wait until after the 1541 milestone gate (plan-0.2 D4) and S4's dispatch-by-type, and then ride that dispatch: a 157x becomes one more type, and its server is a drive upload, not host bytes.

## Low-hanging, known-unknown, stretch

**Low-hanging:** the 1571 ROM in the VICE setup (one line); `d71.km` for the OS (1 to 1.5 units); PRG T2 LOAD once T1 exists (1 unit); PRG T1 on the cold srv5 path (2 to 3 units).

**Known-unknowns, each a cheap spike:**
- **S1:** a VICE Hook run with drive 8 as a 1571 should give rst 12 and a byte-exact ROM LOAD. This proves "safe today". About an hour.
- **S2:** the same with `hty` patched to accept `'7'`. Does srv5's cold path load byte-exact at 1 MHz? About half a unit.
- **S3:** `M-R` of the 1571's zero page around an `I0` (VICE, then the Ultimate), to find the current track, the ID copies and the device number. These are facts, not ROM code.
- **S4:** the Ultimate in 1571 mode. Does firmware 1.1.0 take `set_mode 1571`, does a D71 mount, do the side and 2 MHz bits behave? This needs the lock and the other drives powered off.
- **S5:** does a 157x left in 1571 mode come back from `JMP ($FFFC)` in 1541 mode? That is a user-visible change of the drive's mode.
- **S6:** does VICE's or the Ultimate's 1571 emulate the WD1770 at all? This decides whether T3 has any bench.
- Also: whether a 1571's own D64 SAVE allocates as `d64lay.dos_next` predicts, and the VIA-versus-CIA write timing for a `fast2.km`-shaped 1571 send.

**Stretch:** PRG T2 SAVE across both sides (2 to 4 units, metadata risk); an OS 1571 fast block driver (2 to 3 units); T3 MFM in any form (6 to 10 units after a bench, low value, a non-goal for the loader).

## Owner's call (2026-12-13) and the 1571 silencer

Owner: a physical 1571 exists but is in the shop (as is the classic C64), so this is VICE only on both the loader and the OS side until a separate hardware thread fixes it. **T1 deferred**: a 1571 is treated as a 1541 with an incompatible ROM, which takes the slow path (`hty` gives rst 12; the OS uses `U1`/`U2`). **T2** only on top of T1, if a use case appears. **T3 is out of scope** (no use case). **A 1571 silencer is in anyway**, because a 157x on the bus, even in VICE, must be silenced or the loader must fall back.

Silencer sizing. `sil.s` (the 1541 family's silencer) uses no ROM addresses. It is loaded into a `#` buffer and started by `M-E`, waits for the DOS's jobs, freezes them, and works only on VIA1 (`$1800` port B, CA1 for the ATN edge, T1 for its timeout). Every one of those is 1541-shaped on a 1571 as far as is known, so the expectation is that it runs **unchanged on a 157x at 1 MHz**. Two things are left:
- **Identify the drive.** The probe that picks a silencer per device must accept `'7'` at `$E5C6` for `sil.s`, not only `'4'`.
- **Clock.** A 157x that a C128 or a `U0>M1` left in 1571 mode runs at 2 MHz. That halves `sil.s`'s cycle-counted timeout and exit timing (T1 counts at 2 MHz). Either force 1 MHz for the duration (VIA1 port A bit 5, restored on exit), or refuse the fast path for that device. Forcing 1 MHz costs a few drive bytes and has to be put back on every exit.

Unknowns to check in VICE, once the 1571 ROM is in the setup script: whether the 1571 pulls DATA in hardware on ATN against ATNA the same way, whether CA1 carries the ATN edge, and whether the DOS's job wait sees the same job-queue bytes. Size: about half a unit to a unit on top of the mixed-bus work already planned (plan-0.2 8.3). Under VICE it is close to the `SilMix` test with drive 9 as a 1571. The 1541 family and the 1581 already have that test.

## Results (VICE, 2026-12-13)

On the container's VICE with the 1571 ROM (`dos1571-310654-05.bin`, now fetched by `tools/setup-vice-roms.sh`; `tools/ci/run.sh` fetches again when it is missing):

- **`sil.s` runs on a 1571 in 1541 mode unchanged.** `Sil71` (drive 9 a 1571): control fails as it must (19 bad blocks with drive 9 in its DOS); silenced, drive 9 holds across the bursts, a 22-unit hold keeps it, the 63-unit exit signal gives it back, error channel `00`, the 500-byte file reads back whole. So, under VICE's model (which drives a 1571's VIA1 and IEC lines with the 1541's code, so this could hardly fail there), the 1571 pulls DATA on ATN against ATNA the same way, CA1 carries the edge, and the job wait works. On a real 1571 the ATNA gate is still open until hardware.
- **At 2 MHz it fails, as predicted.** `Sil71Native` sends `U0>M1` first (h9's new pre-command). With `sil.s` as it was, the bursts were silent but the 22-unit hold already ended the silence (pc `$EC19`): the timeouts run at twice the speed.
- **The fix, in `sil.s` itself (226 to 253 bytes).** It reads `$E5C6`; on `'7'` (the 1571; Krill's loader reads `'7'` on a 1570 too, not tested here, and the 1571CR is not covered: Krill tells it apart at `$E5C2`) it saves VIA1 port A, clears bit 5 (1 MHz) for its run, and writes port A back on the way out (both through `$180F`, the no-handshake copy, so the CA1 flag the DOS may owe a look is not cleared). No build option and no host-side choice: the 1541 family and the 157x get the same bytes. After it, `Sil71Native` passes the whole test; port A reads `$01` inside the silencer (bit 5 clear: 1 MHz) and `$A1` after the exit (bit 5 set: back at 2 MHz). Negative control: with the exit's write-back of port A removed, the drive stays at 1 MHz under a DOS in 1571 mode and finishing the file fails (error channel `23`), so the test sees the restore. `Sil71` and the 1541 `Sil` pass too. Any other ROM byte is taken as 1 MHz, so the probe must send `sil.s` only to a drive that reads `'4'` or `'7'` (a JiffyDOS 1571 ROM is unseen).
- **Identification.** Done inside the silencer, so the probe that picks a silencer per device only has to send `sil.s` to both `'4'` and `'7'`. That probe is not built yet (plan-0.2 D2: the hook has no silencers).
- **`SilMix71`**: drive 10 a 1581 under `sil81.s`, then drive 9 a 1571 under `sil.s`: both silent across the bursts, both kept by the short hold, both given back, both files whole, both error channels `00`. Control fails as it must.
- **S1** (`Hook.test_drive8_1571`): a 1571 as drive 8, the only drive: `hty` gives rst 12, and the ROM's LOAD of X is byte-exact, twice (398 B/s, DTB's ROM speed).

**Correction: `fast.km` takes a 1571.** Its probe checks only the IRQ vector at `$FFFE` (`$FE67`, which the 1571 ROM has too) and the channel tables at `$022B`/`$A7`. `tests.test_fast` with `BREADBIN_VICE_ARGS="-drive8type 1571"` passes: the drive code installs, 499 blocks go the fast way, none fall back, the copies are exact. That is in 1541 mode. In 1571 mode (2 MHz) the module's drive code would run at twice its timing; not tested, because nothing in the OS sends `U0>M1`. This is a gate on the `d71.km` idea above: a `mount` that sends `U0>M1` with `fast.km` loaded would run the module's 1541 drive code at 2 MHz, so `d71.km` needs `fast.km` to refuse a 1571 first. Options for the owner: leave it (a 1571 is fast in 1541 mode, the common case after power-up), or add `'4'` at `$E5C6` to the probe, as `hty` does, and take the slow path everywhere, as the owner's T1 call reads. **Deferred (2026-12-13):** `fast.km` stays as it is (no effort on the 1571 beyond the silencer). Whoever builds `d71.km` adds the one-line refusal first: in `fast.s`'s `probe`, an `M-R` of `$E5C6` that must read `'4'`, as `hty` does.

None of the lab classes are in `tools/ci/shards.txt`; they run by hand (`tools/ci/run.sh test-only T="experiments.gcr.test_gcr_write.Sil71Native"`). Not run: hardware (no 1571), a 1570 or 1571CR, a JiffyDOS 1571 ROM, the `out` path of `sil.s` (no test covers a host that never answers the start, for any drive), the full suite (no kernel change).
