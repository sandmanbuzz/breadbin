# Loader packaging (host-only notes, 2026-12-15)

Owner's early notes (2026-12-15): shrink the loader PRG, a self-extracting installer, a leaderboard checklist,
an owner tour, branding. Nothing here touches the bench. Status: evaluation and design only; nothing built.

## 1. Does crunching buy blocks? (measured on today's build)

`ldboot.py` builds a standalone disk. Two parts matter, and they load differently:

| Part | Size | Loaded by | Slow? |
|---|---|---|---|
| `LD` (stage, `ldb.s`) | 635 B, 3 blocks | the stock KERNAL LOAD | yes: the only slow part the user waits for |
| `LD2` (`ld.s` PRG) | 7,190 B, 29 blocks | the stage's own fast-boot wire (fastboot1541 shape) | no |

A general-purpose reference compressor on LD2's bytes, as a bound for a C64 packer (zx0, exomizer, tscrunch not
installed here; none was run):

- zlib level 9: 4,813 B (33 % saved), about 19 blocks.
- LZMA2 raw: 4,619 B, about 19 blocks.

A real 6502 packer lands near zlib, plus a decruncher of about 100 to 200 B and a decrunch pass of a few tenths
of a second at 1 MHz.

**Reading.** Packing LD2 saves about 10 disk blocks, but LD2 is read by the fast boot, so the saving in time is
small and the decrunch pass roughly cancels it. Packing the stage does not pay: 635 B is mostly the drive part
and tables, a decruncher would eat the gain, and 3 blocks cannot go below 2. The case that wins is a single
KERNAL-loaded PRG: today's two-stage shape already beats it, because the stage is 3 KERNAL blocks against 19
packed. So: **no crunch for the stage; LD2 packing is a disk-footprint saving, not a load-time one.** Open: the
stage's drive part might drop one block by a sacred-byte pass (that is the lever on the KERNAL-loaded cost).
Re-measure with a real packer before deciding; the numbers above are bounds.

## 2. Self-extracting installer (design)

Goal: a kid finds one PRG on a BBS, runs it, gets a loader disk.

- One PRG at `$0801` (`10 SYS2061`), carrying the stage, LD2 and a small file table (name, T/S plan is fixed by
  `d64lay`'s rule, so the table is only the bytes).
- On RUN: prompt for the target drive, check device 8 alone on the bus, format or ask for a blank disk, write
  the directory, BAM and files with the KERNAL's own channels (U2/B-W via the command channel: slow but
  universal; the loader's own write path is not available before it is installed).
- Layout must reproduce `ldboot`'s: LD first in the directory, LD2 at interleave 13, so `d64lay` is the
  reference and a host test builds the installer's output and compares the image with `ldboot`'s.
- Size: the stage and LD2 are 7.8 kB raw, so the installer is about 9 to 10 kB, or about 7 kB with the LD2
  packing of section 1 (the decruncher then lives in the installer, not on the disk).
- Gate: host unit test (image equal to `ldboot`'s), then VICE (install onto a blank disk, boot it, DTB).
- Not started. Risk: a KERNAL-only install onto a real 1541 needs the burst-write timing the loader avoids;
  use DOS block writes (`U2`) and accept the slow install.

## 3. Leaderboard checklist (what the repo already says)

The DTB site publishes no submission procedure and states no requirements (`docs/dtb.md`). The owner's call
(2026-12-08): the headline is the stock DTB 1.1 out of the box, which we believe matches the leaderboard runs.
Before any figure is advertised:

1. Physical C64 and drive only; VICE figures are regression numbers, not claims (`docs/dtb.md`).
2. Record machine, drive model, ROMs (stock or JiffyDOS), PAL or NTSC (ours: NTSC-50), media and exact commit.
3. DTB 1.1 unmodified, its own file, default options; harness verifies the bytes (0 bad bytes).
4. Five consecutive runs for a quoted figure (the cut rule uses this for the 1581); report the spread (about
   4 % run to run).
5. Screen on and no cartridge or extra RAM, so it sits with "no extra RAM or custom disk format" rows (best
   existing: about 5,400 B/s LOAD and 2,900 B/s SAVE; ours 8 kB/s and 3,079 B/s on the 1541).
6. Say what the loader needs (device 8 alone, or the silencers) beside the number.
7. Check the site for a submission channel before posting; contact details only as the owner decides.

## 4. Next actions

- Owner tour on hardware: needs the 1541 back as device 8 and a free bench; owner's hands.
- Branding: waits on the owner.
- Real-packer measurement of LD2 (install zx0 or exomizer in the container) if the owner wants the footprint cut.
