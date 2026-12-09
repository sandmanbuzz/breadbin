# Fast SAVE: restart plan (2026-12-09)

Owner, 2026-12-09: Claude takes the SAVE lane over from the ChatGPT agent. This note says what is kept, what is dropped and why, and the order of work. It is a plan, not a result. Base: `loader/int` 3217350.

## Target and yardstick

DTB 1.1's own SAVE of 44,958 bytes (177 full blocks) to a fresh disk: 2.8 to 3.0 kB/s, so about 15 to 16 s for the whole call (memory `project-kernal-loader-target`). For scale (docs/dtb.md): stock 370 B/s, JiffyDOS 919 B/s, Warp Speed 2,900 B/s.

**What the numbers already say.** JiffyDOS moves bytes fast and lets the 1541 DOS write the sectors, and it stops at 919 B/s. So a fast transfer feeding the DOS's own write jobs cannot reach the target: the sectors must be written by our own drive code (srv5's writer family). The metadata (directory entry, BAM, names, errors) stays the DOS's wherever it is cheap enough, because that is where compatibility lives.

## Decision: restart on `loader/int`, keep the direction and the facts

ChatGPT's direction (the DOS owns metadata, our writer owns data sectors, GCR encoded on the C64) is right and stays. Its branch (`loader/save-int-chatgpt` 60f294d plus a large staged, uncommitted tree) is not carried forward, for these reasons:

1. **Nothing in it is on a fast path.** Its "DOS-allocated" chain is made by writing the whole file through KERNAL `CHROUT` first (a 602-byte placeholder for a 600-byte payload), which is a stock-speed SAVE, then overwriting the same sectors raw. No speed was ever measured, and the shape cannot produce one.
2. **The writer delivery is pinned to one build.** The non-RES writer reaches the drive as a dictionary delta against the RES image of 1051c8a (fixtures pinned to that hash), plus a re-upload of the 85 handback bytes that the write's GCR tail overwrites at `$0600`. Every change to RES breaks it, and RES is still moving.
3. **Its base is pre-RES** (e0d0a8c), and the review (swarm m-20261208T183245Z) found the C64 read-back check never compared data, the probe stub ran with the KERNAL out and IRQs on, the encoder used user RAM (`$4000`-`$55FF`, inside DTB's range) and borrowed `$F0`-`$FC` without restoring it, and the cleanup zeroed `$98`.

Kept as inputs (facts, all checked under VICE by that lane or its review):
- The stock SAVE entry (`$F5DD`) only stores the range and jumps through `ISAVE` (`$0332`): it opens nothing first, so `$98` at `ISAVE` counts only the caller's files. ABI at entry: range in `$C1`/`$C2` to `$AE`/`$AF` (exclusive), device in `$BA`, name in `$BB`/`$B7`.
- The 1541 DOS's allocation behaviour (B-A's 65 hint, BAM persistence, the extra block on an exact multiple of 254), and the KERNAL probes in `test_save.py` as fixtures if needed.
- `enc_c64.inc` (405 bytes) as a reference encoder, not as resident code.

## Contract (no new restriction)

