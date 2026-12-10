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

## Writer A: the DOS keeps the file (2026-12-09)

Stage 2's metadata path is replaced. The DOS now owns everything it would own in a stock SAVE; we only move
the bytes faster.

- **The DOS's block change, traced** (VICE, stock ROM): a byte for a write channel goes through `$D19D`, which
  stores it (`$CFF1`: `STA ($99,X)`, `INC $99,X`) and, when the pointer wraps, runs `$D1A3`. That routine
  allocates the next block (`$F11E`, which marks the BAM at `$0700` and sets it dirty), stores the link, and
  writes the full buffer with job `$90` (`$D0C7`, which also counts the block in `$B5/$BB`). The DOS's own
  verify job (`$A0`) follows each write. It then switches buffers (`$CF1E`).
- **The second write buffer.** After the first block change the channel holds two buffers: `$A8` = `$81`
  (buffer 1, `$0400`) and `$AF` = `$02` (buffer 2, `$0500`), and `bufuse` reads `$FE`
  (`HookSaveTrace`, three blocks written). So `$0500` is the DOS's from the first block change on, and only
  buffer 0 (`$0300`) is free.
- **Buffer 0 before the OPEN.** The OPEN itself can take buffer 0: when the new entry needs a new directory
  block, the file got `$80` (buffer 0) as its first buffer (`$A8` = `$80`, the 32 KB file of
  `HookSave.test_fast`, whose entry was the directory's ninth). The DOS then wrote our writer's code as the
  file's first block. So the C64 first reads `bufuse` by `M-R $024F` and falls back to the original `ISAVE` if
  bit 0 is set (a file of the caller's holds buffer 0), sends the writer, and marks buffer 0 used
  (`M-E v_wcl`), all before the OPEN.
- **Shape.** `OPEN 1,8,1,"NAME"` (the ROM SAVE's own), then the error channel read by `TALK 15` (not
  `OPEN`/`CLOSE 15`, which closes every file). Any error, such as 63, 26 or 72, means nothing is open, and the
  original `ISAVE` runs again and gives the same answer (after `M-E v_wfix` gives buffer 0 back). Then the load address through the DOS's own path
  (`LISTEN`, `SECOND $61`, two bytes). The writer goes into `$0300` with `M-W` and starts with `M-E`. The body
  follows in chunks: the first chunk is 252 bytes, which fills block 1; each later chunk is 254 bytes, the
  last one shorter, and a count of 0 ends the session. Last comes `CLOSE 1`, the DOS's own, which writes the
  last block, the entry and the BAM.
- **The writer** (`sv.s`, `v_wcl` to `v_wend`, 165 bytes in `$0300`):
  - Buffer 0 is marked used (`$024F` bit 0) for the session, so neither the OPEN nor the second write buffer
    lands there, and job 0 stays idle. `v_wfix` clears only bit 0 (the DOS's own bits have moved by then).
  - It sets `$82`/`$83` from SA 1's `lintab`.
  - For each chunk it receives the bytes straight into the channel's active buffer (`$DF93`, `($99,X)`), as
    `$CFF1` would. When the pointer wraps, it calls `$D1A3` with interrupts on.
  - So every block, its link, its BAM bit and its count are the DOS's own, and the result is the stock
    SAVE's, block for block (the same `$69` interleave).
- **Transfer.** The drive signals ready by pulling CLK low with DATA released. The C64 answers by pulling
  DATA low, the drive lets CLK go, and the C64 starts by pulling CLK low. Then come the bytes, bit 7 first:
  each bit's DATA (low means 1) is set together with a CLK edge (released, then low, in turn), and the drive
  reads DATA after it sees the edge.
  - The C64 is the strobe, so badlines and sprites only stretch the edges. Nothing on the C64 is timed except
    minimum gaps: edges at least 30 cycles apart and 60 between bytes, which is the drive loop's worst case.
  - ATN is never used, so other drives on the bus never wake.
  - The drive aborts to the DOS if ATN shows up while it waits.
- **Failure.** A DOS error inside `$D1A3` (72 disk full, a write or verify error, 26 if the tab moves
  mid-file) goes through `$C1C8` or `$E60A` to `$E645` and the DOS's idle loop, and never returns. The C64 sees
  no ready signal within about 5 s. Then:
  - It reads the error channel to its end, keeping the error and the last two numbers (track, sector).
  - The `M-E` that follows would reset the message to `00, OK` (`$C150` runs `$E6BC` for every command), so
    the C64 first writes the three to the writer (`M-W v_wer`), and `v_wfix` releases the bus, gives buffer
    0 back and raises the same error again (`$80`/`$81`, A, `JMP $E645`).
  - In the ROM's SAVE the error meets the DOS while SA 1's bytes arrive, so `$E645` frees the file's
    channel (`$D227`) with no entry and no BAM write: a `*` file of 0 blocks. Under our `M-E` the current SA
    is 15, which `$E645` leaves alone, so `v_wfix` sets `$84` to `$61` first. The C64's `CLOSE 1` then finds
    nothing open, as the ROM's does.
  - ST is `$83`, as after the stock KERNAL's SAVE (its later bytes and the CLOSE meet no listener). The
    JiffyDOS KERNAL's SAVE ends with `$03` there (both timeouts, no "device not present"); `sv.s` does not
    tell the KERNALs apart and gives `$83` under both. Either way ST is non-zero with both timeout bits.
  - `HookSaveFull`: the same C, error channel (72), directory, blocks free, what V finds and `bufuse` as
    the ROM's SAVE on a copy of the same disk, under the stock and the JiffyDOS ROMs; ST as above.
- **Names.** The hook's name gate is the LOAD's (no `:`, `,`, `$`, `@` or a lone `*`), which sent every
  `SAVE "@0:NAME"` to the original `ISAVE`. A SAVE now passes `:` and a leading `@`, `$` and `*` (the DOS's
  OPEN reads them as the ROM's SAVE would have it); a `,` (a type or a mode) still goes to the original, and
  `sv.s` still refuses `*` and `?` anywhere. `HookSaveCycle`: 24 SAVEs of random sizes over 6 names, 18 of
  them `@0:` replaces, each read back byte-exact by the ROM's LOAD, then the directory, blocks free and what V
  finds equal to the same sequence by the ROM's SAVE.
- **Write protect at the OPEN** (26) is a DOS error on OPEN: buffer 0 back, the original `ISAVE` answers
  (`HookSaveWP`: the same C, A, ST and 26 as the ROM's SAVE).
- **Speed.** Writer A goes no faster than the DOS's own block writes and interleave (it removes only the
  serial bus cost). DTB 1.1 in VICE (`tools/ci/run.sh dtb DTB_LOADER=.dtb/hook.prg`, the hook PRG from
  `tools/hw/dtbhw.py`'s `hook_prg()`, stock ROMs, tip f6be4f2): SAVE 98.8 s PAL, 98.6 s NTSC for 44,956
  bytes (455 and 456 B/s, 1.23x the ROM's SAVE), both verified by the harness; LOAD 7.7 s (5,838 B/s).
  That is 0.56 s a block, about 0.36 blocks a revolution: the ROM's own SAVE (370 B/s, 0.69 s a block)
  less its bus time. On the physical 1541 (`tools/hw/dtbhw.py`, tip 0e09cf2, JiffyDOS KERNAL, stock drive
  ROM, NTSC-50, fresh disk): SAVE 98.7 s (455 B/s; the same session's earlier no-hook run gave the ROM 340
  B/s, so 1.34x), the hook's LOAD read it back right (`bad_bytes` 0, 4,940 B/s). Writer A is the compatible base; the target (2.8-3.0 kB/s, about 2.3 blocks a
  revolution) needs Writer B, which writes the sectors itself, a track at a time.

## Writer B: where a block's time goes (2026-12-09)

Measured on tip 301f552 (`HookSaveBig`, VICE, stock ROMs, skew 11, the drive's clock; `HOOK_TRACE` on the
writer's entry points, a block from the middle of the file). A data block takes about 104 ms:

| Phase | Time | What |
| --- | --- | --- |
| Receive | 47 ms | 254 bytes from the C64 (`v_rx`): about 183 us a byte, most of it the handshake |
| Block change | 2.4 ms | `v_blk`: `$DF93`, the next block (`$F11E`), the link |
| Before the encode | 2.6 ms | `v_dir`'s checks, `v_pre`'s checksum |
| GCR encode | 22.4 ms | the ROM's `$F78F` (325 bytes, 69 of them at `$01BB`) |
| Header wait | 19-22 ms | `v_dir` until the block's own header: the skew's margin |
| Write | 8.7 ms | `v_wr`: gap, sync, 325 bytes, read mode |

Skew 11 is 11 sectors of about 9.5 ms (zone 1): receive, block change, encode and write add up to about
83 ms, and the rest is the wait. Without the 22 ms encode the same loop fits about 7 sectors (about 3.7
kB/s in the data phase); the receive is then the largest part. Each track change adds about 130 ms, and
the fixed costs (writer upload 1.17 s, OPEN about 1.45 s) are separate.

Choices for the encode, from these numbers:

- **The C64 sends GCR** (G-blocks): 325 bytes instead of 254 costs about 13 ms more receive to save 22 ms,
  and needs about 390 bytes on the C64 that the I/O block does not have.
- **The drive encodes during the receive**, each 4-byte group as it completes (the ROM's `$F6D0` or our
  own), so the encode hides in the handshake's idle time. The first group (the link, known only at the
  block change) and the last (the checksum) wait for `v_blk`; the link goes to variables, not the buffer
  (GCR output overwrites bytes 0 and 1 by then). The last block of the file, which the DOS's CLOSE writes,
  must stay plain: the C64 marks it.
- **A faster encoder before the write**: about 10 ms with tables, which the drive has no room for.

Checked (tip fc72f85, the same test): 205 drive cycles of plain delay after every fourth received byte
(a stand-in for `$F6D0`'s group) made write plus receive 15 ms longer (55.3 to 70.3 ms, median of 400
blocks). The receive is paced by the drive's own per-byte loop, not by the C64, so an encode inside it
is not free. (Corrected below: the C64 was the pacer then; the drive's ready was always there when polled,
with too little slack per byte to absorb a lump of 205 cycles.)

Which end paces the receive (tip 5b1fe4d, `HOOK_TRACE` on the C64's `v_sby`): 164 C64 cycles a byte at the
median, 182 on average (the raster guard's waits), and the drive's ready was always there when the C64
polled for it (entry to ready seen: 46 cycles, p10 = p90). So the C64's own path paced it: the prep, the
running XOR, the call and the guard.

The leaner C64 send (tip 98ae55a): the XOR of the count and the bytes is taken in the drive's block change
(after the count, before the drive's ready for the first byte; about 2.5 ms against its 3.4), the byte loop
runs inside `v_sby` (`v_s1` sends A alone through the same code), the guard is `(line + 1 - YSCROLL) & 6`
by one ADC, the start a self-modified LDA: about 118 cycles a byte when nothing waits. Measured (`HookSaveBig`,
same traces): 149 cycles a byte at the median, 168 on average, the receive 46.6 to 43.3 ms. The drive now
paces it: from its last read to its next ready it spends about 60 cycles (the busy store, `v_k`, `v_ck`,
`($99,X)` and its pointer, `v_wn`, the call), and the C64 then needs about 25 more to see the ready and
start. DTB PAL (VICE, stock ROMs, each with its verify): skew 8 861 B/s, 9 1,322 (961 before), 10 1,873,
11 1,873 (1,889 before, within DTB's spread). Skew 11 is bound by the rotation (the header wait grew by the
3 ms saved); skew 10's allocation has a 9-sector gap at each wrap (`$F11E`'s one fewer), which the block
still misses now and then. Next: the drive's per-byte path (the receive inline, a `(zp),Y` store, the XOR in
zero page), then the encode.

The drive's receive inline (tip a96b518): `v_rx` takes the bytes into `(v_p),Y` up to an end (`v_p` is GCR
scratch at `$52`, unused while receiving), `v_r1` one byte into `v_t`; from the last read to the next ready
is now about 37 cycles (60 before). The C64 is the pacer again: 117 to 118 cycles a byte at the median, 137
on average (the raster guard), the receive about 35 ms (43.3). The header wait grew by what was saved (the
encode and the wait together 53.8 ms). DTB PAL (VICE, stock ROMs, each with its verify): skew 7 906 B/s, 8
1,561, 9 and 10 2,007, 11 1,873. The default skew is now 10, a sector of margin over 9. Next: the encode
(22.4 ms through `$F78F`), which now decides the skew.

The whole file (tip a96b518, `HookSaveBig`, skew 11, `HOOK_TRACE` on the C64's `v_sl`; 433 blocks): 407 of
the block-to-block intervals are exactly 11 sectors, each track change 24 to 25 (234 ms against 105: the
seek and the first block's work push it past sector 0 of the new track, which costs about a revolution
under VICE, whose tracks are aligned; on a disk the 1541 formatted the alignment is arbitrary, so about half
a revolution on average). For DTB at skew 10 (177 blocks, 8 track changes) that is about 16.9 s of data
phase, about 1 s of track changes and 2.6 s fixed (upload 1.17 s, OPEN 1.45 s) of 22.4 s.

The skew rule at the wrap: `$F11E` adds the interleave to the sector and, when the sum passes the track's
last sector, takes the track's sector count off and one more (`$F173`), so the gap after a wrap is the skew
less one. That gap decides which skew works: at skew 8 it is 7 sectors (66.6 ms), less a sector's write
(9.5 ms), against about 62.4 ms of work, and the block misses. Levers, in order of size: the C64 encodes
(skew 8, about 12% on the data phase), a 2-byte transfer window (skew 7 with the encode, about 28%), the
first sector of a new track chosen from the first header seen after the seek (about half a revolution per
track change on a real disk), a wrap that keeps the full skew (about 7%, 22 drive bytes), and the upload
(with fast2's priming of the drive code).

The C64 encodes (tip 9e25373): `v_enc` at `$FF00` (248 bytes, in the hook) turns a full block into its GCR
groups 1 to 63 while the drive changes blocks (21.3 ms at most on the C64, checked against `gcr.encode` in
py65 by `SvEnc`); a count of 255 marks a GCR block. The C64 sends 253 bytes into the buffer's `$00-$FC` and
65 into `$01BF-$01FF`; the drive's `v_blk` makes group 0 (the link) by `$F6D0` and group 64 (the checksum) by
`$F7D9`, then writes. BENCH builds keep no fast SAVE (every SAVE goes to the ROM).

A bad block on the first track change (32 KB file, the last block on track 22): `$F11E` reads the BAM there
(18/0 into buffer 3), and that read's GCR overflow (from `$01BA` up) overwrote the received bytes at `$01BF`
before `v_blk` wrote them. Fix: a GCR block's next-block link is allocated before its bytes come. The first
block's in `v_m2` (a `JSR $F11E` the C64 patches in when the file is longer than 252 bytes, `BIT` otherwise),
each later block's at the end of `v_blk` when the next block is GCR. Retries do not re-run `v_blk`.

Measured (VICE, stock ROMs): `HookSave`, `HookSaveFull`, `HookSaveWP`, `HookSaveBig` OK (6 tests). DTB PAL,
each with its save and load verify: skew 7 1,690 B/s, 8 2,391, 9 2,161, 10 2,025 (best before: 2,007 at 9
and 10). Skew 8 now fits the wrap's 7-sector gap; skew 7 misses. The default skew should move to 8 (one
sector of margin is then gone: check on hardware and NTSC before it does). Next levers: the 2-byte window,
the first sector after a track change, the full skew at the wrap, the upload.

JiffyDOS drive ROM (tip 833f419 failed there): the checksum group went through `$F7D9`, a point inside the stock
ROM's `$F78F`; the JiffyDOS 1541-II ROM has other code at that address, so the first block got a bad checksum
(DTB's LOAD: 23 on 17/0). `$F6D0` and `$F78F` are the same entries in both ROMs (both call them from the same
places). `v_g64` (9 bytes, the stack page's last free ones, `$01B1-$01B9`) does `$F7D9`'s tail itself. DTB PAL
(VICE, each verified): JiffyDOS ROMs skew 8 2,512 B/s, 10 2,111; stock ROMs skew 8 2,391; NTSC stock skew 8 2,391,
9 2,182, 10 2,025. Not yet working with the JiffyDOS ROMs before and after this change: the hook's second fast
SAVE in a session (`HookSave.test_fast` falls back to the ROM on its 2-byte file).

The second fast SAVE under the JiffyDOS drive ROM fell back to the ROM's. The DOS takes an idle buffer from another
channel for a write channel's second buffer only when that buffer's job slot holds 0 or 1 (`$D339`); the 1541-II
ROM also takes `$0F` there (`$FF3B`), the original 1541 ROM and the JiffyDOS 1541-II ROM do not. The buffer in
question is drive 1's BAM buffer (`$AD`, channel 6's; drive 0's is `$B4`): the file search tries drive 1 too, a
1541 has none, the controller fails that BAM read with `$0F` (`$F2CD`) and the buffer stays `$AD`'s, idle and
never valid. So under JiffyDOS our write channel kept off it, the CLOSE read drive 0's BAM again into buffer 1,
the highest free one, and the next SAVE's gate (buffers 0 and 1 free) refused. With the BAM moved out of 0 and 1
by hand instead, an OPEN that needed a new directory sector (the 9th entry) got 70 NO CHANNEL and left the block
it had taken marked in the BAM (V found it). Holding 0 and 1 through the CLOSE was tried too and rejected: the BAM
came out wrong and the 72 error was lost. The fix is `v_m0` (16 bytes, by M-E before the gate's M-R, which it
replaces as the no-drive check): `$AD`'s buffer, when idle with no job pending, gets 1 in its job slot, so the DOS
takes it as the 1541-II ROM does. The buffers then end each SAVE as on that ROM (`$024F` `$F0`, `$AD` none, the BAM
in buffer 4) under the stock 1541-II, the original 1541 and the JiffyDOS ROMs. `HookSave.test_fast` prints the
buffers after each SAVE and the names per directory sector; its F507 is the 9th entry. Accepted gap (owner, 2026-12-10): the SAVE
path does not check that device 8 is a 1541 before its first M-E; a user with another drive there is taken to
know what they are getting into.

The blanked send, the full skew at the wrap, skew 6 (the gap pass's leads 2 and 3). Blanking during a SAVE is
the owner's, 2026-12-10 (`hm9` now turns the screen and the sprites off for a SAVE as for a LOAD; `hout` puts them
back). `v_sby` loses its raster guard and the next byte's loop end sits inside the last symbol: about 101 cycles a
byte by the listing, from 117 at the median and 137 on average. The drive's ready is still polled for every byte, so
neither clock is assumed. `v_nx` moves `$81` to the sector before the target and calls `$F11E` past its first
instruction (which sets `$80`/`$81`) with `$69` 1: both ROM families then keep the whole skew at the wrap. DTB (VICE,
true drive, each with its save and load verify):

| Skew | JiffyDOS ROMs | stock ROMs (original 1541) |
|---|---|---|
| 8 | 2,512 B/s | 2,391 |
| 7 | 2,725 | 2,526 |
| 6 (the default now) | 3,058 (14.7 s) | 2,845 (15.8 s) |

PAL; at skew 6 NTSC is the same to DTB's 0.1 s: the save is bound by the rotation. A block takes 6 of a 21-sector
track's sectors, so 3.5 blocks a revolution. Margin, by a delay added before each block's bytes (a lab
build): 2.1 ms a block still fits under both ROMs; 3.1 ms misses under the stock ROMs (2,676 B/s). A miss costs a
revolution, not a bad block. Not run on a real drive. LOAD of a file saved at skew 6: 5,620 and 5,550 B/s.
The file's layout changes for plain loaders too, at no cost: 24 KB saved by the hook and by the ROM, each by the ROM's
own LOAD (`HookSaveLoad`): JiffyDOS 7.9 s against 8.1, stock 64.7 to 65.3 s against 65.3. Review, accepted: a C64 that dies
in mid-save (no bus reset) followed by a DOS error can leave `$69` 1 until the drive is reset; ROM SAVEs are then slow,
not wrong.

The job loop run at once in place of `v_dir` (the gap pass's lead 4): job 0 `$E0`, then `sei; jsr $f2b0; cli; jsr $d599`,
the same entries in the 1541, 1541-II and JiffyDOS ROMs.

The head stepped early (lead 6). When a GCR block follows, the next block is one track away and its zone is the same,
`v_blk` does the DOS's two half steps itself (`$4A`, `$FA2E` twice, 3.8 ms apart) and sets `$22`; the head settles
while that block comes over the bus (33 ms). Shrydar's timing; LOAD's `pst` steps the same drive at 3.4 ms. Left to the
job loop, a track change cost 319 ms on the physical 1541; it now costs 111 to 115 ms, which is the wait for the
sector. Not before a plain last block: nothing settles the head there (found in review).

The writer by its own receiver (lead 5). Only the first 160 bytes go by M-W; `v_mu` then takes the rest by `v_rx`,
checks an XOR byte and lets both lines go. A byte lost leaves the drive waiting with the lines the same, so the C64 keeps its
own record (`sv_e0`) and any loss is the ROM's SAVE, as a wrong XOR is (`HookSaveUp`, all three drive ROMs; without the
record it hangs).

| DTB SAVE | B/s |
|---|---|
| VICE, PAL and NTSC, JiffyDOS ROMs | 3,100 (14.5 s) |
| VICE, PAL and NTSC, stock ROMs | 2,997 (15.0 s) |
| physical 1541, JiffyDOS KERNAL, NTSC-50 | 3,079, 3,079, 3,038 |
| physical 1541, JiffyDOS KERNAL, PAL | 3,038, 3,079 |
| physical 1541, stock KERNAL, NTSC-50 | 3,122 (14.4 s) |

On the physical 1541 a block takes 56.5 ms, 3.54 blocks a revolution, in both System Modes. `tools/hw/saverep.py`, run
twice: four files of 149 random blocks each, tracks 17 down to 1 and then 19 up, read back byte-exact. Limits: one drive, so 3.8 ms
between half steps is not shown for other mechanisms. One early run ended in "66, illegal track or sector" after a
format; it has not come back in any run since `dtbhw` checks the format first, and its cause is not proven.
