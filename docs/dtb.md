# CBM Disk Transfer Benchmark (DTB)

DTB 1.1 is the public C64 disk-transfer benchmark by Obliterator918 / Strate:
<https://www.obliterator918.com/dtb/>. It is an end-to-end check of the ordinary
KERNAL `LOAD` and `SAVE` entry points, not a raw IEC or drive-command microbenchmark.

## What it measures

The program transfers a 44,956-byte file (177 blocks) with one KERNAL `SAVE`
call (`$FFD8`) and one KERNAL `LOAD` call (`$FFD5`). It times each call with the
CIA time-of-day clock, starting immediately before the KERNAL call and stopping
when it returns. DTB 1.1 uses the machine's PAL/NTSC mains frequency; the page
quotes roughly 100 ms timing precision.

The published score is measured bytes/second divided by the reference rate,
rounded to the nearest whole number:

- SAVE reference: 369 B/s
- LOAD reference: 400 B/s

For scale, 2,900 B/s SAVE is about 7.86x and displays as 8x; 7,000 B/s LOAD
is 17.5x and displays as 18x. The script reports both the exact B/s and DTB's
integer score.

DTB checks only the byte count, and its own data (each page filled with its page
number) cannot show reordered bytes. So at DTB's menu the harness overwrites the
buffer with a fixed pseudo-random pattern. It then requires: the saved file
matches; the file is a closed PRG of 177 blocks, allocated in the BAM; the
reloaded RAM matches; `$CF9C-$CFFF` is untouched; and CIA1 `$DC0E` bit 7 (the
50/60 Hz setting of the clock that times the run) is still what DTB chose.
Any failure gives `"ok": false` and a non-zero exit.

DTB's instructions recommend a freshly formatted disk because file layout and
drive head position affect results. The harness creates a fresh boot image and
a separate freshly formatted data image for every run.

## Fetch and run

The archive is deliberately not checked into this repository. The download page
and ZIP do not state a software licence or grant redistribution/modification
permission, and the ZIP contains the D64 benchmark image rather than source.
Keep the original archive in the ignored local `.dtb/` directory; do not vendor
it, patch it, or redistribute it as part of a build.

```sh
python3 tools/dtb.py fetch                 # once, on the host; verifies the pinned SHA-256

tools/ci/run.sh dtb                        # functional/regression run, PAL and NTSC
BREADBIN_CI_JIFFY="$HOME/.cache/breadbin-ci/jiffy" \
  tools/ci/run.sh dtb                      # JiffyDOS KERNAL + 1541-II ROMs
tools/ci/run.sh dtb DTB_ARGS="--std pal"  # one standard
```

DTB times with the emulated machine's own clock, so host load does not change
the result and an exclusive run is not needed.

The test uses VICE's 1541 true-drive emulation. `tools/ci/run.sh` runs it in the
normal breadbin CI container and reserves a VICE slot. Results are emitted as
one JSON object per standard. The output includes the selected standard, ROM
configuration, active LOAD/SAVE vectors, hook status, bytes/second, seconds,
DTB score, the pinned archive SHA-256, optional throughput-floor checks, and
both integrity checks. Without `--min-load-bps` / `--min-save-bps`, speed is
report-only: a stock-speed pass-through can complete the integrity checks, but
the JSON does not claim it met a performance target.

VICE is for repeatable functional and regression testing, not a leaderboard
claim. The DTB site publishes no score-submission procedure and states no
requirements: its table holds the author's own tests. Measure on a physical
C64/1541 before advertising a figure as a hardware result, and record machine/drive models, ROMs, PAL/NTSC, media, and exact
commit with such a measurement.

## Testing a resident PRG

The PRG must sit in the repository outside `build/` (the CI container copies the
tree without `build/`); `.dtb/` is ignored by git and works.

Pass the PRG to the harness. By default it adds it to the boot disk as `loader`
and types `LOAD"loader",8,1` followed by `RUN` at BASIC. The `,1` matters: it
honours the PRG's load-address header and also works for a BASIC SYS-stub PRG
at `$0801`. Override the install sequence for a loader with a different entry
point or command syntax:

```sh
tools/ci/run.sh dtb DTB_LOADER=.dtb/loader.prg
# Enforce the current project target floors (about 7 kB/s LOAD, 2.8 kB/s SAVE):
tools/ci/run.sh dtb DTB_LOADER=.dtb/loader.prg \
  DTB_ARGS='--min-load-bps 7000 --min-save-bps 2800'
# A different install sequence (here: not RUN but a SYS), PAL only:
tools/ci/run.sh dtb DTB_LOADER=.dtb/loader.prg \
  DTB_ARGS='--std pal --install "load\"loader\",8,1" --install "sys 49152"'
```