The SAVE hook takes the call only when the LOAD hook would take a LOAD, and hands everything else to the original `ISAVE` untouched:
- device 8, drive 8 alone on the bus (lane H's probe);
- no file open on device 8 (`$98`/`$0263` scan, as `hmain` does);
- a plain name (no `:`, `,`, `@`, `$`, `*`, at most 16 characters);
- the range non-empty and not over the hook's own memory.

This is the rule the owner already accepted for LOAD. Every KERNAL channel and every DOS channel is preserved, because any call that could touch them goes the stock way, so the "no other drive file open" restriction ChatGPT proposed is not needed and nothing new goes to the owner. `@0:` replace can come later as a fast case; until then it is stock.

## Shape of one fast SAVE (to be agreed with the fast2 thread)

1. **Gate** as above; else the original `ISAVE`.
2. **DOS creates the entry.** KERNAL `OPEN "NAME,P,W"`, the two load-address bytes, `CLOSE`. The DOS checks the name (63 FILE EXISTS), write protect (26), a full disk or directory (72), grows the directory, allocates the first block and writes BAM and entry. Any error: report it as the stock SAVE would and stop. Cost: about one OPEN/CLOSE.
3. **Plan the chain on the C64**: read 18/0 (the BAM, which the DOS just wrote) with the fast read, extend the file from the DOS's first block by the DOS's own rule (`d64lay.dos_next`, already checked against vdrive) at an interleave we choose for the writer, never track 18. Too few free blocks: scratch the entry (`S0:NAME`) and answer as the stock SAVE does on 72.
4. **Write the data** with our writer, the C64 encoding block n+1 while the drive writes block n, verifying on the drive (see below).
5. **Commit metadata last**: the BAM (18/0) and the entry's block count, written so that a failure before this step leaves a valid one-block file and no leaked blocks. Then make the DOS drop its cached BAM (`I0`), so the next DOS write cannot put back the old one.
6. Hand drive 8 back as the LOAD hook does (RES: resident; else QUIT and `dwait`), read the error channel to `00`, return as the ROM's SAVE does (C clear, ST, `$AE`/`$AF`).

Step 5 is the one piece of DOS logic we replicate (BAM bits and free counts, the entry's count). The checks against it are the DOS's own: `V` (validate) on the result must change nothing, and c1541 and the DTB harness's `d64_problems` must agree.

## Writer: what the drive must do (fast2 thread's code)

srv5's writer today writes one sector per two LOADs and reads it back a revolution later: about 200 ms a sector, so about 1.2 kB/s at best. The target needs about 2.3 sectors a revolution. The questions for the fast2 thread, which owns the drive side:
- **Batch and verify by track**: take several encoded sectors for one track, write each as its header comes round, then verify them all in one following revolution on the drive (a checksum compare, no transfer back) and report one status for the batch.
- **Where the writer lives with RES.** RES has no writer and its pages 2 to 5 are full. Proposal: SAVE hands the resident srv5 back (as any foreign ATN does), then uploads a writer build through the same cold boot path LOAD uses, and the next LOAD uploads cold again. DTB's SAVE comes before its LOAD, so this costs DTB nothing extra. No delta patch against RES.
- **C64 memory.** The free tail under I/O (about 1.7 kB above the drive images) for the encoder and the writer's image; the IEC host code in `$F7A8`-`$F8FF` (344 bytes) or room won by the size review's items. Buffers: LOAD's `UT1`-`UT4`, `REC` and `BUFP` are idle during a SAVE. Never user RAM, never `$A000`-`$BFFF`.

## Order of work

1. Hook skeleton: `ISAVE` stub, the gate, pass-through. Tests: every ineligible case is byte-for-byte the stock SAVE (open caller file kept and readable after); DTB with the hook installed gives stock SAVE and the LOAD unchanged.
2. Steps 2, 3 and 5 with a slow writer (DOS `U2` per block) so the metadata path is proven before speed: sizes 1, 2, 254, 255, 508, 177 blocks, multi-track; `V` changes nothing; c1541 extracts; stock and JiffyDOS ROMs.
3. The fast writer (with the fast2 thread), then DTB SAVE under VICE, PAL and NTSC.
4. Failure paths: write protect, disk full, directory full, a bad verify, RUN/STOP.
5. Hardware (physical 1541, drive A) under the `ultimate` lock, when the fast2 thread releases the drive.

## Drive RAM with a write file open (map, 2026-12-09)

`HookSaveMap.test_map` (VICE, stock 1541 ROM): OPEN 1,8,1,"M" (a new file), the load address sent, no CLOSE,
after a warm stock SAVE. What the DOS holds then:

- Channel: `lintab` SA 1 (`$022C`) = `$81` (channel 1, write); `buf0` ch 1 (`$A8`) = buffer 1 (`$0400`), its
  pointer (`$9B`) at `$04` (link + load address); its block T21 S5 (header `$08/$09`).
- Directory: buffer 2 (`$0500`) holds the directory block with the new entry at `$0562` (type `$02`, no
  `$80`: open; T/S 21/5; "M"). BAM in buffer 4 (`$0700`), dirty (`$02F9`).
- Command channel ch 4 in `$0200` (buffer 5), error ch 5 (buffer 6, `$02D5`), internal ch 6 on buffer 3
  (`$0600`). `bufuse` (`$024F`) = `$FA`: buffers 0 (`$0300`) and 2 (`$0500`) free.
- The ROM's own GCR overflow (`$01BB-$01FF`) and stack are live.

srv5 (resident LOAD server) uses `$0040+19 $0080+105 $0100+238 $0200+256 $0300+256 $0400+512 $0600+85
$0700+34` and more: the channel tables (`$99-$B4`, `$022B-$02FA`), the write buffer, the directory buffer
and the BAM's first 34 bytes. So the takeover cannot run under srv5 or keep srv5 resident: srv5 goes away
first (handback), and the writer lives in the DOS's free buffers (`$0300`, plus `$0500` once the directory
block is no longer needed: CLOSE reads it again), leaves the channel tables, `$0400` and `$0700` to the DOS
except through the DOS's own rules, and the DOS's CLOSE finishes the entry and the BAM. A trap: reading
the error channel and closing SA 15 closes every file (the driver's error-channel read did).

The JiffyDOS 1541-II drive ROM (`BREADBIN_CI_JIFFY`, same test) holds the same layout: the same channel, the
same buffers and `bufuse`, the same first block (T21 S5), the entry at `$0562`; it differs at `$02A3`
(`$61`, stock `$83`) and in the stack. Its allocation (interleave, `dos_next` dec 0) differs only from the
second block on, so a writer that asks the DOS for each next block needs no ROM-specific rule.

## Hardware: stage 2 on the physical 1541 (2026-12-09)

`tools/hw/dtbhw.py` (tip ea76461), JiffyDOS KERNAL, stock 1541 drive ROM, device 8 alone, a freshly formatted
disk, NTSC-50. DTB's F3 SAVE sets `$01=$36` (BASIC out) and saves `$2000-$CF9B`, so it takes the hook's stage 2
(the DOS makes the entry and first block, sv.s writes the rest with U2): 167.5 s and 167.7 s (268 B/s, two
sessions). The same session's no-hook run (the ROM's SAVE): 132.1 s (340 B/s). Each time the hook's LOAD then
read the file back with the right bytes (`bad_bytes` 0). So on the real drive stage 2 is correct and 21%
slower than the ROM: about one revolution more per block (35.6 s over 177 blocks). Stage 2 alone must not
ship; the fast writer replaces the U2 loop. (A VICE check with BASIC in saw no difference, because there
both runs fall back to the ROM.)