By default a supplied loader must replace both RAM indirection vectors used by
KERNAL LOAD and SAVE (`$0330` and `$0332`). The harness snapshots the original
vectors at boot rather than assuming a particular KERNAL ROM's internal
addresses, and checks that DTB loading/startup has not reset them. It reports
whether each vector was changed. A changed vector does not prove the loader did
the work (a hook may fall back to the KERNAL), so gate speed with the
`--min-*-bps` floors. For comparison with a historical
loader that accelerates only one operation, explicitly relax the other check:

```sh
tools/ci/run.sh dtb DTB_LOADER=.dtb/old-loader.prg \
  DTB_ARGS='--std pal --allow-stock-save'
```

That is a comparison run, not a passing LOAD+SAVE product acceptance test: the
JSON will say `isave_hooked: false`. The equivalent
`--allow-stock-load` option exists for SAVE-only implementations. Do not use
either option for the resident loader release gate.

DTB 1.1's PRG loads at `$0801` and occupies `$0801-$119E`. Its transfer buffer
is `$2000-$CF9B` (the startup fill covers `$2000-$CFFF`). A resident image must
survive both the benchmark program load and that fill. `$11A0-$1FFF` is the
contiguous low-RAM window between those regions; a loader placed there is a
natural candidate, subject to its own stack, workspace, BASIC, and interrupt
requirements. Anything inside `$2000-$CFFF` is destroyed at DTB's start. Other
possible placements include RAM under I/O (`$D000-$DFFF`) or under KERNAL
(`$E000-$FFF9`), but those require deliberate banking; DTB itself uses I/O for
its timer and writes the NMI vector in the RAM at `$FFFA/$FFFB`.

## KERNAL call conditions

The DTB 1.1 disassembly makes the call contract unusually concrete:

- LOAD calls `$FFD5` with destination `$2000` (`A=0`, `X=0`, `Y=$20`) while
  `$01=$37`.
- SAVE sets `$B0/$B1` to `$2000`, passes `A=$B0` and end `$CF9C` in `X/Y`,
  and calls `$FFD8` with `$01=$36` (BASIC ROM banked out). It restores `$01=$37`
  after the call.
- DTB leaves the LOAD/SAVE vectors at `$0330/$0332` available for the resident
  replacement.
- It zeroes `$FB-$FE` just before each call, so a loader cannot keep state
  there, and it waits for the jiffy clock (`$A2`) to tick before timing, so
  interrupts must be left running.

In particular, a SAVE implementation cannot assume the normal `$01=$37`
mapping: it must handle the BASIC-ROM-out case and restore the machine state
expected by the caller. The harness proves that the calls complete and transfer
the expected bytes, but it does not inspect every register or interrupt-state
side effect; those remain loader-level obligations.

## Baselines

Stock ROMs:

| Standard | LOAD | SAVE |
|---|---:|---:|
| PAL | 401–404 B/s (1x) | 371–372 B/s (1x) |
| NTSC | 404–405 B/s (1x) | 378 B/s (1x) |

With `JiffyDOS-C64.bin` and `JiffyDOS_1541-II.bin` (ROM basenames emitted in
the JSON, with local paths deliberately omitted):

| Standard | LOAD | SAVE |
|---|---:|---:|
| PAL | 3,685–3,810 B/s (9–10x) | 919 B/s (2x) |
| NTSC | 3,685–3,842 B/s (9–10x) | 919–921 B/s (2x) |

A run is not cycle-exact: where the disk is in its turn when a call starts
depends on the harness, and DTB's clock steps by 0.1 s. Fast loads have varied
by about 4% between runs, so do not read a smaller difference as progress.

The [public NTSC hardware table](https://www.obliterator918.com/comparison-of-commodore-64-speed-loaders/)
records stock 1541 at 403/370 B/s LOAD/SAVE, close to our 401–405/371–378. Its
1541-II + JiffyDOS entry is 3,746/925 versus our 3,685–3,842/919–921; that is a useful
scale check, but not like-for-like because this harness still selects VICE's
`1541` drive model with the 1541-II ROM image. VICE results are regression
measurements, not leaderboard measurements. The same table's best 1541 rows without extra RAM or a custom disk format are
about 5,400 B/s LOAD (Action Replay 5) and 2,900 B/s SAVE (Warp Speed).
