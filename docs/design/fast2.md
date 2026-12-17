# `fast` v2: a resident drive server on our own GCR (proposal, 2026-11-26)

Rename (2026-12-16, LP4): the module this document calls `fast2.km` (`src/mod/fast2.s`) is now `1581.km` (`src/mod/1581.s`, `/lib/km/1581`, `mod ls` name `1581`). The text below keeps the old name.

Split (2026-12-15): the loader lab this document describes (`experiments/gcr/`, `tools/gcr.py` and its tests, the `tools/hw/` loader scripts, DTB) moved to the loader's own repository with its history. Those paths below are not in this tree. The document stays here as the design record behind `1581.km`.

Status: a proposal to argue over, not a decision. It rests on the lab pieces in `experiments/gcr/` (`fast-io.md` 18.19 and 18.20 until the pre-land move) and on the measurements of `fast` v1 (18.5 to 18.11, 18.17). Nothing here is built beyond those pieces.

## What v1 is bound by

- **A revolution per block, or near it.** v1 asks the DOS job queue for one sector per `M-E`. By the time the next request arrives the next sector has passed (18.6), and the queue cannot chain jobs (18.8). Hardware: 113 to 115 ms a block (18.17).
- **The host chain, about 100 ms a block:** `M-E` command 24 ms, transfer 57 ms (per-byte handshake through `iec_in_byte`), the kernel's own work.
- **Raw capture costs room and host time.** The two-sector pass (18.11) captured raw GCR (325 bytes a sector) and decoded on the host (26 ms). The drive's 2 KB held two raw sectors and the code, and no write path.

## What the lab now has

| piece | what it does | cost | evidence |
|---|---|---|---|
| `seek.s` | steps the head, sets the density | 10 ms a half-step | VICE, tracks 1 to 41 |
| `wr2.s` + `gen.s` | writes a sector, GCR encoded on the fly | 6 pages of tables (built on the drive, 20 ms, from 16 B) + 1 page of code; the frame comes from the stack page | VICE, every zone, tracks 1 to 41 |
| `rd.s` + `gen_rd.s` | reads a sector, GCR decoded on the fly into the stack page | 1,167 B of tables (built on the drive, 20 ms, from 211 B) + 1 page of code | VICE: 22 reads byte-exact, DOS-format and our own; model: disk speed 0.85 to 1.20 |

The decoder's output is the data byte with both nibbles permuted (`rd_perm`). **Undoing it costs nothing on the wire:** v1's sender already looks each nibble up in a 16-byte table (`d_stab`, `src/mod/fast.s`) to get its bit pairs. Two such tables, one indexed through `RD_TAU`⁻¹ and one through `RD_SIG`⁻¹, send the true byte. Cost: 16 bytes. The host is unchanged.

## The proposal

**The drive code stays resident and owns the drive.** It does not return to the DOS between requests. It runs its own command loop on the bus protocol `fast` already speaks, and it seeks, reads and writes without the DOS. It gives the drive back by a reset (the DOS reinitialises; the BAM is c64fs's business, not the DOS's).

**Two modes, one in memory at a time.** The owner's suspicion is right, and by arithmetic:
- The decoder's tables are 4.6 pages.
- The encoder's are 6 pages (zero page and `$0200`-`$06FF`).
- Code and the stack page bring the total past the 1541's 8 pages.

So the drive is in read mode or write mode:

| mode | `$00` | `$01` | `$02` | `$03`-`$07` |
|---|---|---|---|---|
| read | server state, command, sector map | output of `rd` (one sector) | `rd` + server | decode tables, 113 B spare |
| write | `TA` | frame ring | `U4` | `P Q L6 TH` + `wr2` |

The switch is a re-upload of the other mode's code and generator, plus 20 ms on the drive. The seeds are 16 B for write and 211 B for read; the code is about a page; the host keeps the images. That is a few ms on the wire. Because the switch is expensive next to a block, writes should come in batches. That is the write-coalesce and elevator question (the owner: "core kernel change or at least a very fat `fast` v2 module"). **This proposal does not depend on answering it.** Without a batch, each write pays the switch twice, about 50 ms, which is still under v1's block.

**Reading a run of sectors.** The host asks for a list (track, sectors), not one sector. The drive takes each sector as its header comes round, decodes it in the pass, and sends it. The decode is done when the block ends, so sending starts at once.

The sector order is the key number. Sending a block takes T; the next sector the drive can catch is the first one whose header arrives after T. With a sector every 9.5 ms (21 sectors, zone 3) to 11.1 ms (17 sectors, zone 0):
- T ≤ one sector: interleave 2, about 20 ms a block, a whole track in 2 revolutions.
- T ≈ 26 ms (v1's protocol driven by a tight block loop on the host: about 100 cycles a byte, the badline guard included): interleave 4, about 40 ms a block.
- Today: 113 ms.

The host need not know the interleave. It asks for the set, and the drive serves whatever header comes next that is in the set; c64fs's block numbers are the host's business. Where the host needs them in order, it can receive them out of order into its buffers.

**One sector at a time is the limit in read mode.** One stack page of output, and the drive cannot read while it sends (both are cycle-exact). Zero page could hold a second sector (`sta zp,x` costs 1 cycle a byte more than `pha`, and `rd` has 29 cycles of slack a group), which would let two adjacent sectors be read in one pass, then both sent. Worth it only if T is long; measure first.

## Step 1 measured: the sender (2026-11-26)

`snd.s` (drive) and `rx64.s` (C64) carry `rd`'s stack page to the C64 in v1's byte protocol: 255 bytes by `PLA`, then d255, then the checksum. The drive does no table work. It sends the bit pairs of b, b>>3, b>>4 and b<<1 with `SAX`. One 256-byte table on the C64 (`gen_tabs.snd_u`) undoes three things in one lookup: the bit order, the inversion and `rd`'s permutation. The lookup and its store fit in the 12 cycles between go and the first read, which `jif_rx` spends in a JSR. VICE, `test_gcr_write.Snd`, byte-exact, checksum right:

| C64 screen | C64 cycles for 257 bytes | ms (PAL) | cycles a byte |
|---|---|---|---|
| on (`jif_safe` raster guard) | 43,256 | 43.9 | 168 |
| blanked (no bad lines, no guard) | 29,385 | 29.8 | 114 |

Where the time goes:
- **Blanked: the drive and the host are close.** After busy (cycle 49) the drive spends about 46 cycles before it signals ready: the loop, `PLA` and the shifts. With the handshake latency, that is about 110 a byte. The host's own loop, go to the next go with ready already there, counts to 105 (hater, 2026-11-26; an earlier count here said 93). So shrinking the drive alone gains at most about 9 cycles a byte.
- **Screen on: the guard costs about 54 cycles a byte.** It waits whenever a bad line is under 3 lines away, which is 3/8 of the time, and the check itself runs every byte.
- **The floor of a per-byte handshake** is about 90 to 100 cycles: four pairs about 10.5 cycles apart (the drive's 7-cycle poll for go sets the spacing), the store, status and busy, and the two edges. That is about 25 ms a block: interleave 3 to 4, about 35 ms a block.
- **Faster means no handshake per byte.** One option: the host clocks each pair on ATN, which is badline-proof and needs no guard: 72 to 75 cycles a byte with the screen on in Krill's loader (see "Krill's shape" below; an earlier estimate here said 60). Caveat: every other drive on the bus pulls DATA in hardware when ATN falls, and the owner's bus has several; Krill silences them. Clocking on CLK with one bit on DATA works on a shared bus, but is no faster than today blanked.

By the arithmetic above (T is 29.8 to 43.9 ms plus the end of the decode), the server loop should give about 40 to 55 ms a block across a track, against v1's 113. Step 2 measures it.

## Step 2 measured: the server loop (2026-11-26)

`srv.s` (drive) and `rxs.s` (C64). The host asks for every sector of the track. The drive takes each wanted sector as its header comes round and decodes it in the pass, then sends the sector number, the block and the checksum: 258 bytes in snd's protocol. The header's sector and track are decoded with `rd`'s own tables and compared in permuted form, so the server needs no tables of its own. In read mode the code is the $0200 page plus 159 bytes of zero page. `rd`'s loop, snd's window and the host's window are shared include files (`rdloop.inc`, `sndwin.inc`, `rxwin.inc`). VICE, `test_gcr_write.Srv`: every block byte-exact, checksum right:

| track (sectors) | screen on: ms a block | revolutions a track | blanked: ms a block | revolutions |
|---|---|---|---|---|
| 1 (21) | 58.1 | 6.08 | 48.1 | 5.03 |
| 18 (19) | 63.2 | 5.97 | 42.1 | 4.01 |
| 25 (18) | 55.6 | 5.01 | 45.1 | 4.08 |
| 31 (17) | 58.7 | 4.98 | 47.1 | 3.98 |

Track 18 is weak evidence of the decode: 17 of its 19 blocks in the test image are zeros (hater, 2026-11-26). The test now uses track 19 (19 distinct blocks) for zone 2.

v1 is 113 to 115 ms a block on hardware, so the screen-on figure is about 2×, with one request a track instead of an `M-E` a block. The first block takes 43 to 58 ms: the wait for a wanted header, the read and the send. The steady rate is the send time rounded up to whole sectors. That leaves T as the only lever, and every sector it gains under one sector time saves a sector a block:
- **Two bytes a handshake.** Done, below: one revolution a track saved in every zone.
- **A shorter guard.** With a window that ends at most 2 lines after the raster read, `cmp #2` is enough. That makes the wait probability 2/8 rather than 3/8, worth about 15 to 20 cycles a byte with the screen on. It needs a cycle check against the bad line's start, cycle 12 to 15 of the line.
- **The drive's preparation.** At most about 9 cycles a byte (blanked), because the host's loop is 105.
- **Out of reach with a handshake per byte or two:** interleave 2 (T under one sector, about 37 cycles a byte). That takes a host-clocked or block-synchronous protocol, with the multi-drive caveat above.

## Step 2b: two bytes a handshake (2026-11-26)

**The margin model** (lab script, not in the repo; the numbers are what matters). The drive sees go in a 7-cycle poll, so each drive write lands L to L+7 drive cycles after the host's go, where L, the go-detect latency, is unknown. A drive cycle is 1/0.985 of a PAL C64 cycle (1/1.023 NTSC). For each pair, take the read's distance from the earliest moment the pair can be late on the wire and from the latest moment the next pair can be early. The worst of these over all pairs is the window's margin. L's floor is fitted so that v1's proven window (drive 6, 17, 27, 38, busy 49; host 16, 26, 37, 48) sits centred. That gives v1 a worst margin of 1.27 cycles at PAL. A new window has to match it.

**The window.** Two bytes go out between one go and one busy. The drive no longer precomputes shifts. It sends each byte with `SAX` while shifting it inside the window: b (b1, b3), `lsr`×4 to b>>4 (b5, b7), `asl` to b>>3 (b4, b6), then `lda zb; asl` to b<<1 (b0, b2). Its preparation is two `PLA`s. The table is `gen_tabs.SND_K2`.
- **Drive** (`sndwin2.inc`): writes at 6, 18, 28, 39 | 49, 61, 72, 83, busy at 94.
- **Host** (`rxwin2.inc`): reads at 17, 27, 38, 48 | 59, 70, 81, 92, busy at 108. Both stores are `abs,Y`: the previous handshake's second byte in the 13 cycles after go, this one's first byte after busy.

The model gives 1.29 at PAL. Busy at 92 tops out at 1.04, so 94 is the shortest window that keeps v1's margin.

**Results.** `srv.s` built with `PAIRS`, the C64 side `rxs2.s`. VICE, `test_gcr_write.Srv2` against `Srv` (one byte), same tracks, same tip. Every block byte-exact, checksum right. Each cell is ms a block / revolutions a track:

| track (sectors) | 1 byte, screen on | 2 bytes, screen on | 1 byte, blanked | 2 bytes, blanked |
|---|---|---|---|---|
| 1 (21) | 58.1 / 6.12 | **47.7 / 4.99** | 48.0 / 5.03 | **38.1 / 4.00** |
| 19 (19) | 64.4 / 6.08 | **53.3 / 5.04** | 42.1 / 4.03 | **31.4 / 2.99** |
| 25 (18) | 55.6 / 5.03 | **45.1 / 4.08** | 45.1 / 4.08 | **34.7 / 3.11** |
| 31 (17) | 58.9 / 5.01 | **47.0 / 3.99** | 46.9 / 4.01 | **35.3 / 2.99** |

Every cell drops by exactly one revolution a track, about 20% faster. Against v1's 113 ms a block on hardware, that is 2.1 to 2.5× with the screen on and 3.0 to 3.6× blanked.

**Caveats.**
- **NTSC needs its own host window.** At NTSC the drift between the clocks over 92 cycles is 3.5 cycles more than at PAL. The PAL reads model at −1.17, which is broken. The best NTSC reads for the same drive window are 18, then gaps 10, 11, 11, 12, 11, 11, 12, modelled at 1.24. So the module carries two host windows (about 70 bytes each) and picks one at install. VICE has only run PAL. The same model puts v1's own one-byte window at 0.33 on NTSC. That is a v1 finding, unmeasured; fast-io.md's margin sweep was never done.
- **CLK rise.** The drive releases ready 12 cycles before its first go poll, as v1's `d_send` does. With 4, a slow CLK edge on a loaded bus reads as go (hater, 2026-11-26). VICE's bus is instant, so only hardware tests this. The 1-byte `sndwin.inc` has the same fix now. It costs 0.3 ms a block blanked (`Snd`: 115.3 cycles a byte, was 114) and nothing with the screen on.
- **The raster guard** (`cmp #3`) covers the 108 cycles: from the `$d012` read, a bad line 3 lines away is at least 138 cycles off. The shorter guard (`cmp #2`) no longer fits.
- **Sprites.** The lab receivers do not check `$d015`; `jif_first` does (`src/kernel/iec.s`). The module must too.

**What is left on T.** Blanked, zone 1 is at 4 revolutions. To reach 3 it needs the send under about 1.9 sector times (18 ms, about 70 cycles a byte, from about 77 now). The host loop is now the critical path: its window is 108 cycles, plus the store, the loop and the ready poll. Three bytes a handshake model the same way, at a third of the round trip each, and would get there. Screen on, the guard's wait is what remains, about 3/8 of handshakes.

## Screen on is the target (owner, 2026-11-26)

Blanking is close to undesirable. An interactive process cannot keep a background process from doing I/O, so blanking during I/O shows the user blank screens at random. Making it opt-in, or agreed between processes, costs more bytes than it is worth. Blanking stays for long kernel events only, such as module loads. From here on, the screen-on figures are the ones that count; the blanked columns above are secondary. The owner's pointer: Krill's loader reaches the low 70s cycles a byte with the screen on, so study its shape.

## Krill's shape (v194 source read, 2026-11-26)

Read from the v194 tree (`docs/Protocol.txt`, `src/hal/hal-c64-c128.inc` `RECEIVE`, `src/drives/drivecode1541.s` `sendloop`, `src/install.s` silencer). It is studied here, not copied; if code is taken, the credit is "Loader by Krill" (BSD-style, fast-io.md).

**The host clocks every bit pair on ATN.** Each pair is a handshake of its own:
1. The host flips ATN (a `DDRA` store).
2. The drive's loop (`bit VIA1_PRB; bpl *-3; sta VIA1_PRB`) puts the next pair on CLK and DATA within 14 drive cycles.
3. The host reads at least 10 cycles after its flip, then flips again.

That is 18 host cycles a pair, four pairs a byte: 72, plus a `jmp` for 75 a byte. The drive side is 69. There is no window: the data stays on the bus until the next edge. A bad line, sprite DMA or an interrupt between an edge and the read only delays the read. So it needs **no raster guard, no sprite check and no NTSC window** (the NTSC build only shifts one read by a cycle with an indexed address).

Other details:
- The drive's `ATNA` bit rides along in each port write, mirroring ATN, so the drive's own ATN acknowledge never pulls DATA.
- The block-ready signal leaves DATA released as a presence bit: one port read tells ready, present and absent apart.

**The price is ATN, and Krill pays it by silencing every other drive.** Every stock device acknowledges ATN by pulling DATA, in hardware on the 1541 (ATN XOR `ATNA`). So at install, Krill finds each other device on the bus and uploads a silencer by `M-W`/`M-E`:
- The silencer takes over the drive: interrupts off, VIA1 reconfigured.
- It mirrors ATN onto `ATNA` in a tight loop. It dispatches through `jmp ($1800)`, using the port value itself as the vector's low byte.
- A VIA2 timer watchdog fires once ATN has been idle for about 65 ms. It runs a job that does `jmp ($fffc)`: **the passive drive is reset.** It loses its open channels and its DOS state.

fast-io.md's "tolerates other drives on the bus" (section 12) is therefore half true. Krill tolerates their presence, not their state. A device that cannot be silenced breaks the protocol: anything not 1541-family, such as a printer, SD2IEC, or a drive whose ROM the silencer does not know.

**What that means for us.**
- **Speed.** At 75 cycles a byte, a 258-byte send is about 19.6 ms, screen on. That is about 2 sector times: interleave 3 in zone 3 (3 revolutions a track, about 29 ms a block) and interleave 2 to 3 in zone 0. That is about our blanked column above or better, but with the screen on and sprites allowed. For comparison:
  - Our two-byte window costs about 73 cycles a byte blanked and about 100 with the screen on (an estimate: the guard waits on 3/8 of handshakes, now spread over two bytes).
  - Measured screen on, it is 4 to 5 revolutions a track.
  - The ATN shape would save one to two revolutions a track over our best screen-on figure. No CLK/DATA window can get there with the screen on, because the guard is the cost.
- **The multi-drive price is real for an OS.** A loader in a demo can reset the other drives. Breadbin cannot reset drive 9 under an open file. Our own silencer would have to return to the DOS intact: `M-E` runs it in the DOS's command context, so it can restore VIA1, clear the ATN flag the edges left in the interrupt flag register, and `RTS`, rather than reset. It would also need an exit signal the kernel controls (not only a timeout), so the kernel can talk to drive 9 right after a burst from drive 8.
- **Probing decides the link.** The ATN link is used only if every other device on the bus is a silenceable 1541-family drive. That is a probe per bus change, not per transfer. Otherwise fall back to the CLK/DATA two-byte window, which is safe on any bus but needs the guard. Two host receive loops cost about 70 bytes.
- **The active drive resets anyway.** v2 gives its drive back by a reset (the proposal above), so only the passive drives need the gentle exit.

**Proposed path.**
1. Lab, one drive on VICE: an ATN-clocked `srv` send and a Krill-shaped host loop. Measure ms a block and revolutions a track with the screen on, and again with all 8 sprites on. Expected: 3 revolutions a track or better in every zone. **Built and measured (below); the expectation is not met: 3 to 4 revolutions, one better than CLK/DATA everywhere. About 70 cycles a byte should reach 3 in zones 1 and 2.**
2. Our own silencer that returns to the DOS. Lab test: drive 9 holds a file open for write across a fast burst on drive 8, then the file is closed and verified. **Built and passed in VICE (below).**
3. The bus probe and the fallback rule. **Decided (2026-11-27, under the owner's delegation; the owner allowed silencing):**
   - At install, and again after repeated checksum failures, the host scans devices 4 to 30 with `LISTEN`/`UNLISTEN` and identifies each present device by `M-R`, as Krill's installer does: `$E5C6` reads `'4'` on the 1541 family (`'7'` on a 1570/71), `$A6E9` reads `'8'` on a 1581.
   - The ATN link is used only if every other present device has a silencer that returns to the DOS. Otherwise (a printer, an SD2IEC, anything unknown) the CLK/DATA two-byte window. Silencers: `sil.s` for the 1541 family, and a 1581 one to build.
   - The 1581 silencer is simpler than `sil.s`: its ATN acknowledge is an enable bit (CIA `$4001` bit 4), not an XOR, so with that bit clear and interrupts off the drive stays off the bus. It only has to wait for the same exit signal, then restore `$4001`, clear the ATN flag and `RTS`.
   - **Hardware (`busscan.s`, `margin.py --scan`, "All Connected"):** device 8, the physical JiffyDOS 1541: `$E5C6` `$34`, `$A6E9` `$80`. Device 9, the Ultimate's drive A: `$34`, `$80`. Device 10, the FNX-1591: `$FF`, `$38`. The signatures tell all three apart. The owner's FNX-1591 is on the bus all the time, so without the 1581 silencer this machine would never get the ATN link. The FNX-1591 is a faithful 1581 running a pure JiffyDOS ROM (owner): it is treated as a 1581 everywhere.
   - **`sil81.s` (61 bytes at first, 93 after the start fixes below), built.** It uses the same `#` buffer upload, `M-E`, start handshake and exit signal as `sil.s`, so the host side is shared. Its port B layout is the 1541's (DATA in 0, out 1, CLK in 2, out 3, ATNA enable 4, ATN 7); jobs are at `$02`-`$0A`, and the DOS's IRQ turns the CIA's FLAG (ATN) edge into a pending-ATN bit in its RAM.
     - The silencer: wait for the jobs, `sei`, ATNA enable off, then sample port B every 15 cycles (7.5 µs at 2 MHz).
     - The exit: `DH` x 256 samples in a row with CLK and DATA held and ATN released (`DH` 14 since 02928c4: 26.9 ms, inside `sil.s`'s (K-1) T' to K T' at its defaults, 25.4 to 33.9 ms; it was 13). Then read the ICR, which drops the burst's FLAG edges and at most one controller tick, put port B back, and `RTS`.
     - Protocol rule, as for `sil.s`: no hold of both lines with ATN released lasts 25.4 ms, the exit signal lasts more than 42 ms (K T' + T of `sil.s`), and no ATN during the exit signal.
   - **VICE (`Sil81`, drive 9 a 1581, on c1c5a3b):**
     - Control, the 1581 left in its DOS: every block arrives wrong (19 of 19).
     - Silenced: byte-exact on tracks 19 and 31, screen on and with 8 sprites, 3.03-4.06 revolutions a track. Drive 9 is in `sil81` after the bursts and after a 14 ms hold, and back in the DOS idle loop after a 38 ms exit signal.
     - The open write file is finished and reads back whole, and the error channel says `00`.
   - **Hardware (`margin.py --sil81 10 --gaps 15`, on 8bf1a62, NTSC-50 clock (PAL timing), physical JiffyDOS 1541 as device 8, external bus):**
     - Two runs, 0 bad samples of 16,384 each.
     - After the exit signal the FNX-1591's error channel says `00, OK,00,00`, and the `#` channel opened before the silence still reads. A reset drive would answer `73` and would have lost the channel.
     - Control, the FNX-1591 left in its DOS: 5,310 bad of 16,384 (4,085 on assert, 1,225 on release).
     - Config restored after each run.
   - **Review (hater gate on the step 3 code) and what was done (02928c4):**
     - Both silencers now wait for CLK released before they hold DATA ("up"): a level another drive left, such as a busy server, is no answer. Each wait times out (about 0.85 s on `sil.s`, 0.43 s on `sil81.s`), and the drive goes back to its DOS unsilenced. Both are position independent, with inline loops.
     - The host side is one routine, `hstart.inc` (`h9.s`, `mprobe.s`): DATA released first (the DOS let go), then up confirmed in 4 samples 21 or 22 cycles apart, so the 13-cycle DATA glitch of an already silenced 1541 is never taken for up; then CLK held, DATA released, CLK released. Multi-second timeouts, carry set on failure.
     - `busscan.s` sends `M-R` only to devices 8 to 30 and keeps the STATUS of each device's reads: a read with more than EOI set identifies nothing (`margin.py --scan` names the kind: 1541, 1581 or other).
   - **Two passive drives on one bus (VICE, `SilMix`, on 551434b plus the h9 changes, 8c4e85a):** drive 10 a 1581 under `sil81`, then drive 9 a 1541 under `sil.s`, both silent across the bursts from drive 8 (tracks 19 and 31, screen on and with sprites), both kept by a 15 ms hold, both given back by one 63 ms exit signal. Both write files finish and read back whole (500 bytes), both error channels `00`. Near the edge (7f07bf3, the hater's case): a 22-unit hold (about 23.4 ms, under both bounds, 25.5 ms for `sil.s` and 26.9 ms for `sil81`) leaves both drives in their silencers, and the exit signal still gives both back. `Sil` (22 units) and `Sil81` (23 units) pass the same way.
   - **The install order is a rule.** The first `SilMix` run silenced the 1541 first: the 1581's install then failed at its `M-W`. `sil.s` pulls DATA for 13 cycles once a quiet period, and ordinary IEC reads DATA as a level, so **no ordinary IEC to any drive while a `sil.s` is silenced**. Silencers without that glitch (`sil81`) go first, `sil.s` last. Under `sil81` only ordinary IEC with short holds is allowed: commands the C64 sends, and bytes the drive answers from RAM (the error channel, a buffer number). A talker waiting for the disk holds CLK while the C64's acknowledge holds DATA, ATN released: that is `sil81`'s exit signal once it lasts 26.9 ms, so no file reads or writes to any drive while a `sil81` is silenced either (hater, 2026-11-27). With two or more passive 1541s only one can be last: the fallback is the CLK/DATA window. (Not built, for later: one `M-E` heard by all the 1541s at once, which needs the same buffer number on each.)
   - **Hardware, mixed (`margin.py --sil81 10 --sil41 9`, All Connected; on 2d9a73b and 1ab758d):** the physical 1541 (device 8) active, the FNX-1591 under `sil81` and the Ultimate's drive A (device 9) under `sil.s`. Both drives are always given back: error channels `00`, and an 8-byte marker in a second open `#` channel of the FNX-1591 reads back whole after `B-P`. The probe, though, was not clean: runs fell into modes of 0, 16 (one sample a pattern pass, at the same place in every pass, a different place each run) or thousands of bad samples, at any G from 15 to 23, plus the odd run stopped at step 3 (res 3: the `M-E` or the start handshake) or at step 5 (res 5: the error channel after the probe). The same happened the other way round (drive A active, the physical 1541 under `sil.s`).
   - **The cause was the probe breaking the install-order rule,** not the silencers, the drives or the bus. `mprobe` installed the silencers first and then uploaded `mping` and the pattern by `M-W` to the active drive: about 40 commands of ordinary IEC with a `sil.s` silenced. A pattern byte bent in the upload gives the same wrong sample in every pass (the 16s); a bent piece of code gives thousands; a bent command stops the run. Every failing setup had a `sil.s` live during the upload, every clean one had none (drive A off the bus or disabled, or `sil81` alone). Before the reorder 33 of 56 such runs failed (the logs of 2d9a73b and 1ab758d, G = 15 to 23); with the upload moved ahead of the silencers (only `M-E` after them), 0 bad in 16 of 16 runs: 4 each at G = 15 and 23 in both setups above (6411c1d).
     - **The same again from a cold start** (owner, 2026-11-27: the Ultimate, the 1541 and the FNX-1591 powered off and on): 0 bad in 16 of 16, both error channels `00` and the marker whole in every run. Before the power cycle `run_prg` of a trivial program took about 10.4 s, so the machine had not been at a known baseline; afterwards 1.8 s, and 2.4 s after the 32 runs. One run in between was lost to a REST `readmem` that did not answer within 60 s (the `res` poll after the 25 s sleep); REST answered at once afterwards and the rerun was clean.
     - **Shown directly (9e17a5e):** after the run the C64 reads the active drive's $0500-$06FF back by `M-R` (the silencers gone) and `margin.py` compares it with what was sent. Config A at G = 15, 8 runs each. The old order (`--late`): 3 of 8 uploads came back bent. The 32-bad run had pattern byte 45 bent ($61 read $E3), and its bad samples sat at flips 180 and 181, byte 45's. The 7,536-bad run had mping's code byte $052B bent ($4A read $CA), with the same where-signature as before. The third bent byte was in the unused padding after mping, and that run was clean. The current order: 0 bent bytes in 8 of 8, 0 bad. Every run found the C64 done at its first poll, so no `readmem` halted it during IEC.
     - An earlier reading of the same data blamed drive A's clock on the joined bus (1ab758d). A shifted-pattern check had already ruled out a drive running ahead or behind (the 7,536-bad run matches best unshifted); the reorder settles it.
     - Still true of drive A alone ("C64U <-> Internal"): 0 bad at G = 14 to 19, about 1,050 at G = 13, the same flips in every pass. Its edge is a G below the physical 1541's, well inside the accepted gap of 15.
     - The earlier `sil81`-only rerun (about 6,800 bad) had drive A on the bus, active and unsilenced, answering the flips too; it was not a regression.
   - **For the module:**
     - Upload the active drive's server before silencing anyone.
     - The server's `M-E` is still ordinary IEC under a silenced `sil.s`. `sil.s` restarts its timer on every ATN release edge, so a glitch lands only in a data phase longer than T (8.2 ms) after the last one. The 5 bytes of an `M-E` are well inside that, about 40 bytes of `M-W` are not, which fits where the bent bytes were. Not measured; the res 3 stops before the reorder are as likely a bent mping (no start handshake) as a bent `M-E`. Safer still: start the server before the silencers and have it wait for a signal no silencer start resembles.
     - Every way out of a session must send the exit signal before any ordinary IEC: an error, RUN/STOP-RESTORE, a module unload. Once silenced, neither silencer has a timeout, and ordinary IEC under a live `sil.s` bends bytes, so an error path that skips the exit signal corrupts the next write. Alternative: a dead-man timeout in the silencers. The lab's `mprobe` now sends it on every failure (9e17a5e; no failure has happened since to show it).
     - Not shown on hardware: that `sil.s` leaves the 1541's open channels intact. The only check there is its error channel (`00`); the `#`-channel marker is read back on the 1581 only. On VICE, `SilMix` writes and reads back whole files through it.

## Path step 1 measured: the ATN link on one drive (2026-11-26)

`srv.s` built with `ATNL`, C64 side `rxs3.s`, test `test_gcr_write.Srv3`. Written from the protocol description above, not from Krill's code.

**Polarity.** ATN is flipped through `DDRA` with `PRA` bit 3 at 0, as Krill's HAL does:
- `$3F`: bit 3 is an output driving 0, so ATN is released.
- `$37`: bit 3 is an input, and the pull-up asserts ATN.

`PRA` never changes during a block; only `DDRA` does.

**Drive.** Each flip gets one port write. A byte is four of them: (b1, b3) with `ATNA` while ATN is asserted, (b5, b7) released, (b0, b2) asserted, (b4, b6) released (`gen_tabs.SND_KA`). A pair's preparation is 6 or 8 cycles. The loop sends two bytes an iteration (`PLA`, `TAX`, `ORA #$10`, shifts), with `DEY`/`BNE` after the second.

The sector byte enters the loop inline. A `JSR` at that point pushes its return address over d255 (`$0100`) and d0 (`$01FF`): the first run had exactly those two bytes and the checksum wrong. After the loop, `PLA` takes d255; then a `JSR` sends d255 and another sends the checksum. Busy (CLK held) follows on the host's ack flip; `ATNA` is cleared when the host releases ATN.

**Host.** Each read comes at least 14 cycles after its flip. The gap into each flip is at least the drive's preparation plus 10: 18 inside a byte, 21 into the second pair, 23 into the first byte of a loop pair, 28 into d255, 30 into the checksum (`lda ck` is absolute: the drive's preparation is 20).
- The bits that are not data (VIC bank, TXD, ATN's own pin, which reads 1 while it is an input) fold into one constant, `iob`. The table is relocated once by it (`U2[w ^ iob] = U[w]`).
- 155 cycles per two bytes (77.5 a byte) without bad lines, about 20.3 ms for 258 bytes.
- No raster guard and no sprite check.

**Results.** VICE, the same tracks as `Srv2`, on f9a1a48 (361 s). Every block is byte-exact with the checksum right, in all three modes. Each cell is ms a block / revolutions a track:

| track (sectors) | CLK/DATA 2 bytes, screen on (`Srv2`) | ATN, screen on | ATN, on + 8 sprites | ATN, blanked |
|---|---|---|---|---|
| 1 (21) | 47.7 / 4.99 | **38.6 / 4.00** | 38.1 / 4.00 | 37.0 / 3.86 |
| 19 (19) | 53.3 / 5.04 | **43.3 / 4.06** | 42.0 / 3.96 | 31.6 / 2.99 |
| 25 (18) | 45.1 / 4.08 | **34.6 / 3.13** | 44.5 / 3.95 | 34.6 / 3.14 |
| 31 (17) | 47.0 / 3.99 | **35.2 / 2.99** | 35.3 / 3.02 | 35.3 / 3.03 |

With the screen on, every zone saves one revolution a track over the CLK/DATA link. That is 2.6 to 3.3× v1's 113 ms a block on hardware. Sprites cost correctness nothing. They cost time only where a zone sits on the edge of an interleave step.

**Why not 3 revolutions everywhere.** After a block passes the head, the next wanted header must come round after the send. Take a data block as about 8.5 ms of disk.
- **Zone 3 (track 1).** Interleave 3 leaves 3 × 9.5 − 8.5, less the header, sync and gap before the data (about 0.6 ms): about 19.4 ms for ready, the send and the turnaround. The send alone is 20.3 ms, so zone 3 misses even blanked.
- **Zones 1 and 2.** These are within about 1 ms with the screen on. Bad lines add about 6% (1.2 ms), and sprites a little more on track 25.

Getting the send to about 70 cycles a byte (−2.0 ms, 18.3 ms) should bring zones 1 and 2 to 3 revolutions with the screen on, sprites allowed. Zone 3 would fit blanked at 70 but sits on the edge with the screen on (bad lines bring 18.3 to about 19.4 ms), so it wants less than 70 or a different read order.

**How firm these are.** Each cell is one run. Revolutions are measured from the start, so they include a random wait of up to one sector for the first header. Differences of a tenth of a revolution (2.99 against 3.13) are noise; the one-revolution steps are not. A second run on 9c63b01 (the checksum gap at 30) reproduced every cell within that noise; on track 19, screen on and on + sprites swapped (3.94 and 4.13). `Srv2` in the same run: 3.99 to 5.16 screen on.

The levers on the host:
- Have `rd` emit wire-order bytes, so the host needs no `U` lookup (−6 a byte).
- Keep `$37` and `$3F` in X and Y as fixed flip registers, with a self-modified store address. That is the shape of Krill's 72-cycle loop.

**Not tested yet.**
- A second drive on the bus. Without a silencer, a stock drive pulls DATA on every ATN edge, so the link fails. That is step 2 (done in VICE, below).
- NTSC. Nothing depends on a window, but VICE has only run PAL.
- Hardware: the bus rise time matters on every pair, not only for ready. Between a flip and the drive's answer, ATN and `ATNA` disagree, and the 1541 pulls DATA in hardware. A line the answer releases must then rise in what is left of the 14-cycle read gap: about 1 µs at worst, if the drive answers at 13. Krill's loader runs on this same budget on real drives, but our margin on hardware is unmeasured.
- The drive's 14-cycle answer bound against the host's 14-cycle read gap is Krill's proven figure, not measured here. A host-gap sweep in VICE would find the edge.

## Path step 2 measured: the silencer (2026-11-26)

**The owner on step 2 (2026-11-26).** Silencing is a corner case for Krill but everyday work for an OS: another transaction may need a drive quiet for many reasons, and a trackmo runs less risk of collision than we do. Approved as a line of inquiry, with this condition: have a handle on silencing without going beyond what is functionally robust. Know where timing can vary (drives up to 45 years old, slow edges) and account for it. That is what a credible, perhaps preferred, storage driver needs. The owner offers the hardware when it is worth it: JiffyDOS ROMs in the physical 1541 and 1581 (swappable with lead time), and PAL or NTSC at the flip of a switch.

**What it is.** `sil.s`, 195 bytes, position independent, loaded at the start of a buffer page (a branch's cycle count depends on crossing a page, so the loop timing holds only at offset 0; `h9` always loads there). The host uploads it with `M-W` into the buffer the DOS hands out for a `#` channel; the buffer number is the first byte read from that channel (the lab read 0, `$0300`). `M-E` starts it in the DOS's command context, and it ends with `RTS`. Open files, channels and the BAM are untouched, so drive 9 is a DOS drive again afterwards. No reset, unlike the active drive.

**How it follows ATN.** A 1541 pulls DATA in hardware while ATN (`PB7`) differs from `ATNA` (`PB4`). A passive drive must therefore copy every ATN edge into `ATNA` about as fast as the active drive answers (13 cycles).
- **ATN released.** The drive polls VIA1's interrupt flag register (`bit IFR`/`bpl`). With interrupts off, bit 7 is the OR of the enabled flags: CA1 (the ATN assert edge, set up by the DOS) and T1 (ours). `IER` is set to exactly those two. One test catches both the edge and the timeout, so the timeout adds nothing to the loop.
- **On the flag.** It writes `ATNA` on first, at most 13 cycles after the edge, then checks T1 (`bvs`).
- **ATN asserted.** It polls `PB7` and turns `ATNA` off on release.
- **One chore per edge.** After the assert it clears CA1 (`bit PA`); after the release it restarts T1 (`stx T1CH`, which also clears T1's flag). The next poll reads by 23 cycles after an assert and by 24 after a release, so an edge 17 drive cycles or more after the last one is still answered within 13. The host's gaps are 18 host cycles or more: 18.3 µs on PAL, 17.6 on NTSC.
- **A first draft had a flaw.** It restarted T1 and cleared CA1 both after the assert. That pushed the release poll to about 28 cycles, and the release could then go unanswered for up to 16. Caught in review, before the first run.

**The timeout path and the wake rule.** T1 runs out only after T with no release edge: the bus is quiet (between blocks, the active drive busy) or the host holds the exit signal. The timeout path (`tmo`) checks ATN once, then does its bookkeeping. An edge right after that check is answered at most 65 cycles later. The first version (121 bytes, results below) had the same blind spot, about 44 cycles, and the review caught it: the first edge after quiet could be answered late, so the host could read a corrupted pair. The review put the chance at about 0.5 % for each block that starts after quiet of T or more (T = 8.2 ms); the passing run had simply not hit it.
- **The wake rule.** The host reads the first flip after quiet 84 host cycles after the flip, not 14: 85 µs on PAL, 82 on NTSC, against the silencer's 65 and its 13-cycle answer. It also covers an assert that coincides with a timeout: `tmo` passes it to the assert poll late, whose first read is 31 cycles after it, so a release 18 later would be answered at about 19. The wake puts the release 88 or more after the assert. In the protocol, that is the first flip of every block (`rxs3.s`, `ldy #15` / `dey` / `bne`). Cost: 70 cycles a block, about 0.2 % of a track at 4 revolutions.
- **The invariant.** Within a block, the host must not stall for T or more with ATN released. Interrupts are off and the longest VIC steal is a bad line, about 40 cycles, so this holds with a large margin even at the stress period (768 cycles). It goes into the module's contract.
- **The glitch.** A timeout with no edge leaves `ATNA` on with ATN released for 13 cycles, so the drive pulls DATA that long, once every T of quiet. Protocol rule: in a session, nothing reads DATA as a level during quiet. Ready is CLK released. The active drive's start (`srv.s`, `hold`) used to read DATA as a level and could start on a glitch, then deadlock the host's start. It now needs 8 samples in a row, 17 cycles apart. A 13-cycle glitch covers at most one sample even with up to 3 µs of slow rise, so up to 7 silenced drives cannot fake the start.

**The exit signal.** The host holds CLK and DATA with ATN released.
- **What counts.** A timeout counts only if:
  - it sees ATN released and both lines held in 6 samples, 17 cycles apart. Each glitch of another silenced drive covers at most one sample (with up to 3 µs of rise), so up to 5 others cannot fake it.
  - no release edge has come since the last timeout.
- **How "no release edge" is told.** T1 restarts at `TH` after a release edge and at `TH+1` after a timeout. The latch high byte (`$1807`) tells the two apart, so the main loop pays nothing for it.
- **The count.** A non-counting timeout resets it. K counting timeouts in a row end the silence.
- **The window.** With T = `TH` × 256 and T' = (`TH`+1) × 256 + 30 to 38 (from T1 running out to the restart's write), the exit comes (K-1) T' to K T' after the hold starts. K T' is the usual case: the hold follows quiet, whose timeouts restart T1 at T'.
  - Every protocol hold with both lines held must be shorter than (K-1) T'.
  - The exit signal must be longer than K T'.
  - The host must not assert ATN during the exit signal: an assert just after the last sample is lost, because its CA1 flag is cleared on the way out.
  - The lab defaults, `TH=$20` and K = 4, give 25.4 to 33.9 ms. The host holds 63 ms, and a hold just under the bound must leave the drive silenced: 15 ms at first, 22 units (about 23.4 ms with the screen on, 92% of the bound) since 7f07bf3. The only protocol hold with both lines held inside a session is its start: the host holds DATA while the active drive holds CLK busy, for 2.3 ms (`rxs3.s`, `dl`). Ordinary IEC under a silencer adds holds of its own (path step 3, the install order).
- **Corrections from review.** The first version claimed K × T to (K+1) × T. It also claimed "a burst cannot show both held", which is false because of the 2.3 ms start. Separate holds could also add up to K, because only a non-counting timeout reset the count.
- **Why only a timed level.** Under a host stall, burst data can leave any CLK/DATA level on the bus, so no level alone is safe.

**Start.** The silencer:
1. waits, with interrupts on, until every job queue entry (`$00`-`$05`) has bit 7 clear. A write in flight from a double-buffered file finishes first.
2. turns interrupts off. The job loop and the motor timer are frozen until the exit.
3. saves port B, `IER`, the T1 latches and `ACR`, and sets T1 to one-shot.
4. holds DATA. The host waits for DATA released (the DOS has let go), then held, and answers by holding CLK.
5. releases DATA and mirrors. The host releases CLK.

**Return to the DOS.** `IER` cleared, the T1 and CA1 flags cleared (no stale ATN edge for the DOS), then `ACR`, the T1 latches (no restart), `IER` and port B restored, `plp`, `rts`.

**The lab** (`test_gcr_write.Sil`, C64 side `h9.s` on the stock KERNAL). A second 1541 is drive 9 with a blank disk.
1. `h9` p1: OPEN `TEST,S,W` on drive 9 and write 300 bytes (more than a buffer, so the DOS has written a block). Open `#`, read the buffer number. `M-W` the silencer, `M-E`, handshake.
2. ATN bursts from drive 8 (`Srv3`'s send) on tracks 19 and 31, screen on and screen on + 8 sprites. Then drive 9's PC must be inside the silencer.
3. Drive 8 is given back by a reset. `h9` p2 with a short hold, 0.6 (K-1) T': drive 9's PC must still be inside the silencer.
4. `h9` p2 with the exit signal, 1.5 (T + K T'), then 200 more bytes into the same file, CLOSE, the error channel, CLOSE 15. Drive 9's PC must be outside the silencer.
5. The D64 of drive 9 is read back: `TEST` must be the 500 pattern bytes.

`SilStress` runs the same with `TH=3` and K = 6. Timeouts and glitches then come every 0.8 ms of quiet, so the start, the wake and the count meet them all the time. The exit window is 5.3 to 6.4 ms; the short hold is 3 ms and the exit signal 11.

**Results** (VICE, PAL).
- **The redesign on 5949380** (15-cycle sample spacing; the run after the second review is below). Sil passes, control and silenced, in 356 s; SilStress passes in 262 s; Srv3 passes, with the wake, in 589 s.
  - **Sil.** Every block is byte-exact. Track 19 reads in 3.97 and 4.00 revolutions, track 31 in 2.98 and 3.01 (screen on, then on + sprites).
  - **Drive 9 stays silenced.** Its PC is `$0350`, in the mirror loop, after the bursts and again after the 15 ms hold.
  - **The exit.** After the 63 ms hold, drive 9 is back in its ROM (`$EC2D`). The error channel reads `00, OK,00,00` and `TEST` reads back all 500 bytes.
  - **SilStress.** The same: 3.95 to 4.00 revolutions on track 19 and 2.99 to 3.01 on track 31. The PC is `$0353` after the bursts and after the 3 ms hold, and `$EC17` after the 11 ms one. 500 bytes match.
  - **Srv3, no drive 9.** 2.98 to 4.06 revolutions over tracks 1, 19, 25 and 31, as before the wake: the wake's 70 cycles a block do not show.
  - **The control.** All 19 blocks bad, as designed.
- **The first version on 42692c2, 257 s.** Every block byte-exact, error channel `00`, 500 bytes back; the control (6f922ea) had 19 bad blocks. The review then blocked it (below).

**Not tested yet.**
- **Margin.** The silencer's latency against the host's read gap. A sweep of the host gap down from 14 with drive 9 on would show how much the silencer costs against the active drive alone. The wake's 84 could be swept down the same way.
- **NTSC, on paper.** 14 host cycles is 13.7 µs at NTSC, less than the drive's 13 cycles plus a cycle of sync. This affects the active drive (srv.s) as much as the silencer. NTSC needs a read gap of 15, or a measurement on the owner's hardware (since measured: 15 it is, path step 2c below). The rise budget is about 1.2 µs at PAL. The ack to release in `rxs3.s` is 16 host cycles, not 18 or more.
- **Hardware**, together with the owner (above). VICE's VIA may not model the flag sync delay of a real 6522 (a cycle or so).
- **JiffyDOS in drive 9.** It changes the DOS the silencer waits on and returns to, not the silencer itself (stock VIA use). One run with the owner's JiffyDOS 1541.
- **A 1571 or 1581 as the passive drive.** Different hardware: ATN acknowledgement in the 1581 is a CIA and gate, not `PB4` on a VIA. Out of scope for now (non-1541 devices are nice-to-have), and a reason for the probe in step 3 to refuse the ATN link.
- **A stall test.** The host stops in mid-burst with ATN released for longer than T. By the invariant above it must not happen; a test would show what breaks.
- **A third drive.** The sample counts are argued for up to 5 other silenced drives, but VICE has run one. Two mutations survive every test: forcing the latch marker always to match (never a reset on a release edge; the quiet between holds always resets the count anyway), and N = 1 (drive 9's own glitch is over before it samples). A third drive, and holds separated by bursts, would catch them.
- **T1's phase.** Each run has one phase of T1 against the bursts. The stress period moves it about; a sweep would cover it.
- **The DOS's VIA1 use.** The silencer assumes VIA1's T1 and the parallel port A (read to clear CA1) are unused by the DOS. True for the stock ROM in VICE; not yet checked against JiffyDOS.

**Review (hater gate on 063e9db) and what was done.**
1. Blind timeout path, late first edge after quiet. Fixed: the wake rule (host side) and its bound of 65.
2. The DATA glitch could start the active drive falsely and deadlock the host. Fixed: the 8-sample start in `srv.s`. The doc's "about 10" was 13.
3. The exit window arithmetic. Fixed.
4. "A burst cannot show both held" was false, and separate holds could add up. Fixed: the latch marker and the stated constraint on protocol holds.
5. NTSC and the rise time. Documented above, not fixed: it needs a read gap of 15 at NTSC or a hardware measurement.
6. Test blind spots. Fixed:
   - drive 9's PC is asserted after the bursts and after both holds;
   - the short hold must not end the silence;
   - the hold is calibrated (993 cycles a unit, it was about 1406);
   - SilStress moves T1's phase about.
7. The job queue at `M-E`. Fixed: the wait. Also noted: the job loop and the motor timer are frozen while silenced.
8. VIA state assumed, not saved. Fixed: `IER`, `ACR` and the T1 latches are saved and restored.
9. The `h9` handshake never saw DATA released first. Fixed.
10. Position independence only at a page start. Documented, with an `.assert` that it fits one page; `h9` loads at offset 0.

**Second review (hater gate on 9b9cdab): accept with fixes.** What was done:
1. The exit window's upper bound is K T', not T + (K-1) T'. Fixed, here and in `sil.s`. The test's holds were already above it.
2. T' undercounted its restart path (30 to 38, not about 20). Fixed.
3. The test could not fail on the wake, the latch marker or N. For the wake: fixed with a negative control, `SilNoWake` (results below). For the marker and N: documented under "A third drive".
4. The 15-cycle sample spacing left about 0.8 µs for a slow rise. Fixed: 17 in both loops, 3 µs of margin.
5. An assert that coincides with a timeout gets a late release answer. Documented: the wake covers it.
6. An ATN assert during the exit signal is lost. Documented as a contract rule.
7. `h9`'s first wait can time out if the silencer holds DATA first. Rebutted: the DOS needs milliseconds to parse `M-E`, and a timeout fails the test loudly.
8. `holds()` could not parse `$` values. Fixed.
9. `Srv` and `Srv2` were not rerun after the shared start change. Fixed: rerun (below).

**After the second review** (VICE, PAL, on de047ed; 195 bytes):
- Sil: control 19 bad blocks; silenced byte-exact, 2.98 to 4.07 revolutions; PC `$0350`/`$0353` after the bursts and the 15 ms hold, `$EC60` after the exit; `00, OK`, 500 bytes. 262 s.
- SilStress: the same, 2.99 to 4.09 revolutions; 500 bytes. 270 s.
- **SilNoWake** (the wake's negative control): 4 bad blocks of 72. All 4 were with sprites on (1 on track 19, 3 on track 31); there were none with the screen alone. Sprite DMA moves the host's timing about, so more block starts land in the blind window. The rest of the run passes. So the wake is what keeps the stress runs clean.
- Srv (348 s), Srv2 (374 s), Srv3 (593 s): every block byte-exact with the 17-cycle start hold.

## Path step 2c measured: the ATN link's margin on hardware (2026-11-26)

**The owner on NTSC (2026-11-26).** Measure it. If the timing must differ, the kernel sets a bit at boot so the clock is a machine fact, and the module never has to work it out at load time. The Ultimate's default here is NTSC-50 (the monitor is NTSC); every System Mode is free to switch for a measurement. The drives on the bus are a physical JiffyDOS 1541 and an FNX-1591 (a 1581 reproduction, probably no vintage CIA); both can be swapped to a stock ROM with notice.

**The probe** (`experiments/gcr/`, run by `margin.py` under the `ultimate` lock):
- `mping.s` on the drive answers every ATN flip with `srv.s`'s ATNL answer (`bit PB` / `bpl`, `sta PB`, the pairs copied), streaming a 256-byte random pattern 16 times.
- `mprobe.s` on the C64 flips ATN through `DDRA` and stores `$DD00` G host cycles after each flip, 16,384 flips, screen off (a bad line could only lengthen G). Flip to flip is 49 cycles whatever G is. It first measures the machine: cycles a frame (CIA1 timer A from raster line 0 to line 0) and the highest raster line.
- `margin.py` counts samples that differ from the pattern, split by line and by edge, and puts back any config it changed.
- Physical JiffyDOS 1541 as device 8, Serial Bus Mode "C64U <-> External" (drive A off the bus).

**The device 10 confound.** The first run failed massively: DATA read low on asserts. `busscan.s` found device 10 on the external bus, the FNX-1591, answering ATN. A 1581's ATN acknowledge is an enable (CIA port B bit 4), not an XOR, so with it clear and interrupts off the drive never pulls DATA (Krill's `drvslnc81`, studied). `mute81.s` (21 bytes, by `M-W`/`M-E`) does that for about 6.5 s, then resets the drive through its vector. With it, device 10 is silent. That is a 1581 silencer of sorts already; one that returns to the DOS is open.

**Results** (2026-11-26, 16,384 flips a run; the PAL clock in the PAL, NTSC-50 and NTSC-50/L modes, the NTSC clock in NTSC mode; PAL-60 and PAL-60/L match NTSC, in the mode table below):

| Clock | G | Runs | Bad samples a run | Read after the flip |
|---|---|---|---|---|
| PAL | 11 | 3 | 5,160 to 5,168 | 11.2 µs |
| PAL | 12 | 3 | 3,376 to 3,393 | 12.2 µs |
| PAL | 13 | 7 | 1,565 to 1,628 (10 %) | 13.2 µs |
| PAL | 14 | 12 | 0 | 14.2 µs |
| PAL | 15 | 5 | 0 | 15.2 µs |
| NTSC | 11 | 3 | 5,747 to 5,912 | 10.8 µs |
| NTSC | 12 | 3 | 4,092 to 4,105 | 11.7 µs |
| NTSC | 13 | 3 | 2,388 to 2,392 | 12.7 µs |
| NTSC | 14 | 3 | 665 to 695 (4 %) | 13.7 µs |
| NTSC | 15, 16 | 5 each | 0 | 14.7, 15.6 µs |

- **The bracket:** the last answer is later than 13.7 µs (NTSC G = 14 fails) and no later than 14.2 µs (PAL G = 14 is clean). The drive runs at 1 MHz either way, so in drive cycles that is between 13.7 and 14.2.
- **The slope is measured, not assumed:** each host cycle of G removes about 1,780 bad samples a run on PAL and 1,710 on NTSC, steady from G = 11 on. A uniform 7-cycle poll phase with a quarter of late answers invisible (below) predicts 16,384 × 3/4 / 7 = 1,755. Extending the line to zero: 13.9 host cycles on PAL, 14.4 on NTSC, both about **14.1 µs** after the `DDRA` write. The margins that follow (about 0.1 µs at PAL G = 14, 0.6 at NTSC G = 15) are this fit, on one setup.
- The rates undercount. The 1541 pulls DATA in hardware between a flip and its answer (ATN against `ATNA`), so a late answer always reads DATA 0: `data_fall` errors are 0 in every run, as the model predicts, and a late answer whose CLK does not change and whose DATA should be 0 is invisible (about a quarter of them).
- CLK errors are the same on rise and fall (for example 519 and 531), so CLK's rise time does not limit this bus. DATA's is on the path of every 1 bit (it rises from the hardware pull) and was not separated from the answer's latency.
- **PAL at G = 14 is clean on this setup, with no measured margin.** That is what Krill runs with ("the drive needs max. 14 cycles to respond"); his `NTSC_COMPATIBILITY` build makes the reads indexed, one cycle later, and is a build option, not detected.
- **NTSC needs G = 15** at least.

**Review (hater gate on b8ab53a) and what it changes.**
1. One host: the C64U's FPGA on its external IEC buffers. ATN is asserted by turning PA3 into an input, so the line under the 7406 rises through the CIA's pull-up; a real 6526 may be slower there. The Classic tier (a real C64) was not measured. Brought to the owner.
2. The probe flips every 49 cycles, so the drive always waits fresh in its poll. `rxs3.s` flips every 18 to 23, and at NTSC one late answer can push the drive's next poll past the next flip: lateness can chain by up to about 0.9 µs. So the rule is in µs: a read at least 14.2 µs after its flip (14 cycles PAL, 15 NTSC) **and** every flip-to-flip gap at least the drive's preparation plus 10 drive cycles in µs (one more host cycle at NTSC wherever a gap sits at that bound). To be checked inside `rxs3.s` (not tested).
3. Undercount and DATA's rise: fixed above.
4. The top raster line does not tell the clock everywhere: a Drean PAL-N has 312 lines (top 311) at 1.023 MHz, and the old NTSC VIC tops out at 261. Cycles a frame separate all four (about 19,656 PAL, 20,280 PAL-N, 17,095 NTSC, 16,768 old NTSC). Fixed below: the bit comes from cycles a frame.
5. `mprobe.s`'s `frame` reads `$D011` before `$D012`, so it can return at line 256 (the 3,530-cycle misreads). Boot detection must read the low byte first and then bit 8 (`clock`'s fixed `c2`), or count cycles a line. Documented, not fixed in the probe (its top line is unaffected).
6. Extrapolation: the G = 11 to 13 runs (already taken, left out of the first write-up) measure the slope; fixed above.
7. Both runs used the same pattern (seed 1). Noted.
8. `margin.py` polls by DMA from 6 s; if the probe is still on the error channel then, a halt mid-byte can hang the IEC transfer, the known harness hazard. The likely cause of the failed NTSC-50/L run, not proven. `mute81` lasts about 6.5 s; a slow run would show as mass errors, not hide them.
9. G counts host cycles at 1 MHz: the module must run with the Ultimate's turbo off (as bus loops already do), or the bit is not enough.

**The clock is not the mode name.** Measured per System Mode:

| System Mode | Cycles a frame | Top line | Clock | G = 14 |
|---|---|---|---|---|
| PAL | 19,650 to 19,663 | 311 | PAL | clean |
| NTSC-50 | about 19,656 | 311 | PAL | clean |
| NTSC-50/L | 19,654 to 19,663 | 311 | PAL | clean |
| NTSC | 17,092 to 17,107 | 262 | NTSC | about 4 % bad |
| PAL-60 | 17,092 to 17,099 | 262 | NTSC | 677 and 725 bad |
| PAL-60/L | 17,092 to 17,099 | 262 | NTSC | 653 and 717 bad |

So detection must measure the machine, never read a setting. On the C64U line count and clock move together, but not on every C64 (review item 4): the frame length is what to measure. The probe's frame count sometimes misreads (3,530 or 461 cycles, the race in review item 5); the top line never did. The first NTSC-50/L run exited with an error before it reported; the rerun was clean, and the config was intact.

**What follows.**
- The kernel's clock bit (the owner's rule): measured at boot as cycles a frame (race-free), in boot-only code, one resident byte. A peer session is looking at the same detection.
- **The read gap is 15 on both clocks (owner, 2026-11-27).** The real C64 is unavailable for the foreseeable future; 15 is inside the robust window on both clocks, and the use case should not cut the margin thin. If it works in VICE and on the Ultimate, no future problem is bought today. `rxs3.s` does it as Krill's NTSC build does: every `$DD00` read is indexed off X, which holds the next flip, so it crosses a page and costs a cycle (the dummy read hits `$DC00`). Every flip gap grows by the same cycle, which covers review item 2. Same size, opcodes only. With 15 everywhere the module does not need the clock bit for this loop.
  - **VICE (PAL), the read at 15** (on 0a18c70 plus this change, 2026-11-27):
    - Srv3: every block byte-exact over tracks 1, 19, 25 and 31, screen on, with sprites and blanked, 3.00 to 4.06 revolutions (2.98 to 4.06 at 14). The cycle does not show: the track is bound by the disk, not the link. 591 s.
    - Sil: the control has 19 bad blocks as designed; silenced, byte-exact, 3.00 to 4.11 revolutions. 359 s.
    - SilStress: byte-exact, 3.03 to 4.09 revolutions. 265 s.
    - SilNoWake (the negative control): 3 bad blocks of 72, all on track 31 (4 of 72 at 14). 264 s.
    - Not run: the Ultimate (the next hardware run), NTSC under VICE, test-host and smoke (no kernel change).
- The silencer's own margin (`sil.s` answers in at most 13 too) is not measured here: this was the active drive alone.

**Not tested.** A real C64 as host, the silencer on hardware, a stock-ROM 1541, other 1541s, a longer bus or a third drive (DATA's rise), the FNX-1591 as the active drive, the host-gap sweep inside the real protocol (`rxs3.s`, chained lateness), PAL-N and the old NTSC VIC.

## Path step 4 measured: the resident server under VICE (2026-11-27)

Items 0, 2 and 3 of the list below, in the lab: a bootstrap, and a server that owns the drive until QUIT. `experiments/gcr`: `boot.s`, `srv4.s`, `h4.s` (the lab host), test `Srv4`.

**Boot.** `boot.s` (118 bytes) goes into the `#` buffer at `$0500` by `M-W` and runs by `M-E`. It takes the drive (`SEI`, stack pointer `$FF`), moves its 102-byte body to `$0180` (above `gen_rd`'s room) and saves the DOS's track (`$22`) at `$FD`. Then it receives records clocked on CLK with the bit on DATA, one bit an edge, about 120 cycles a bit. It never uses ATN, because the other drives are still in their DOS. A record is hi, lo, n and n bytes; n = 0 means `JSR hi:lo`. Two images go over: first `gen_rd` with its jobs, JSR'd to build `rd`'s tables, then `srv4` with a JSR into its init.

**Server.** `srv4` is 780 bytes (863 since the stop fix, the header checksum, the range check, the idle timeout and the third hater pass, below), with no byte of the DOS used after boot:

| Where | Bytes | What |
|---|---|---|
| zero page `$09` | 213 | the send and the command receive; the command at `$E0`-`$F9`, ph1, the header's o1 and checksum at `$FA`-`$FC` |
| page 2 | 247 | the reader (header match, `rd`'s loop) |
| `rd`'s table holes (k0..k11) | 238 | the timeouts, seek, density, recal, the header checksum, the range check; one `.assert` a hole |
| `$078F` | 108 | the states (out, session start, idle and its timeout, exit) |
| `$0100` | 57 | init, run once in `gen_rd`'s dead page |

- **The protocol is as in the `srv4.s` header.** A session start is CLK alone after a quiet bus, then a DATA handshake. It is meant to leave other devices alone, but this run has one drive: nothing here shows it next to a second device. A command is 26 bytes on the ATN link with an XOR check seeded with `$A5` (an all-zero frame fails it: it is not a QUIT). A READ is range-checked (`nwant` 1-21, the drive's count 1-42; in rd's holes 10 and 11), else the `$FF` record; `trkp` and `want` are not, a wrong one matches no header. READ sends the wanted sectors in arrival order. One `$FF` record (sector 103 to the host) means a command failing the XOR, a header of another track, no wanted header within 199 syncs, or no sync for about 0.7 s (the last is not exercised by the test). Its checksum byte is the track of the last header seen since the last send, or 0 when none was (`RDP0`, set after every send: a bad command and a missing sync read 0, never a stale checksum). CLK and DATA held for about 35 ms leave the session. QUIT jumps through the DOS's reset vector.
- **The send is a single loop of PLAs.** Pass 1 sends the sector and d254..d0, pass 2 d255, the data checksum and the header's checksum (259 bytes); `TSX` tells the passes apart. `Srv3`'s two `JSR`s for the tail are gone: the drive's preparation into the checksum drops from 20 to 13, the host's gap from 30 to 24. The longest step in a block is into d255 (the drive's 35, the host's 45).
- **The header checksum is the host's to compare.** The drive sends rd_perm of the matched header's checksum byte (from o1 and o2, kept while the header is read: about 26 cycles on the hit path, inside the gap before the data sync); the host compares it with sector ^ track ^ the disk ID's two bytes, which it takes once from the DOS ($12/$13, the ID it learnt at init, and $16/$17, the last header it read, by M-R; they must agree): the BAM's ID text is not what the headers carry on every disk. `rd_perm` is not XOR-linear, so the drive cannot check it in perm space without a table or the ID in the command.

**The stepper phase (found here).** Recalibrating means 82 half-steps out from 42 against the stop. From an odd track that leaves the stepper's phase 2 half-steps off track 1's. The head sits at the stop either way, but the next seek lands a track off: track 25 got the `$FF` record. Init now derives track 1's phase (`ph1`) from the DOS's track and the phase in `VIA2`. After every recal the server forces `ph1` and settles. If the DOS never read (`$22` is 0), `ph1` is a guess. The host must have the DOS read a block before booting `srv4`, which costs it nothing.

**Results.** VICE, PAL, screen on, on f44746b (160 s; a second run on 667f941 within noise) and on 7530da1 booted after the DOS read track 18 (`Srv4`) and track 17 (`Srv4Odd`), both branches of `ph1` (326 s). The session starts on the first try in every run. Every block is byte-exact with the checksum right. The run covers a recal, the missing-sector and bad-check `$FF` paths, exit and a new session, and QUIT back to the DOS (PC in ROM).

| track (sectors) | `Srv4`, ms a block / revolutions | `Srv3`, screen on |
|---|---|---|
| 1 (21), after a recal | 38.1 to 38.2 / 4.00 to 4.01 | 38.6 / 4.00 |
| 19 (19) | 42.0 to 43.9 / 3.99 to 4.17 | 43.3 / 4.06 |
| 25 (18) | **45.1 to 45.8 / 4.06 to 4.12** | 34.6 / 3.13 |
| 31 (17) | 35.2 to 35.3 / 2.99 to 3.00 | 35.2 / 2.99 |

- **Track 25 loses a revolution.** `h4`'s receive loop is 84 cycles a byte, against `rxs3`'s 77.5. Zone 2 was within about 1 ms of the interleave step (see "Why not 3 revolutions everywhere"), and the extra 1.7 ms of send tips it over.
- **The fix is likely on the host.** `h4` is lab code, built for checking the server, not for speed. The module's receive loop gets the levers listed under `Srv3` (wire-order bytes, fixed flip registers), aiming for 70 cycles a byte or less. That it is not a server limit stays a hypothesis until a faster host shows track 25 at 3 revolutions.

**Known limits.** Each must be closed or accepted before the module:
- One v2 drive per bus. The session start addresses no device.
- The longest step, into d255, has the rule's exact margin on PAL (the host's 45 cycles against the drive's 35, +10); a 1.023 MHz NTSC host gives 44 µs, a 9 µs margin, not measured.
- The header's checksum is compared by the host (since the stop fix), against the disk ID the DOS read from the headers. A disk swapped mid-session with another ID makes every block fail: the module's cue to re-read the BAM, not a fault.
- A host lost between commands: `idle` ends the session after about 1.5 s quiet (back to `out`, motor off), so after that ordinary ATN traffic passes. The host opens every command and the exit with a session start, which `idle` takes as well as `out`, so it needs no clock of the drive's (VICE: the drive's PC in `out` after 3 s; `hw4` reads after a 3 s pause on the physical drive and drive A). Inside those 1.5 s, ATN traffic to another device is still taken as command flips (the XOR or the range check then fails, and the `$FF` record is clocked through by the next ATN asserts): the module contract is that nothing else talks on the bus within 1.5 s of a v2 command. A host lost inside a record leaves the send waiting on ATN with no timeout (a timeout would cost the send loop cycles); the C64's reset line resets the drive with it.
- The boot's JSR has no handshake. The host waits about 2 s for `gen_rd` before it streams `srv4`.
- From the `M-E` until `srv4` reaches `out`, the drive acknowledges no ATN properly: `boot.s` keeps ATNA clear with the DOS masked, so any ATN (the host's own `CLOSE` of the command channel, traffic to another drive) has the hardware hold DATA, and the KERNAL's CLK edges would be taken as image bits. The module contract: no ATN on the bus from the `M-E` to the session start. The test pokes `boot.s` and sets the PC, so this window is not covered.
- `ph1` is a guess when the DOS has not read (above).
- Errors (item 4), write (item 5) and the CLK/DATA fallback are not built.

**Not run:** hardware (the next gate, under the lock), `Srv3`/`Sil` regression on this tip (no shared file changed but `test_gcr_write.py`), `make test-host` (no kernel change), NTSC.

**The stop is not track 1 (hardware, 2026-11-28).** On the physical 1541 the recalibration left the head 2 tracks below the DOS's track 1, over stale headers that say track 1 and 2 with all-zero data (`docs/hardware-notes.md`, the 2026-11-28 entry). Every seek after it was 2 tracks low: zeros with a good checksum on track 1, no header on track 19. Drive A and VICE stop exactly at track 1. The DOS slow path on the same disk is clean. The fix trusts headers, not the stop:
- **The drive reports where it is.** The `$FF` record's checksum byte is the track of the last header seen (the host unperms it like every byte), or the wanted track if it saw none. A header of another track ends the command at once, with that `$FF` record: about a sector of time, not 199 syncs.
- **The host keeps the offset** (`Seeker` in `test_gcr_write.py`): off = physical track − the drive's count, and the command carries t − off. It learns a new offset only from two consecutive `$FF` records that agree (a − t is the offset's error whatever t was), so one misread header track moves nothing. A count outside 1..42, or a second command in a row that sees no header (0), means a recalibration. It accepts a block only with both checksums right; a rejected one stays wanted. At most 8 commands a request. `get` is ok only for a complete answer (every wanted block, or the head on t with every header seen); a give-up is not ok and returns the good blocks so far, which a `$FF` record reading 0 never throws away. A command failing the drive's XOR also reads 0: a link fault costs a recalibration, nothing worse.
- **A recalibration aims at track 9 whatever the target**, reads sector 0 there with off reset to 0, and stays at 9 until the offset is confirmed. From the stop the error is a few tracks at most and tracks 1-17 are one zone, so the density sent is right and the headers are real. Near the stop no header is trusted: on the physical drive the stale ones there say exactly what the real ones would. (`SeekerUnit` caught the first version going to track 1 on an unconfirmed offset and taking the stale headers.) A head between two tracks reads one of them or nothing: both are plain answers.
- **Hater findings on the first version (1822cce), all fixed:** a stale data checksum in a bad command's `$FF` record (now `RDP0`); one misread header track setting the offset (now two agreeing records, clamped to 1..42); the header checksum not compared (now the 259th byte); a recal at max(t, 9) using t's density (now 9); "no header" and "on the track" both reading as t (now 0); learnt tracks checked only against themselves (`hw4` now has the DOS read them after QUIT); a fabricated `$FF` block (gone: `get` returns good blocks only).
- **Measured:** VICE `Srv4`, `Srv4Odd` and `SeekerUnit` green (9 tests, 413 s: every block's header checksum right; a bad command after a `$FF` record and after blocks reads 0; an all-zero frame gets the `$FF` record; offset −2 confirmed and corrected in 3 commands; recal-for-1 in 2). Physical 1541: `hw4` default path and `--seq 2,17,19,1r,2,17,1,35,1r,2,18,25r,31`, 0 failures; every recalibration reads 7 twice at 9, learns −2 and lands on the target; the DOS read every learnt block (tracks 2, 17, 35, 18) back identical. Drive A: default path and a sequence, 0 failures, offset 0. Stream 0 gaps in every run. `srv4` is 837 bytes.
- **After the second hater pass (e583404):** the DOS verification covered 75 of 78 learnt blocks (now every one: 78 of 78 identical); the disk ID now comes from the DOS's header ID by M-R, not the BAM text; `get` no longer reports a give-up as ok; blocks before a `$FF` record reading 0 are kept; MAXCMD 8. Then the range check (857 bytes) and the idle timeout (858). VICE 11 tests green on each; physical and drive A `hw4` default paths (four out-of-range frames, a read after 3 s idle) 0 failures, the physical sequence 0 failures, stream 0 gaps.
- **After the third hater pass (ae61047):** a session start that failed in `idle` (CLK alone for under 8 polls, or a host lost between holding CLK and letting it go) fell into `out` with the motor on, and `out` has no timeout: it now goes to `out` through its motor-off entry. The idle timeout entered `out` needing 64 quiet polls, so a session start racing it was refused: it now enters with the quiet count done (idle was quiet for 1.5 s). `h4`'s `sst` leaked its return address on a failure. 863 bytes. VICE 11 tests green (531 s), with new asserts: the motor off after the timeout, and a host lost mid-start (CLK held, never let go): the drive in `out`, motor off, DATA released, then a read. Physical `hw4` default path 0 failures. Rebutted: the host believing it is in a session while the drive timed out at `ow` needs a host stalled over 3.3 ms inside `sst` with interrupts off; the next command fails (res 1) and the one after recovers through `out`. A slow CLK rise read as CLK alone right after a send: the bus's RC is a few µs against idle's first poll at about 8 µs, and a misread costs the session, which the next `sst` reopens.
- **Item 4, the fallback's path (`hw4 --cycles N`):** QUIT, the DOS back (its error channel, the learnt blocks read by the DOS), the DOS reads the boot track, `srv4` boots again, the sequence again. Physical 1541, 3 cycles of `--seq 2,17,19,1r,2,35,1r,18,25r,31`: 0 failures, the later cycles' blocks identical to the first's (which the DOS verified), stream 0 gaps, no drive reset. Drive A, 3 cycles: 0 failures. A failed `get` in the module takes the same path: QUIT, the DOS's U1, a boot when it next wants speed.
- **For the module:** the offset is per drive and per session; the module keeps it host-side (1 byte), the drive stays dumb. `ph1` stays: it is the phase, the offset is the track.

## Acceptance: the head-to-head (owner, 2026-11-26)

Once v2 is a module, run three configurations end to end, same workloads, VICE and hardware: `fast` v1, "JiffyDOS everywhere" (`JIFFY=1`, JiffyDOS ROMs in the C64 and drives), and `fast` v2. Each run states the pool size, the ms a block for sequential read and for write, and the caveats. The questions it answers:
- **Keep v2, remove v1?** The owner's prior: yes, unless v2's caveats are too ugly (DOS-free drive, mode switches, out-of-order delivery, multi-drive bus).
- **Prefer v2 over `JIFFY=1` where JiffyDOS is everywhere?** The owner's prior: only if one accelerated path is worth a marginal gap, because it simplifies.
- **`fast` as a default module, enabled, with opt-out to reach a slow path?** A product decision. It probably costs pool unless the kernel is overhauled to integrate it. Bring numbers, caveats and risks, and a recommendation.

**An outside yardstick (owner, 2026-12-02).** Obliterator918's "Benchmarking Transwarp" (https://www.obliterator918.com/benchmarking-transwarp-the-insanely-fast-1541-loader/) times a 177-block file with CBM Disk Transfer Benchmark 1.1, the KERNAL `LOAD` call included. Rows in bytes a second: stock 1541 403, 1581 507; 1541-II with JiffyDOS 3,746; Action Replay 5 5,352; **1581 with JiffyDOS 6,515**; SD2IEC with JiffyDOS 9,175; DolphinDOS (parallel, U64) 9,366; **Transwarp 0.84 on a stock 1541 16,056** (its own disk format, written by `cc1541 -W`; no save). Screen state and clock are not stated.

- *Calibration.* Our JiffyDOS `LOAD` on the FNX-1591 (79 blocks, open and search included) is 5,935 to 6,546 B/s, against the article's 6,515 for a 1581 with JiffyDOS: the rig agrees with the outside figure.
- *Where the lab stands* (254 data bytes a block, the session's sector rate, screen on, no file overhead): srv81 on the 1581 12,451 B/s, about 1.9 times JiffyDOS there; srv5 on the 1541 8,141 (track 19, 3 revolutions), 7,320 (track 25), about 6,050 (tracks 1 to 17 at 4 revolutions); v1 2,248. On the 1541 that is twice the 1541-II with JiffyDOS and about half Transwarp, which reads a denser format of its own. The head-to-head states its file rate the same way (bytes a second, file opened and read through the module), so it lands in this table.

## What has to be built, in order

0. **Bootstrap** (lab; done under VICE, path step 4). Every lab piece is poked and started by the debugger. Under a live DOS its stack is in page 1 (`$0100` up from the DOS's stack pointer) and its buffer pointers in zero page, so `gen.s`, `gen_rd.s` and the jobs cannot be written there by `M-W`. A short loader in a DOS buffer (`M-W`, `M-E`) takes the drive (`SEI`, its own stack pointer), then receives the rest on the fast protocol. Hater finding on `gen_rd` (2026-11-26).
1. **Sender with the permutation folded in** (lab; done, measured above). `rd` then the send of the stack page in v1's protocol, to a host receive loop in the lab. Measure T, with the screen on.
2. **Server loop** (lab; done for one track, measured above: no command loop, seek or header map yet). Command, seek, header map of the track (one revolution, or learnt from reads), read a set, send in arrival order. Measure ms a block across a track, per zone.
3. **Timeouts** (lab; done in `srv4` but for a host gone mid-record, path step 4). A sync or revolution count everywhere `rd` and the server wait. The lab code has none; a resident server without them hangs the drive on a missing sector.
4. **Errors.** `rd` does not see invalid GCR (`fast-io.md` 18.20). The host compares the checksum. On a mismatch it retries and then falls back to a DOS read, which means resetting the drive to the DOS: costly, rare, and it must be safe.
5. **Write mode.** Switch, `wr2` per sector, verify by reading back (a mode switch again, or a raw compare against the written GCR, which `rd`'s tables cannot do; open).
6. **Integration as a module** (`fast` v2 or a new name). This includes what the kernel must stop assuming about the drive (DOS channels, the `#` buffer, the status channel) while the server owns it.

## The module: plan (2026-12-02)

The lab is done for both drives (1541: srv5 with W1/W2 and the rescue; 1581: srv81). The kernel asks for one block at a time (`bread` into one of `NBUF` buffers, the REU cache behind it when on), while the servers earn their speed by reading many sectors of a track per command, in arrival order. A per-block hook like v1's would pay the rotation on every block and lose most of the gain. So the module comes in steps, each gated by a number:

1. **K1, drop-in for v1.** `fast2.km` hooks `bread_io`, `bwrite_io` and `iclose_io` as v1 does. Install probes the drive (the `busscan` signatures: 1541 or 1581; anything else keeps the kernel's path), boots the server on first use, and keeps per drive: the server's state, the disk ID it learnt, the stop offset. A block is a one-sector command; any failure (a `$FF` record, a bad check, no answer) is QUIT and the kernel's own path for that block, as v1 falls back. Every way out (QUIT, unload, `iclose_io`, an error) sends the exit before any ordinary IEC, and a 1581's dirty cache is written back by srv81's start (hardware-notes, 2026-12-02). Gate: the CBM and c64fs tests under VICE with the module loaded, then a hardware run on both drives; report ms a block against v1.
2. **K2, read-ahead through the kernel.** A kernel entry (in `blk.s`, the owner's call: reordering is the kernel's unless the bytes say otherwise) that places a block that arrived, by device and number, into the buffer cache and the REU cache when that is on. On a miss the module asks for the wanted sector and the track's other sectors that are not cached, as many as there is room for: all of them with the REU cache, up to the free buffers without it. Gate: sequential read at about 3 revolutions a 1541 track and one a 1581 track (under the cache), Classic no slower than K1.
3. **K3, write batches.** `bflush_all` and the writes the kernel already defers go to the drive a track at a time (the host GCR-encodes for the 1541; the 1581 takes plain sectors). Gate: byte-exact under VICE, the DOS reads back every sector, then hardware.
4. **The head-to-head** (above), then the standalone loader question.

Contracts carried from the lab: no ATN for another device within 1.5 s of a 1541 command and none from the `M-E` to the session start; sprites checked (`$d015`) as `jif_first` does; the clock picks the receive (RG 14 PAL, 15 NTSC; the kernel's PAL/NTSC bit); a frame check stronger than the XOR before the product (the 26-byte command frame); the Ultimate's turbo off while the bus is ours.

## The owner's answers (2026-11-27)

- **Resident and DOS-free: yes.** While `fast` v2 is loaded, the drive need not be a CBM DOS device. Nothing else from the DOS is expected except formatting, and we own the formatter. Validate is undesirable anyway; other DOS functions are at the fringe.
- **Out-of-order delivery: a size and footprint call.** Dropping v1 is valid (it is opt-in today), and that leaves room for the reordering in either place. In the kernel it is future capability for any driver. In the module, needing it later for another feature is worse, except in one case: when, in a v2-only product, the kernel's cost exceeds the module's. So: in the kernel, unless the bytes say otherwise.
- **Disk swaps: keep the risk.** We already carry it (v1's held-block rule, 18.16).
- **Silencing: yes.** The only other device expected on an average bus is a printer, which Breadbin has not accounted for so far. Re-evaluate when explicit printer support comes in.
- **VICE first, hardware as the answer and the gate.** VICE for iteration. Targeted hardware runs are cheap enough to answer questions, and are the usual gate.
- **New questions.** Take the most obvious reasonable path, by the usual priorities: what the user would expect, least surprise, no lost function, unblocking, progress. Batch the major calls that would block hard; the owner passes over them occasionally.

## Reset (2026-11-30): the drive is a pump

A new session took the branch over. What stands: the read server (`srv4`, 863 bytes) is green on VICE, the physical JiffyDOS 1541 and drive A, at 3 to 4 revolutions a track with the screen on (about 35 to 45 ms a block; v1 is 113). Both silencers pass on hardware. What has not moved since 2026-11-27: write, the 1581, the module, the head-to-head. The harness hardening was needed (the stop offset is real), but from here on harness work happens only when it blocks a gate.

**Division of labour, the rule.** The wire costs about two sector times a block, the disk one. So:
1. Put as few bytes on the wire as the format allows.
2. Give any other work to whichever CPU is idle at that point in the pipeline.
3. Have the drive do only what must be cycle-locked to the head.

For a read, that is the drive: it decodes during the read, when it would be waiting on the disk anyway, and the host is idle then. For a write, it is the host: it GCR-encodes sector n+1 while the drive waits for sector n's header and writes it. The DOS's split (the drive encodes in a pass of its own, `$F78F`) puts the encode on the critical path. Krill's save borrows exactly that ROM routine.

**Write, decided:**
- **The host sends GCR** (325 bytes a data block, the tail included). The drive needs no encoder tables, so there is no write mode to switch into: the writer is a few dozen bytes beside `srv4`. The buffer goes over the decode tables (`$0300` up). After a write batch the host re-sends `gen_rd` (211 bytes) by LOAD, and the drive rebuilds them (about 20 ms). Writes come in batches, as planned.
- **Verify is a raw compare.** The buffer is the GCR, so the drive reads the written sector back and compares it byte for byte (`cmp buf,x`). That needs no tables, and every sector of a batch verifies in the revolution after it.
- **Placement is the host's.** The drive reports the next header it sees, and the host sends the wanted sector that comes round soonest. For a new file, c64fs may allocate the sector under the head. Later, not in W1.
- **The up-link is the bottleneck, and nobody has a fast one.** Krill's host-to-drive link is one bit a DATA toggle, used for file names. `srv4`'s LOAD is 2 bits a flip, with flips 90 or more cycles apart: about 360 cycles a byte, so 325 bytes take 117 ms. Bit pairs on ATN with DATA read late would be about 160 (a silenced 1541 glitches DATA for up to 13 cycles after each flip). The up-link's goal is to get as close to the down-link's 75 cycles a byte as the bus allows.

**Order, each step gated by a number:**
1. **W1, write end to end on the existing LOAD link.** The writer, the raw verify and the table rebuild; the lab host encodes with `tools/gcr.py`. Gate: byte-exact in every zone on VICE, and the DOS reads every written sector back. Then the physical 1541. Report ms a block.
2. **W2, the up-link.** Measure the candidates in VICE, then the best one on hardware. Gate: 325 bytes in under 40 ms with the screen on.
3. **R, the host's receive loop at 70 cycles a byte or less** (wire-order bytes, fixed flip registers). Gate: 3 revolutions a track in zones 1 and 2, screen on.
4. **1581.** The controller does the MFM and the drive has 8 KB, so the drive reads a track a revolution into its RAM and sends it on the same link. Gate: faster than JiffyDOS on the FNX-1591.
5. **The module**, then the head-to-head (above).

Each step ends with one hardware run as its gate, not a series of probes. A hardware-only failure gets a plan by class first (VICE, drive A, the physical drive), not an open-ended series of probes.

## W1 measured: a sector written from host GCR (2026-11-30)

`srv5` is `srv4`'s wire and states with Krill's read loop (`kr.s`, `krloop.inc`, BSD-3, "Loader by Krill"), plus a writer: 1,167 bytes, `experiments/gcr/srv5.s`.

**The protocol: two LOADs.** LOAD 1 puts the block's first 256 GCR bytes at `$0600`. LOAD 2 puts the last 69 at `$0100` (the stack page's bottom; the stack stays above `$01C0`) and jumps to `wr`. LOAD 2's frame is a READ of one sector, plus want[1], the header checksum rd_perm'd. `wr` refuses three things with the `$FF` record: a frame with the recalibrate bit, a write-protected disk (VIA2 PB4) and more than one wanted sector (it forces nwant to 1). The hunt then writes at a header only when track, sector and checksum all match: dwk byte-readies into the gap, 5 sync bytes, 325 GCR bytes, a `$55`. It turns write mode off and reads the block back with the read loop, and the host compares it. The buffers sit clear of the decode tables, so no table rebuild is needed. This departs from the plan above, as does the read-back through the decoder in place of the raw compare (fewer bytes, and the read-back's check is the decode's own).

**A write never recalibrates.** After a recalibration, the physical 1541 sits two tracks below track 1, over stale headers that say track 1 (hardware-notes.md, 2026-11-28; the owner says a stop can be as far back as -2). A recalibrated write would find "track 1, sector s, the right ID" there and write below the DOS's track 1, and its read-back would look perfect. So the host recalibrates with a READ aimed at track 9, learns the offset from two headers that agree (the Seeker), and writes with plain counts. The drive refuses a write frame with op bit 7.

**QUIT parks the head at the drive's track 9** before `jmp ($fffc)`. The DOS's reset leaves `$22` at 0 and zone 1's density, and learns its track from the first header it reads, so the head must be in zone 1. With the stop as far back as -2, a count to 9 lands on 6 to 9.

**Results** (f1feb0b, the R1 check added after):
- VICE, both boot tracks: a write with the wrong header checksum is refused. 6 writes (1/20; 1/3 after a READ recalibration; 19/0, 25/17, 31/9, 35/16) read back byte-exact. Every written track then reads whole, with every block equal to the image. After QUIT the DOS reads all 6 with no bump, and the d64 equals the expected image.
- Physical JiffyDOS 1541: the same 6. The recalibration learnt an offset of -2. Every written track re-reads whole with 0 bad blocks against its own read before the write. After QUIT the DOS reads 6/6 with error 00, all equal.
- Drive A: the same, offset 0.
- Time: 0.31 s plus 0.4 to 0.9 s a write, with the harness's REST round trips. The up-link is about 360 cycles a byte (117 ms for 325 bytes), and the rest is the wait for the sector. Not a drive figure. W2 targets the up-link.

**Open, from the W1 gate:**
- The write's position: measured below (R4). It keeps the DOS's own margin.
- The write-protect refusal is untested, and the host sees it as "no header". The module needs a status of its own for it.
- The disk ID is checked only through the checksum's XOR. A swapped disk whose id1^id2 matches takes the write; c64fs should check the disk before a batch.

## R4 measured: where a write lands (2026-11-30)

**The probe.** `probe5.s` (at `BUF`, sent by LOAD) maps a track raw after a READ has put the head there at its density. From the next sync it records 42 entries of 6 bytes: the sync's length in 9-cycle polls, the GCR bytes o0, o2 and o3 after it, and the byte count up to the next sync's detection. The map goes to the host as a block. `hw4.py --probe` maps each written track before and after its write; on tracks 1, 19, 25 and 31 the DOS has just rewritten every sector, so a written sector's "before" is the DOS's own block in the same place. `.blocks/wr-margin.py` compares the two. The tuple per sector is (header stretch, data sync polls, data stretch, next sync polls); a stretch counts bytes from the first byte after a sync up to the next sync's detection, at 1-byte resolution.

**The real drive's byte latch** (VICE does not model it): read DATA (`$1C01`) while still in the sync, before `clv`; without that read, o0 came back a byte late on the physical 1541. And leave no unread byte-ready between two bytes you read: with o1 skipped, o2 was stale. Code that counts byte-readies without reading (`srv5`'s `wg`, the probe's byte count) is not affected; what it reads after the count is the next byte, not a skipped one.

**Results** (d1b9908, run pr8: the writer as in the code, with no `clv` after the switch to write; 11 writes a drive, 5 on track 1). Start: the data sync's detection against the same sector's DOS block, bytes (negative is earlier). Old gap left: the data stretch less 326 for our block (325 and the `$55`), less 325 for the DOS's; "DOS spread" is the least and most the DOS left behind the other sectors of that track (the track's last sector and the sectors this run wrote before aside).

| Drive | Track/sector | Start | Sync polls, ours / DOS | Old gap left, ours / DOS | DOS spread |
|---|---|---|---|---|---|
| Physical 1541 | 1/3 | −1 | 11 / 11 | 3 / 4 | 3 to 6 |
| Physical 1541 | 1/11 | −2 | 11 / 11 | 6 / 5 | 3 to 6 |
| Physical 1541 | 1/15 | −1 | 8 / 11 | 5 / 4 | 3 to 6 |
| Physical 1541 | 19/0 | −2 | 12 / 12 | 6 / 5 | 1 to 6 |
| Physical 1541 | 19/9 | −2 | 12 / 13 | 4 / 3 | 1 to 6 |
| Physical 1541 | 31/9 | −2 | 15 / 15 | 3 / 3 | 2 to 6 |
| Physical 1541 | 31/3 | −2 | 14 / 15 | 5 / 5 | 2 to 6 |
| Drive A | 1/3 | −1 | 9 / 17 | 9 / 6 | 6 to 8 |
| Drive A | 1/11 | 1 | 11 / 15 | 8 / 8 | 6 to 8 |
| Drive A | 1/15 | 0 | 8 / 14 | 8 / 8 | 6 to 8 |
| Drive A | 19/0 | 0 | 9 / 18 | 19 / 17 | 17 |
| Drive A | 19/9 | 0 | 9 / 18 | 19 / 17 | 17 |
| Drive A | 31/9 | 0 | 10 / 18 | 9 / 9 | 8 to 9 |
| Drive A | 31/3 | 0 | 11 / 18 | 10 / 9 | 8 to 9 |

- Our least left is 3 (physical 1/3 and 31/9), inside the DOS's own spread on those tracks (3 to 6, 2 to 6). Against the same sector's DOS block: physical, 1 byte less (1/3) to 1 more; drive A, the same to 3 more (1/3: 9 against 6).
- An earlier build with a `clv` after the switch to write (e8a44ec, pr7) lost a byte on track 1: that `clv` cleared zone 3's first write-mode byte-ready (26 cycles after the last count's, the switch is 23 to 27 after it), so a sixth `$FF` went out (track 1's sync 14 to 16 polls against 11). It is gone; the table is without it. In zone 3 the switch can still land before or after the next byte-ready (23 to 27 cycles against 26): when after, a read-mode byte-ready is counted as the first `$FF` and the sync is one byte (about 3 polls) shorter, as on 1/7 and 1/15 (8 polls). The block's place does not move (the count fixes it), and 4 `$FF`s are 32 one-bits, far over the 10 a sync needs.
- 1/20, 25/17 and 35/16 are each track's last sector, so the track's tail gap follows them and there is no old gap to count. 35/16 is not on a DOS-rewritten track: its "before" is our own earlier write. 1/7 has no comparison: the probe's map (20 of 21 sectors) missed sector 7 in its "before" on both drives and in its "after" on drive A (the physical after: 6 left). Not explained; the missed sector may be where the map starts.
- The next sector's sync length is unchanged within 2 polls wherever it follows a written block, and the DOS reads all 11 sectors back with error 00 on both drives.
- Our data sync is 8 to 15 polls on both drives; the physical DOS writes 10 to 15, drive A's DOS 14 to 18. With the sync starting in the same place (start 0 or ±1), drive A's DOS block starts and ends 0 to 3 bytes later than ours: our block sits up to 3 bytes earlier there, leaving more of the old gap. Drive A's longer DOS syncs are unexplained; both the DOS and `kr` read our blocks there.
- VICE (`Srv5.test_probe` on e8a44ec, tracks 1, 19, 25, 31): start −1 to −3 bytes, old gap left 9/17/12/10 against 8/17/12/9 for the same sector before the write. Not run without the `clv`.

**What it means.** On the physical 1541 our block ends within a byte of where the DOS's rewrite of the same sector ends, and its sync starts 1 to 2 bytes earlier, out of the 8-to-9-byte header gap. On drive A our sync starts where the DOS's does but is shorter, so our block ends 0 to 3 bytes earlier than the DOS's. On both, what our write leaves of the old gap is inside, or above, the range the DOS itself leaves on the same track. That the tail margin is set by the speed of the drive that formatted the disk is inference, not measured: the table holds for this disk and these drives. How much speed difference the tail margin takes is not measured anywhere: VICE cannot (below).

**Speed sweep under VICE: the read path, not the margin** (`Srv5W305`, `W309`, `W291`, `W315`, `Wob`: `test_write`'s six writes at the given speed by the monitor's `resourceset Drive8RPM`, read back as set; then every written track read whole and the DOS's jobs at 300 rpm, and VICE's saved D64 compared). VICE's rpm and wobble time only its read path (`rotation.c`: in write mode each bit written moves the head one cell, clocked by the zone's divider), so a block written fast is no longer on its track than one written at 300: the sweep cannot show the tail margin. What it shows: finding the header, writing the right sector and the drive's read-back work at 291, 304.5 and 309 rpm and with wobble at frequency 2000, amplitude 300 (VICE's default, under which every other run went, is 75, 200); every neighbour intact and the DOS reads every written sector at 300, the D64 the same. At 315 rpm kr's own read-back fails on 4 of 6 (block wrong, checksum bad): the reader past its proven 291 to 309; the verify fails, so the write would not be reported good. VICE refuses 330 (the resource stays at 300).

## W2 measured: the up-link (2026-11-30)

**The link.** A byte is 4 ATN flips (assert, release, assert, release). One host store to `$DD02` per flip sets ATN and a 2-bit pair on CLK and DATA at once: `$DD00` bits 3 to 5 are 0, so an output bit releases its line and an input bit asserts it (the CIA pin floats high into the 7406). The drive polls ATN (PB bit 7), mirrors ATNA, then reads PB 12 + UD cycles after its poll read, so the read falls after `sil.s`'s DATA glitch (over by 13). No timing is shared: a host stall only slows the link, and ATN flipping keeps the silencers fed. Lab code: `h4.s`'s `fsend` (host tables `UT1`..`UT4`, 4 x 256 bytes, built by the test's `up_tables`), `up5.s` (drive, 256 bytes into the stack page, sent back as a block), `Srv5.test_up`.

**Decode.** PB's outputs (bits 1, 3) read 0, so r1 | r2 << 1 is K | n: n is the four data bits (DATA and CLK at each flip) and K the constant rest (ATN, ATNA, the device jumpers). The byte is (K | n2) ^ hi[n1] with hi[n] = n << 4 ^ K, one `eor abs,x` and no mask; up5 builds hi and the operand at entry (about 400 cycles), holding DATA until it listens, and the host waits for DATA's release before the first flip. Without that handshake the host started while the drive was building its table, and bytes went missing at the start.

**Results** (`Srv5.test_up`, 8 patterns of 256 bytes: a ramp, `$00`, `$FF`, `$55AA`, 4 random; host gaps are UP + 8, 8, 8 and 17 cycles).

| UP1..UP4, UD | Cycles a byte | ms for 325 | Result |
|---|---|---|---|
| 40, 40, 40, 32; 4 | 203.8 | 67.2 | exact |
| 20, 20, 20, 28; 4 | 135.9 | 44.8 | exact |
| 18, 18, 18, 24; 2 | 125.4 | 41.4 | exact |
| 16, 16, 16, 28; 2 | 123.4 | 40.7 | exact |
| 18, 16, 16, 24; 2 | 121.4 | 40.0 | exact |
| 16, 16, 16, 24; 2 | 119.4 | 39.4 | exact |
| 16, 16, 16, 24; 4 | 119.4 | 39.4 | 40 to 51 bytes wrong a pattern (CLK at flip 2, DATA and CLK at flip 3: read after the host's next flip) |

The first decode (with masks) was about 116 drive cycles a byte; the host at 104 lost it entirely. The edge is the drive: its handler per byte is about 96 cycles plus the 7-cycle poll's latency, so the host's 119 leaves about 8 %. The gate (under 40 ms) is met under VICE with no margin to spare.

**On hardware** (`hw4.py --up all`: the session booted as for the reads, then every set above from 20, 20, 20, 28; 4 down, 8 pages each, as `test_up`; fsend's waits poked into the resident h4 per set; then srv5's whole-track reads, QUIT and the DOS back). Physical 1541 (1581 muted) and drive A: every set exact, 64 of 64 pages each, every read after it good, `fails` 0. Worst page per set, physical / drive A, cycles a byte: 20, 20, 20, 28; 4: 137.4 / 137.4. 18, 18, 18, 24; 2: 127.2 / 126.9. 16, 16, 16, 24; 2: 120.9 / 120.4 (39.9 / 39.7 ms for 325 at the PAL clock). The pages spread by up to about 400 cycles (the link is clocked by its edges, so a stretched host gap only slows it). No set failed on hardware, so its edge, and the margin left at the fastest set, are not known: VICE's about 8 % is the only figure. The PAL clock only (System Mode NTSC-50 runs it, see above): at NTSC's 1.023 MHz every host gap is about 3.7 % shorter against the drive's 1 MHz, which the fastest sets may not take; not run. The spread is put down to badlines by inference (no screen-off control run). If hardware wants more room, the lever is to send the 256 data bytes and encode GCR on the drive (about 31 ms at the same rate), at the cost of drive RAM.

**NTSC smoke test** (owner's suggestion, 2026-11-30: one run under VICE and one on hardware at the NTSC clock, to see whether the link breaks on contact). VICE `-ntsc` (the lab prints `MachineVideoStandard`, 2): `test_up` exact for all 8 sets. Hardware with System Mode NTSC (`hw4.py --system NTSC`, put back afterwards): drive A exact for all 8 sets. The physical 1541 was exact for sets 1 to 4, then the up5 LOAD of a later page got a bad frame and the session was lost. A PAL control on the physical drive failed the same way at a similar point, so **the clock is not the cause**: at 1.023 MHz the fastest set stays exact (32 of 32 pages on the physical drive at set 5, 64 of 64 on drive A).

**The physical failure was the rig.** It always came after about 30 to 35 pages, on the first transfer of a page. An IEC edge ring (`hw4.py --ring N --ring-out f`, summarised by `.blocks/iec-ring.py`) measured 165.6 s from the first page's first edge to the failing transfer. With the mute and boot in front, that matches mute81's silence at `COUNT2` 5 (about 170 s): then the 1581 resets into its DOS and answers ATN on a bus the up-link drives with ATN. The control, the same sweep with `--count2 12` (about 460 s): 64 of 64 pages exact at 16, 18, 18, 24; 2, with the reads, QUIT and the DOS back all good. hw4 now defaults to `--count2 15` (about 10 minutes), and refuses an up-sweep page within 10 s of the silence's end; a run that outlasts it counts as a failure (`mute_expired`). In the product this is the silencer's contract (every unsilenced device on the bus breaks the ATN link), not a link margin. Back-to-back short runs (8 pages, reads, the DOS back) both passed with the default: the second run's mute went through inside the first one's window, so the 1581 was answering again (presumably reset by the machine reboot at the end of a run; not checked directly).

## W2 in srv5 (2026-12-01)

**What moved.** Every command (26 bytes) and every LOAD now goes by the up-link: srv5's `rcv` (page 6) replaces the old 2-bit receive, and h4's `sn` sends with W2 (the `-D W2` build; `UT1`..`UT4` at `$C400`, poked by the host after the PRG runs). `rcv` is a self-modified `sta abs,y` with Y counting up to 0 and a `jmp` after it: no stack, so a LOAD may target the stack page. A LOAD's command carries Y's start (-n) and the store's operand (the address less it) ready-made, so `ld0` only copies them (9 bytes less). The command path enters `rcv` with its own operand and continuation.

**Drive RAM.** A write's 325 GCR bytes are split: 240 at `$0100-$01EF` (below the JSRs, idle keeps SP at `$FF`) and 85 at `$0600-$0654`; page 6 above that holds `ld0`, `rcv` and `hi`, flush under `hi` at `$0681` (asserted). Lab stubs LOADed at `$0600` (probe5, 125 bytes; up5) must end below `$0681`; probe5 lost its spin-up wait to fit (the READ before its jump spins the motor; it still turns motor and LED on). A write is two LOADs: 240 bytes to `$0100` (then idle), 85 to `$0600` jumping to `wr`.

**Under VICE** (container): `Srv5.test_up` exact for 8 sets, the new fastest 16, 16, 16, 20 at 115.1 cycles a byte (38.0 ms for 325); 14, 14, 14, 24 stuck, as before. `Srv5.test_boot_and_read`, `Srv5.test_write`, `Srv5Odd.test_write` and `Srv5.test_probe` OK. One bug on the way: `lda $00F0,x` (the write's first 240 bytes, page-crossing on purpose) assembled as zero page,X and wrote zero page; forced absolute.

**On hardware** (`hw4.py --srv 5`, PAL clock). Physical 1541 (1581 muted): the five writes (1/3, 19/0, 25/17, 31/9, 35/16) good with probe5's maps before and after, every written track read whole afterwards with its neighbours intact, `fails` 0. Drive A: the same five writes, `fails` 0. Up sweep (`--up all`, 8 pages a set): on both drives every set exact down to 16, 16, 16, 20 at 117.8 cycles a byte (38.9 ms for 325 at the PAL clock); 14, 14, 14, 24 got a bad frame on its first page on both, as under VICE, and the session is lost after it (the reads behind it fail: the sweep is built to cross the edge). Control: `--up 16,16,16,20 --up-n 28` on the physical drive, 32 of 32 pages exact, then every read, the recalibration, QUIT and the DOS back good, `fails` 0. h4's default stays 16, 18, 18, 24 (about 124 cycles a byte). The margin past 16, 16, 16, 20 is not measured: 14, 14, 14, 24 changes three gaps at once and nothing between was run; a count of the drive's path puts the binding gap at F2 to F3 (UP2: `tax` and the re-poll, 11 cycles) with about 3 cycles to spare at 16. 16, 16, 16, 20 was not run at the NTSC clock (about half a cycle less a gap).

**Contracts and open items (acceptance review, 2026-12-01).** A write is its two LOADs back to back: a $FF record on either means resend both, since a READ (its block lands in the stack page) or `tmo`'s ck/hk stores overwrite the first 240 GCR bytes; resending only the second would write a wrong sector silently. probe5 no longer waits for spin-up (it turns the motor on and maps at once); every map recorded on hardware here was nominal (21 headers and 21 data blocks a map, header gaps 18 to 20 bytes, blocks 326 to 329 plus the track's last gap), so none was taken spinning up. Open for the product: the frame check is a XOR over 26 bytes, and W2's edge failure is systematic (a pair read late, the same bits), so two errors in one frame can cancel and a corrupted LOAD address or jump would pass; the module wants an additive or CRC check, or the margin kept wide enough that errors do not occur.

## R measured: host receive and the rescue (2026-12-01)

**The receive.** srv5 sends with Krill's bit order (`SND_KR`: b1,b3 / b0,b2 / b5 by ATNA,b4 / b7 by ATNA,b6), and h4's `KRS` stores the raw bits and fixes them up in one pass after the ack. The loop costs 4·RG + 16 cycles a byte: 72 at RG 14 (the PAL clock), 76 at RG 15 (the NTSC clock), with the byte count kept in C (`dey`, `cpy #1` in a gap of the loop). RG 13 and 12 corrupt data under VICE. RG 14 at the NTSC clock fails every block, on hardware and under VICE `-ntsc`, so the clock picks the build (`hw4 --system NTSC/PAL-60` builds RG 15; `Srv5Ntsc`). A block's send is about 19.7k to 20k host cycles, including bad lines with the screen on.

**Why a track still took 4 revolutions.** With the interleave at 3, the send must finish within the gap to sector s+3's header. On track 19 VICE's slack is under 0.5 ms, and the physical drive alternated between 3 and 4 revolutions. A send that finishes late misses s+3's header and waits a revolution.

**The rescue.** If the late send still catches s+3's *data* sync, the drive reads that block anyway:
- After every block, `drt` arms `lflag` ($80) and restarts VIA1 T2.
- In `find`, a data sync ($55) seen before any header goes to the reader. At the end, `rsc` accepts the block only if all of these hold:
  - T2 has not run out;
  - the elapsed time is inside a window for the zone (TL to TH, in units of 256 cycles: 2.5 to 3.5 slots of 200 ms/(NS+1) to 200 ms/NS);
  - the last sector was 17 or lower;
  - s+3 is still wanted.
- The lower bound is insurance. By arithmetic, s+2's data sync comes about a slot and a header after `drt`, which a send of about two slots cannot reach. The bound costs nothing.
- An accepted block goes out with the sector field marked (`| $40`) and a stale header checksum: the previous header's.
- The host takes a mark only as the drive makes it: the previous record is sector s−3 with the same header checksum. The checksum then becomes None. Anything else stays sector ≥ $40 and every check rejects it, so a bit error on the wire cannot turn a normal block into an unchecked one.
- A rejected rescue resets `ck` (`rx` goes by `ck0`). Otherwise a later timeout's $FF record would report the dropped block's checksum as the head's track.
- `lflag` is only ever 0, 1 or $80. Every disarm stores 0. `nh`'s `asl` is a test, and only $80 can reach it. An earlier shifted disarm walked a stray 1 up to $80 after seven failed header matches. The wrong-hk write then looped forever, and a read could have armed a false rescue.
- Cost: 19 bytes of zero page at $40 (N3, `rd_perm(s)` to `rd_perm(s+3)`), three vars at $e9 to $eb, and the density tables moved into gaps in `KR_PAGE`.

**Evidence.**
- *VICE* (container):
  - Srv5 read, write and probe, Odd write, Wob write and `-ntsc` Srv5Ntsc are OK.
  - With h4 waking late before each block (`SLOW`, lab): at 200 and 250, track 19 takes 31.6 ms a block with 14 to 16 of 19 sectors rescued, every block's data checked. At 300 the send is past the data sync, so the plain path runs at 43 ms.
  - At 2000 to 2200, s+4's data block arrives and the window drops it (steps of 4 and 5 slots).
  - Each zone's accept path is exercised, and each class asserts that its track rescued, with every block's data checked:
    - Srv5Late, SLOW 200: track 19 (zone 2), 14 to 16 rescued.
    - Srv5Late25, SLOW 450: track 25 (zone 1), 12 of 18.
    - Srv5Late31, SLOW 650: track 31 (zone 0), 12 of 17.
  - Zone 3 (tracks 1 to 17) never rescues at any SLOW: it runs at a step of 4 (about 38 ms a block under VICE), because the send exceeds 3 slots there. Its window entries are untested and unreachable today.
  - The window shifted a slot later (`RWIN=41`, Srv5LateMut, and earlier Srv5M2150 and Srv5M2200) takes s+4 as s+3. The lab's pattern compare catches it: "first bad: sector 5", track 19 bad blocks. Srv5LateMut passes only if that failure happens.
  - No mutation covers T2 expiry, the want check or the `cpy #$33` bound.
  - The build asserts each zone's window against 2, 3 and 4 slots.
- *Physical PAL 1541*, the `--put-only` rig, 10 track passes (19, 25, 31, 19, 19, 25, 19, 19, 31, 19), 0 failures, the DOS back afterwards:

  | Track | ms a block | Revolutions | Rescued per pass |
  |---|---|---|---|
  | 19 | 31.2 to 31.7 | 3 | 8 to 14 of 19 |
  | 25 | 34.7 | 3.1 | none |
  | 31 | 35.1 to 35.3 | 3 | none |

- `make test-host`: 1061 OK.

**Gate.** On hardware with the screen on:
- Track 19 (zone 2) holds 3 revolutions by the rescue.
- Track 25 (zone 1) holds 3.1 revolutions without it: its send fits.
- Track 31 (zone 0) holds 3.

Only these three tracks were measured.

**The identity contract (for the module).** A rescued block carries no sector id. 1541 data has none, and its header checksum is stale. Its identity rests on the drive's timing window and the host's chain check. On a real disk the product's check is only the data XOR, so a wrong window would deliver a wrong sector silently. The window must stay asserted against the slot bounds, and the module keeps the chain check. The host must want only real sectors of the track: the drive does not check the want set, and wanting a sector past the track's end can now return a mislabeled block where it used to time out.

**Not covered:**
- Tracks 1 to 17 (21 sectors) were not run on hardware with the rescue. Under VICE, track 1 is still about 4 revolutions (40.5 ms a block).
- Drive A: its image upload is a POST, and after a System Mode toggle the firmware drops request bodies until a power cycle.

**NTSC on hardware (2026-12-02).** Physical 1541, `hw4 --system NTSC --put-only` (RG 15; System Mode put back), 11 track passes, 0 failures, the DOS back afterwards.
- Send: 21.0k to 21.5k cycles at the NTSC clock, about 20.5 to 21.0 ms. PAL's is 20.0 to 20.3 ms.

| Track | ms a block | Revolutions | Rescued |
|---|---|---|---|
| 19 (four passes) | 38.1 to 45.6 | 3.6 to 4.3 | 8 to 10 of 19 |
| 25 | 36.0 | 3.2 | none |
| 31 | 36.4 to 36.7 | 3.1 | none |
| 12, 5 (zone 3, first hardware figure) | 40.1, 40.6 | 4.2 | none |

- The extra half-millisecond puts track 19's send at the edge of the rescue's reach, so it rescues some blocks and loses a revolution on others.
- **NTSC cannot be trimmed to 75 cycles a byte.** Making any one of the four reads a plain `abs` (an 18-cycle gap, 17.6 µs) corrupts under VICE `-ntsc` at every position. With PAL's RG 13 (17.25 µs) failing and RG 14 (18.27 µs) working, the drive needs 17.6 to 18.27 µs a bit pair. At the NTSC clock that is 19 cycles a gap, so 76 cycles a byte is the floor.
- So NTSC pays about 2.5% a byte, plus its extra bad lines. Its zone 2 stays between 3 and 4 revolutions unless the send gets shorter some other way.
- The owner's machine runs the PAL clock (NTSC-50).

**Firmware note (rig).** After a System Mode toggle, the Ultimate (firmware 1.1.0) lost request bodies: `run_prg` answered ok and loaded nothing, and a POST `writemem` wrote nothing or answered 404. hw4 now loads h4 itself (writemem, a read-back, RUN typed into the keyboard buffer). `writemem` falls back to 128-byte PUTs, and `--put-only` sends PUTs only.

## srv81 measured: the 1581 (2026-12-02)

**Design.** `experiments/gcr/srv81.s` puts srv5's wire on a 1581: the same W2 ATN up-link for commands, the same KRS byte send, h4 on the host. There is no GCR on a 1581 (MFM, a 1770 controller), so the drive does not decode anything itself. It uses the ROM's READ job:
- One READ job per side per command, into buffer 8 (`$0B00`). The ROM's controller reads the whole side (20 sectors of 256 bytes) into its track cache; every other sector of that side is sent straight from the cache page the ROM's hit path copies from: `($8C) + (s mod 20)`. The side is forgotten at each command, so a new command always issues a fresh job.
- The DOS's buffer table lives at `$01F1-$01F9` (the top of the stack page): srv81 keeps the DOS's S.
- After `MOTOFFI` the DOS's drive state (`$26`) is cleared, as Krill does; otherwise the next READ waits on the 1770 forever.
- The ROM's READ takes any sector number: srv81 refuses 40 and up with an `$FF` record (hk 2), so the only-real-sectors contract below holds on the 1581 by the drive, not just the host.
- The ATN acknowledge on a 1581 is an enable, so the up-link watches line states only. The send is padded for the 2 MHz CPU.
- A cache hit carries no per-sector status: the job's status covers the side.
- The block checksum `ck` is folded into the send loop (no separate pass).
- A dirty track cache (`$87` bit 7: writes the disk lacks) is written back by the controller before it changes track (`$C11D`), but not by a reset, and srv81 ends by one (QUIT is `jmp ($FFFC)`; the C64's reset line does the same). So srv81 starts with the ROM's `TRKWRT` job (`$A2`) on the cached track (`$1F`, 0-based) when the cache is dirty: 14 bytes; a clean cache costs a `bpl`. A session start can then wait a track write: the host retries it.
- Only a fully read side is served from the cache. The ROM's fill loop (`$C95B-$C9DB`) checks the 1770 after every sector and leaves at the first error with it; only the all-good exit marks the cache valid (`$95` the track, `$97` the side), every job error marks it invalid (`$CDCC`: `$95 = $80`), and a hit needs both to match (`$CF51`). A bad sector therefore fails its side's job: srv81 sends the `$FF` record with the job's status and ends the command (the side's sectors before it in the command were already sent). These routines are byte-identical in the stock ROM and the FNX-1591's.

**The 5 ms that was the host's.** The first version ran at 25.4 ms a block. A lab build with `TGO` (h4 timing every block) showed the send itself at 19.7k to 20k cycles and 4.6k to 5.4k cycles after it: h4's U2 pass, 18 cycles a byte after the ack, made so the 1541 could start reading its next sector. The 1581 has its whole side in RAM, so the pass is pure loss. Now the drive's port tables are U-encoded (`tabs81`: `LO/HI[x]` from `rd_perm(U[x])`), so the wire word is the byte itself apart from the host's port constant `iob`, and h4 `-D RAW` removes `iob` inside the loop (`eor #iob << 2` in the r2→r3 wait slot, the same 4 cycles). A byte lands clean: no pass, no U2 lookups for the data, ck, hk or the sector. Srv81Tgo: send 19.7k to 20.0k cycles, after 0 to 256. The rest is the wire (72 cycles a byte at RG 14).

**Evidence.**
- *VICE* (container): Srv81, Srv81Tgo (lab), Srv81Ntsc under `-ntsc` (RG 15; 21.7 ms a block by the PAL clock, 20.9 ms real), and Srv5.test_write (h4 without RAW, the 1541 path unchanged) OK. Srv81 also reads sides mixed in one command (`19, 20, 0, 39, 21, 1` on track 79: a job at each change of side, the cache between). `Srv81.test_dirty_cache`: a WRITE job, then the cached page changed and `$87` set by hand (a WRITE job itself writes through and leaves `$87` 0), srv81 started and QUIT; the image then holds the changed page (4 of 4 in parallel), and without the `TRKWRT` it holds the WRITE's (the control fails). VICE puts a 1581's writes into the image file only at its next track change, so the image is read after QUIT. VICE cannot test a bad sector: its 1581 builds every MFM track with good CRCs and ignores a D81's error bytes (`src/drive/iec/fdd.c`).
- *Hardware*, `hw4 --srv 81 --put-only`, System Mode NTSC-50 (PAL clock), screen on, tracks 1, 39, 40, 41 and 80, both sides, all 0 failures, 20.4 ms a block on each side; sector 40 refused; the DOS answers after QUIT:

  | Drive | Bus | Image | ms a block |
  |---|---|---|---|
  | Ultimate drive B, stock 1581 ROM (`--mount-b --b-blank`) | Internal | blank D81 created on the SD | 20.36 to 20.40 |
  | Ultimate drive B (`--mount-b`) | Internal | random D81 | 20.4 |
  | FNX-1591, JiffyDOS 6.0 ROM, bus 10, the physical 1541 attached but off | External | its own disk | 20.36 to 20.40 |

- A side of 20 blocks takes 0.41 s, a track (40 blocks, 10 KB) 0.82 s: about 12.5 KB/s with the screen on.
- For scale only: the rig's JiffyDOS `U1` reference reads on the FNX took 5.2 to 5.4 s a track (one sector per command from a BASIC-level script, so not a LOAD comparison).
- **JiffyDOS baseline, the same FNX (2026-12-02, `hw4 --jload '$' --jtest 78`, NTSC-50):** the KERNAL's LOAD (JiffyDOS in the C64 and the drive) of a 79-block file of random bytes the DOS wrote (19,966 bytes, compared whole each time), timed by CIA2's timers as a 32-bit cycle counter (JiffyDOS holds IRQs off, so the jiffy clock stands still): 3.06, 3.08, 3.36 and 3.38 s, **38.8 to 42.8 ms a block, 5.8 to 6.4 KB/s**. That includes opening the file (a directory `LOAD "$"` alone is 0.55 s, so the search is a part of it) and following the chain. srv81 moves sectors at 20.4 ms a block, about twice as fast, but it reads sectors it is told, not a file: the like-for-like comparison is the kernel module's file read in the head-to-head. The gate (faster than JiffyDOS on the FNX) holds for the wire; the module must keep it.
- **Varied data on the FNX (2026-12-02):** srv81 read track 39, where the DOS had written the test file (40 sectors of random bytes, the file then scratched), and track 40 (directory and BAM): every block equal to the DOS's `U1` read, 20.36 to 20.40 ms a block.
- **The dirty cache on hardware (2026-12-02, `hw4 --srv 81 --seq 1,80 --jtest 78`):** the DOS wrote the test file with no flush after it, srv81's session read tracks 1 and 80, QUIT reset the drive; the directory then held the file and its LOAD compared whole. A positive run only: the control is VICE's (above) and the FNX's own `N0` (hardware-notes, 2026-12-02), whose header and BAM a reset dropped from the track cache.

**Not covered.** NTSC on hardware for the 1581; a bad sector on a real disk (the ROM reading above is the evidence); a hardware control for the dirty-cache flush (srv81 without it); the kernel module path. On drive B the DOS write of the test file did not finish in 600 s (cause not found; the firmware's drive B write path is suspect, see hardware-notes).

**Further speed (deferred).** The 2 MHz drive could feed a shorter host gap than RG 14, but its heaviest gap (after q4: `dex`/`bne`, `ldy`, the ck `eor` and the `LO` fetch) leaves about 7 µs at RG 14, so a faster send needs the drive loop rebuilt. Not needed for the goal: about twice JiffyDOS's LOAD on the same drive (above).

## The module measured (2026-12-05)

`fast2.km` (`src/mod/fast2.s`, 3,174 bytes, 18 pages of the pool loaded) covers the 1581 only so far: K1 (a block a command over the CLK/DATA window, 33 windows of 8 bytes), K2 (read-ahead into its own 7-page store while reads stay sequential, a batch sent straight from the track cache, the next side filled by U1 early) and K3a (per-block writes by a write program in a drive buffer). The 1541 path (srv5) is not in the module.

**Clock.** Times below are wire times: the bench's `zeros` writes `$D020` before and after each command, and the debug stream stamps both to the cycle. The jiffy clock that earlier figures came from stops while interrupts are off, which both paths do for different lengths of time: it put the std path's 40-block rewrite at 37 s (139 s on the wire) and a fast2 build that waited with interrupts off at 10 s (155 s). Earlier commit messages on this branch that compare writes by the jiffy clock (hf38-hf40: "4 times slower") are wrong.

**Hardware** (FNX-1591 on bus 10, NTSC-50, `JIFFY=1` kernel, screen on; `tests/fast2_hw.py --stream --wr --reps 2 --blocks 40 --wquiet 300`, hf38-hf41):

| | std (kernel, JiffyDOS) | fast2 |
|---|---|---|
| sequential read, ms a block (40-block file less a 1-block file) | 237 | 57 |
| rewrite of the 40-block file | 139.2 s | 155.2 to 156.0 s (the cache write, the WRITE job), 168.4 s (TRKWRT) |
| `cp /bin/as /mnt/as2` (30 blocks, from the boot drive) | 124.4 s | 113.5 to 126.1 s |

Every read-back right (sum 40163 on both paths); hf41: 654 blocks through fast2, 1 fell back (a read's checksum, the std path read it right).

- **Reads** are about 4.2 times the kernel's JiffyDOS path, but 57 ms a block is not yet the gate: JiffyDOS's own `LOAD` on this drive is 38.8 to 42.8 ms (srv81, above), the lab wire 20.4. The difference is the kernel's per-block cost and the module's command per batch; where it goes is the next profile (`--hist`).
- **Writes** cost about 3.5 s a block on both paths, and nothing about the 1581 explains that yet. The drive turns at 300 rpm: a side is 200 ms a revolution, a whole cached track written back about 0.4 s, a step a few ms. c64fs touches three tracks for a block of `zeros` (the data, the bitmap, the inode: the ring shows 10/19, 1/1, 4/19 in turn), and a 1581 writes its cached track back each time the head leaves it, but three write-backs and three side reads come to about 1.8 s, not 3.5. So the cost is in our stack (how many bus operations a block takes, and what each waits for), not a ceiling of the drive or of MFM. What is known (hf41): fast2 makes about 3.7 calls a block of `zeros` (147 for 40 blocks, reads and writes); its write calls wait with interrupts on, so its jiffy ring is close to true for them: 1.13 s for the data block on track 10 (after the head was on track 4: a write-back and a side read), 0.33 s each for the bitmap (track 1) and inode (track 4) writes. That is 1.8 s of the 3.9 s on the wire; the other 2 s (the reads, the kernel) is not yet placed. A control by the DOS's own write on the FNX did not run: its disk is our c64fs volume, and the DOS refuses a file write there (67, its BAM is not a CBM one). Next: count and time every bus operation of a one-block write on the wire (the debug stream's ATN periods, as for reads) and the drive's jobs under VICE. Until that is known, K3b (batching by track) is a guess at the fix.
- **Which write.** On the wire the cache write, the WRITE job (`$90`) and TRKWRT write-through cost the same within 10%. The module keeps the cache write: it is the ROM's own (`$CF8A-$CF96`: refused if `$01FA`, DETWP's status, is set; copied into `CACHE + sct mod 20`; `$87` bit 7 set), so the drive is left as the kernel's U2 leaves it, and it is the one that gains from track batches. A reset or power-off before the head leaves the track loses the block, as it loses a U2 block (hardware-notes, 2026-12-02); a flush at `umount` would close that for both paths (owner's call).

**VICE** (`tests.fast2_vice.Fast2D81`, PAL, stock 1581 ROM): `test_read_through_fast2` (byte-exact, the batch counters), `test_write_protected` (a read-only D81: std and fast2 both fail the cp with an error, no hang, reads after it right, the image unchanged), `test_power_off_after_write` (after a one-block echo `$87` reads `$80` on both paths; every copy on the image after VICE quits without `umount`; after a 30-block cp std left `$80` and fast2 `$00` on the same track and side, the cache moved by fast2's reads: cleaner, not a regression).

**Open.**
- The 1541 (srv5) in the module, needed before v1 can go for the 1541.
- The read gate: 57 ms a block against JiffyDOS `LOAD`'s 39 to 43.
- The checks are weak: a read's `ck` is an `adc` sum of trk, sct and the block, a write's check byte a rotate of the running xor. Neither is a CRC (one wire error a few hundred blocks under harness DMA was caught, hf41).
- The drive program's wait for go (`d_g`) has no timeout of its own: the drive goes home only when the host lets the window lapse.
- A drive reset alone (not the C64's) leaves the module's state for that drive stale until the next failure falls back.
- The probe takes a 1581 by `$A6E9` reading `'8'` (as Krill's installer asks) and then wants d81.km's mapping (block 39 to track 1 sector 39); anything else keeps the kernel's path. A drive that answers `'8'` there and is not a 1581 is not handled.
- 18 pages of the pool while loaded.

## With the write-back cache (2026-12-06)

The kernel's write-back block cache (`feat/writeback`, a port of upstream 6d45c40 with an epoch guard and a flush at exit; merged into this branch at 37edc6c) changes the write numbers above for both paths: a dirty block is written once, on eviction, idle, close of a written file, exit, `sync` or umount, so c64fs's bitmap and inode blocks stop going to the disk on every data block. `fast2.km` itself is unchanged (3,174 bytes).

**Hardware** (the same rig and kernel build as above; `tests/fast2_hw.py --wr --stream`, 136-block `/z`, `--reps 2`, tip e9abc85; wire times):

| | std (kernel, JiffyDOS) | fast2 |
|---|---|---|
| sequential read, ms a block (136-block file less a 1-block file) | 169.6 | 57.6 |
| rewrite of the 136-block file | 79.4 s (0.58 s a block) | 55.5 s (0.41 s a block) |
| `cp /bin/as /mnt/as2` (30 blocks, from the boot drive) | 55.1 s | 52.5 s |

Against the 40-block table: a block rewritten costs 0.58 s on std (3.5 s before) and 0.41 s on fast2 (3.9 to 4.2 s before); fast2 now writes faster than std. Every read-back right (sum 40163); 667 blocks through fast2, none fell back (an earlier run of the same build without `--stream`: 669, 1 fell back on a read's checksum, as in hf41). The `cp` is now bound by reading `/bin/as` from the boot drive (std on both rows), not by the 1581. Std's read is 170 ms a block here against 237 above (a different file length; not explained further).

**Under VICE** (`BREADBIN_FAST_BENCH=1 tests.fast2_vice.Fast2D81`, PAL, emulated s): `cp /mnt/as /mnt/b` with fast2, 112.5 s before the merge, 55.3 s after. Both `cp` to `/dev/null` rows are about 4 s slower after the merge (std 40.7 to 44.8, fast2 20.6 to 24.6): the same amount on both paths, so per command, not per block. Explained and fixed (below): it was the boot disk's layout, not the cache.

**The 4 s (2026-12-11).** Not a write and not `bflush`: four more block reads from the boot drive (a stock 1541, about 1 s each), all for opening `/dev/null`, and no `bwrite` or `iec_write` in either build. The merge added `/bin/sync`, one more inode ahead of `/dev`, so `/dev`'s inode and `null`'s fell in two inode blocks (87 and 89, four to a block). `cp` looks its target up twice; with one block more the six buffers no longer held the first lookup's blocks for the second, so one extra block cost four reads. VICE, real speed, stock ROMs, `cp /mnt/as /dev/null` from a 1581 (std path) with a tracepoint on each block read:

| build | reads | emulated s |
|---|---|---|
| before the merge (b5e3ff0) | 43 | 34.6, 34.6, 34.7 |
| after it (37edc6c) | 47 | 38.8, 38.4, 38.6 |
| before it, plus a `/bin/sync` | 47 | 38.9, 38.6 |
| after it, the idle loop's `bflush` a `nop` | 47 | 39.0, 38.8 |
| the same, and without `/bin/sync` | 43 | 34.6, 34.5 |
| main (dc87032) | 47 | 38.6, 38.9, 38.7 |
| main with the fix | 43 | 34.6, 34.5 |

(The bench before this timed `clear` too, about 6 s in every build.) The fix is in `tools/mkimage.py`: `/dev` and its nodes start on an inode block of their own. The kernel is unchanged; a disk already in use keeps its layout. The profile's thousands of `bflush` hits are the idle loop at the prompt with nothing changed.

**Against the outside yardstick** (informal: a different measure). 57.6 ms a block of 254 data bytes is about 4,400 B/s through `cp` and c64fs; std is about 1,500. The table above has the 1581 with JiffyDOS at 6,515 B/s for a KERNAL `LOAD` of a 177-block file, which c64fs cannot hold (140 blocks at most). Not a like-for-like row until a `LOAD`-shaped measure exists.

## Standalone loader (lane B, 2026-12-06)

M1a of the KERNAL-first plan (`fast2-triage-2026-12-06.md`, day 1): a PRG for a stock C64 KERNAL and a stock 1541 that boots srv5, reads a file with srv5 and RUNs it. Lab code: `experiments/gcr/ld.s` (it includes `h4.s` with `LDR`, `BHOOK`, `W2`, `KRS`), `experiments/gcr/ldtool.py` (the build and a D64), `test_gcr_write.Ld*` (VICE). Nothing in the kernel or the module changed.

**What it does.** `LOAD"LD",8,1` and `RUN` (VICE's autostart). The transient part, at `$0801` and overwritten by the file later: moves the resident part up (to `$BB00`-`$BD00` by the file's size, up to `$C9FF`; BASIC is banked out while it runs), times a frame on CIA 2 (raster line 48 to 48) and takes RG 14 at 19,200 to 19,967 cycles, else patches h4's four receive reads to RG 15 (ldtool checks the patched code against an RG 15 build), builds h4's up-link tables at `$CA00`-`$CDFF`, then by the KERNAL: `OPEN 15,8,15`, `M-R $12` for the disk ID (`$12/13` against the last header's `$16/17`), `M-W` of boot.s to `$0500` in 32-byte pieces, `M-E` (no `CLOSE`: no ATN until the session). Then h4's `pboot` streams kr's tables and srv5 as one record stream (srv5's first JSR is an RTS) and a session starts. The resident part reads track by track: one READ a track for every block of the file there (M1a's stub of lane A's interface: the wanted set comes from the T/S chain ldtool embedded), up to 8 commands a track. h4 calls `acc` after each record (`BHOOK`: the block stays raw, no U2 pass): the header checksum (or srv5's rescue mark as `Srv4.parse` takes it), the sector wanted, its link the chain's next block (or 0 and the last byte), block 0's load address, the XOR of the 256 bytes against the drive's checksum; the bytes are decoded straight to their place (24 cycles a byte). Then QUIT, the KERNAL's state back (CIA 1 timer A from `$02A6`, `$DD00`/`$DD02` as found, `CLALL`; VIC registers are never touched, the screen stays on), a wait for the DOS, BASIC's end pointers as `LOAD` sets them, `RUN`. A failure (a KERNAL call or the ID: rst 1; no "up" from boot.s: 2; no session after three starts: 3; a track after 8 commands: 4) falls back: QUIT if srv5 was streamed, the KERNAL's state back, the DOS probed (the ATN probe below), then the KERNAL's `LOAD` of the same file and its RUN. If the DOS does not answer the probe, the KERNAL's `LOAD` is not tried (its handshake has no timeout and would hang): LD ends at READY after a NEW, and the drive needs a reset. The DOS not back after a complete fast read (5) ends at READY with the file in place and BASIC's pointers set, not RUN. Tested: 3 (`test_no_session`: srv5's start left out of the stream; ends at READY, NEW, no hang) and 4 (`test_fallback`); 1, 2 and 5 are not. Review findings fixed 2026-12-06: the session retries looped for ever (h4's `pss` returns X=0), the fallback could enter the KERNAL's LISTEN with srv5 still running.

**The DOS after QUIT.** The KERNAL's `LISTEN` hung there under VICE: an ATN that falls while the drive resets is an edge its DOS never sees, the 1541's ATN acknowledge holds DATA in hardware, and the KERNAL waits for DATA's release with no timeout. The loader probes for itself: ATN and CLK held 1 ms, DATA must be held; CLK released, the DOS's ATN service releases DATA within about 6 ms; ATN released either way, so each try is a fresh edge (250 tries, about 7 s). Anything that resets a drive and then calls the KERNAL needs the same care.

**Measured** (VICE in the container, stock ROMs, warp, screen on; CIA 2's 32-bit cycle count, emulated seconds; every byte compared with the file after the fast load and again after the KERNAL's `LOAD`, which runs in the same session on the zeroed area; `X` then RUNs):

| | X 120 blocks, tracks 17-12 (zone 3), PAL | the same, NTSC (`-ntsc`, RG 15 picked) | X 177 blocks, tracks 24-33 (zones 2, 1, 0), PAL |
|---|---|---|---|
| boot: `M-W`, `M-E`, the stream, the session | 2.23 s | 2.17 s | 2.23 s |
| read | 5.67 s: 47.3 ms a block, 5,358 B/s | 5.74 s: 47.8 ms, 5,293 B/s | 7.63 s: 43.1 ms, 5,883 B/s |
| steady ms a block within a track (first record to last) | 38.6 (4 revolutions) | 37.1 to 39.5 | 31.6 (24), 34.6 (25-30), 35.2 (31-32): 3 revolutions |
| QUIT and the DOS back | 1.16 s | 1.15 s | 1.59 s |
| total, boot to RUN | 9.06 s, 3,354 B/s | 9.06 s, 3,352 B/s | 11.45 s, 3,918 B/s |
| the KERNAL's `LOAD` of X | 77.1 s, 394 B/s | 76.6 s, 396 B/s | 116.6 s, 385 B/s |
| LD's read / total against it | 13.6× / 8.5× | 13.4× / 8.5× | 15.3× / 10.2× |

One command a track, no block rejected, no rescue (`nres` 0); the hook costs no revolution against the lab's srv5 figures (zone 3 about 38 ms, 4 revolutions). The read's average sits above the steady rate by the first block of each track (the seek, the session start, the wait for the first wanted header). `Ld.test_run` and `LdNtsc.test_run` are the product build (nothing poked: autostart to X's RUN); `Ld.test_fallback` gives the loader a wrong sector for the last block: 8 READs of that track reject it and the one that links to it (16 rejects), then QUIT, the KERNAL's `LOAD`, RUN, memory right (rst 4).

**What the numbers leave out.** LD itself is a 22 to 24-block PRG (566 bytes of transient code, boot.s 118, srv5's stream 1,770, the resident part 3.1 to 3.6 K: h4 1,849 with U and a 256-byte U2 that ships as zeros, the loader's own 876, the chain 2 bytes a block), and the KERNAL loads it at about 390 B/s: about 15 s before the table's first row. Counted from `LOAD"LD"`, 120 blocks take about 24 s against 77 (3.2×), 177 about 26.5 s against 117 (4.4×). Shrinking LD (a small first stage, no unused h4 entries, U2 built at run time) is the next lever, before any wire work.

**Contracts and limits.**
- The up-link is ATN, so drive 8 must be alone on the bus or every other device silenced; the loader does not silence anything (the VICE runs have drive 8 only). A silencer (sil.s, sil81.s) before the boot is the missing piece for a real bus. Lane H: LD now probes the bus first and falls back (rst 11) when another device answers.
- Interrupts are off from the boot to QUIT, so the jiffy clock stops for about 8 s; the KERNAL's timer is restarted, not corrected. CIA 2's timers keep running and its interrupt mask is cleared (RS-232 unused). The file must end below the resident part (`$BB00` at 177 blocks; ldtool refuses otherwise), and `$CA00`-`$CFFF` is used.
- No stop-offset learning (the Seeker): the drive count is the track, as srv5 keeps it from the DOS's `$22`. The physical 1541's stop offset (hardware-notes) would show as `$FF` records and then the fallback.
- The checks are an XOR and the chain, not a CRC; the disk ID comes from the DOS's own memory (a disk swapped between the LOAD of LD and its run is not caught).
- Not run: hardware (the physical 1541, drive A; this lane was VICE only), JiffyDOS ROMs, a bus with a second device, sprites, a file at an address other than `$0801` (that path jumps to READY instead of RUN).

## Chain read (loader lane A, 2026-12-06)

**The question.** How fast can a whole file, a T/S chain, be loaded through srv5 as it is (a set of sectors on one track, read in arrival order; no drive change)? The target is a `LOAD"X",8,1:RUN` loader on a stock KERNAL. Lab: `experiments/gcr/chainload.py` (the algorithm, written for a 6502 port), `d64lay.py` (a D64 laid out by the DOS's rule at any interleave), `test_chain.py` (host tests; one VICE class an interleave, `ChainK3`, `ChainK4`, `ChainK5`, `ChainK10`).

**The layout tool.** `d64lay.Disk.add(name, data, k)` allocates as the 1541 DOS does, the way VICE's `c1541` writes it:
- The first block goes on the free track nearest 18 (17 before 19), at its first free sector.
- On the same track the next sector is s + k. When that passes the end it wraps, less the track's sector count and then one more if the result is above 0. If that sector is taken, the next free one upward.
- A full track moves one further from 18 with the sector carried; past track 1 or 35, the other side starts next to 18 at 0 + k.
- At k = 10 its chains equal `c1541`'s on nine multi-file cases (`D64LayC1541`): track and side changes, shared tracks, a full disk. Other interleaves use the same rule; no tool here writes them for a cross-check (cc1541 is not installed).

**The algorithm** (`chainload.ChainLoad`; its state is about 100 bytes, listed in the module's header):
1. **Learn.** The first command asks for the file's first block alone (the directory's T/S). Its load address fixes where every block goes: block j's 254 bytes at LOAD − 2 + 254 j, no buffer.
2. **Predict.** From the anchor (the chain's next T/S, known by a link) and its index J, run the DOS's rule at interleave K over the sectors already accepted and the ones known to be another file's. That gives up to min(free sectors, N − J) predicted sectors, each with an index. Ask for all of them in one command. K starts at 10 and is learnt from the first pair of blocks on one track (the smallest k that takes the DOS from the first to the second).
3. **Place.** Each delivered block goes straight to its predicted index; nothing is accepted yet. The guards:
   - Only the file's last block (link track 0) may go at index N − 1, and nothing goes past it, so no byte is ever written past the file's end. The exception is the anchor itself: its identity is the chain's, and a directory count that is too short grows from it, one block a command.
   - A rescued block (no sector id of its own: the identity contract under "R measured") is placed only when its own link agrees with the prediction: the next predicted sector, another track when it is the track's last predicted block, or the end when it is the file's last.
4. **Walk.** From the anchor: accept the block at the walk's index only if its sector is the one the previous block's link named. Then follow its link. A loop on a track, a link off the track, more blocks on a track than sectors, or a chain running past the top of memory is a failure. On a track the file shares, the walk marks what the DOS skipped between two links (with K known) as another file's, and the next prediction leaves it out.
5. **Re-ask.** What the walk did not reach is predicted again from the walk's anchor and asked again, keeping the blocks that are already in their right place. A link to another track starts that track. MAXCMD = 6 commands a track, then failure (the product falls back to the DOS).

The host tests (`ChainUnit`, against `chainload.FakeDrive`, a rotation model) cover:
- Every interleave from 1 to 11 is byte-exact, at one command a track plus the learning one.
- Rescued blocks that are really the next sector are dropped by their links and asked again, and the file is still exact.
- A directory count 30 short, 1 short, 1 long and 40 long: the file is exact, and not a byte is written before or after it.
- A loop on one track, and one across tracks, fail.
- A track shared with another file is learnt.

**Measured.** VICE PAL, stock ROMs, screen on (`ChainK*` on 5d64b43, 210 to 218 s each, three at once).
- Timing: emulated cycles by the monitor's stopwatch, from h4's `prd` (the session start, the command) to a breakpoint at `dn`, summed over the commands.
- The emulator stands still between commands, so the host's planning counts as nothing (about 21 `dos_next` steps a track: a few thousand cycles on the 6502, at most a slot).
- The drive is booted once (DOS read of 18, boot, the streams, a session; not timed).
- Each file: the directory block (18/1) by one command, then the file.
- The disk: a one-block stub at 35/16 (VICE autostarts it), then BIG (177 blocks, tracks 17 to 9), SMALL (40, tracks 19 to 21) and MIX (60, from SMALL's last track 21 to 24, so track 21 is shared), at interleave k.
- Every byte compared. Bytes a second count the PRG's bytes, the load address included (BIG 44,958, SMALL 10,160, MIX 15,140).

| k | BIG: ms a block / B/s | SMALL | MIX (shared track) | commands BIG / SMALL / MIX |
|---|---|---|---|---|
| 3 | 43.9 / 5,782 | 45.8 / 5,542 | 52.4 / 4,819 | 10 / 4 / 7 |
| 4 | 43.3 / 5,862 | 46.1 / 5,513 | 45.7 / 5,523 | 10 / 4 / 6 |
| 5 | **43.2 / 5,883** | 46.3 / 5,480 | 47.1 / 5,355 | 10 / 4 / 6 |
| 10 (stock) | 43.9 / 5,782 | **45.0 / 5,640** | 47.3 / 5,336 | 10 / 4 / 5 |

- **Whole tracks do not depend on the interleave.** BIG's eight full tracks took the same time to the tenth of a millisecond at every k: 838 ms for the first track's 20 blocks, 860 to 910 for 21. The set read takes the sectors in the drive's own order whatever the chain's order is. SMALL's and MIX's full tracks did the same (631 and 681 ms).
- **The interleave shows only on partial tracks.** These are a file's last track (BIG's 9 blocks on track 9: 615 ms at k 3 and 10, 509 at 4, 481 at 5) and shared ones.
  - In zone 3 the drive steps 4 slots a block ("R measured"). k = 3 puts the file's sectors 3 apart, so every other one is missed and waits; k ≥ 4 fits.
  - MIX's shared track 21 at k = 3 took three commands: the prediction ran into SMALL's sectors twice before the walk had marked them. At k 4 and 5 it took two, at k = 10 one, because SMALL's two sectors there come after MIX's 17 in the predicted order.
- **Best interleave: 4 or 5,** the drive's step in zone 3 (3 would suit zones 0 to 2 when the rescue holds). It is worth 1 to 2% on a 177-block file. Stock 10 costs little: the loader does not need a re-laid disk.
- **Against the session's ceiling.** Zone 3 at 4 slots a block is 38.1 ms a block (21 blocks in 4 revolutions), 6,050 B/s ("Acceptance", the lab line). BIG reaches 43.2 to 43.9, 87 to 88% of it. Where the rest goes, per full track (60 to 110 ms over the 800 of 4 revolutions):
  - srv5's seek, about 61 ms a track: two 10 ms half-steps and 41 ms to settle (`srv5.s` `seek`).
  - The wait for the first wanted header, up to a slot.
  - The command, about 7 ms: the 4 ms session start (`h4` `sst`) and the 26 bytes up.
- **With the directory block.** The first file read after boot paid 415 ms for 18/1 (head already on 18; two revolutions, not explained), the others 156 to 423 including the seek back. BIG at k 5 is then 44,958 B / 8.06 s = 5,580 B/s, and SMALL at k 10 4,566. For comparison, the outside yardstick ("Acceptance") puts the 1541-II with JiffyDOS at 3,746 and Action Replay 5 at 5,352, on hardware with the KERNAL `LOAD`. That is not like for like: VICE, no host time between commands, and a directory read of one block rather than a search.
- The learning command (block 0 alone) took 121 to 260 ms, seek and rotational wait included. Those are paid by any scheme; its own cost is one more command, about 7 ms.

**Drive-side chain walk (Q3): not worth it.** The option: srv5 reads each block's link (`$01FF`/`$01FE` in its buffer) and extends its own want, so the host sends one command a file instead of one a track.
- A walk follows the chain in chain order. The next block is k slots on, and srv5 needs at least its step (3, or 4 in zone 3) between blocks. At the stock k = 10 that is 10 slots a block instead of 4: about 2.5 times slower than the set read. At k = step it can at best equal the set read, which already reads every sector of a track in drive order.
- At best it saves the host's per-track work: about 7 ms of command a track, plus one learning command. For BIG that is 10 × 7 = 70 ms of 7.7 s, **about 1%**. Seek, settle and the first header's wait are paid either way.
- That is far under the 25% bar, so it is not built.
- The same arithmetic ranks what would pay, all on the drive side and none built here:
  - Zone 3 at a step of 3, if the send fits 3 slots there: up to 25% on tracks 1 to 17.
  - A faster seek: 61 ms a track, about 6% of BIG.

**Host levers, not built.**
- *Shared tracks:* the walk could move blocks already delivered to their true places, from their links, instead of asking again. It would need a 254-byte buffer for each cycle of moves, and only header-checked blocks could move (rescued ones are asked again). That would save MIX k 3's two re-asks, 650 ms of 3.1 s.
- *The port's receive:* srv5 sends the sector first, then d254..d0, then d255. The destination is known from the first byte, but d0 and d1 (the link) arrive last in pass 1 and must go to LNK, not memory: at LOAD − 2 + 254 j they would land on the previous block's last two bytes. Block 0 goes to a scratch page (its load address is in it).

**Not run.**
- Hardware.
- NTSC.
- JiffyDOS ROMs.
- A file found by name (the directory is a single block here).
- A real 6502 port. `chainload.py` is the reference, and the time between commands is not measured.
- `make test-host`, smoke (lab files only).

Layouts at k ≠ 10 follow the rule as `c1541` applies it at 10; the 1541 ROM's own allocation was not traced.

## Chain loader (lane C, 2026-12-06)

Lane A's algorithm ported into lane B's loader: `experiments/gcr/ld.s` now finds the file by name in the directory and reads its T/S chain by prediction; ldtool no longer embeds the chain. Lab code only; nothing in the kernel or the module changed.

**What changed against lane B.**
- *The directory.* The resident part reads 18/1 alone, then every directory sector not yet read, by srv5's set read (`mode` $80; up to 6 commands). The hook decodes each block in place, checks its XOR, keeps its link, and compares the 8 entries with the name (`pat`, 16 bytes, `$A0` padded; `?` one character, `*` the rest). Scratched entries are skipped. The first match wins; anything but a closed PRG (`type & $BF = $82`) goes to the DOS (rst 6), as does a name not found or a broken directory chain (a link off track 18, a sector past 18, more than 20 blocks).
- *The file.* `chainload.ChainLoad` as described under "Chain read": block 0 alone first (its load address; it is checked whole before it is believed), then a predicted set a track, placed by index, accepted by the walk only where the previous block's link names it, re-asked otherwise. The link bytes d0, d1 go to `l0`/`l1`, never to memory: at their place they would be the previous block's last two bytes. The chain's length must be the directory's count (see "Review fixes" below).
- *The interleave is learnt on every track,* the last K first if it fits, else the smallest that takes the DOS from the first block to the second. (Since 2026-12-11 6 and 10, with their wrap rules, are tried before the smallest: the burst section.) Learnt once (lane A's model), a nearly full first track hides it: in `LdK4` X starts at 17/17 with 17/0-16 taken, so 17 → 18 fits K 1, and every later track was mispredicted (115 commands, about 43 s). `chainload.py` has the same change and a host test (`test_full_first_track_hides_the_interleave`).
- *The fallback* grows: 6 the directory (not found, not a closed PRG, broken), 7 the load address below `$0400` or the directory's count past the resident part, 8 a broken chain (a loop, a link off the disk, more blocks on a track than sectors). 4 is now 6 commands without the walk moving. The KERNAL's `LOAD` runs from a trampoline at `$033C` (the cassette buffer), so a file too big for the fast path may overwrite the resident part; `$0801`/`$0802` are zeroed first and RUN follows only if a program landed at `$0801` (else READY).

**Measured** (VICE in the container, stock ROMs, warp, screen on; emulated seconds from CIA 2's cycle count; every byte compared after the fast load and again after the KERNAL's `LOAD`; 4554bc0):

| | X 120, K 10, tracks 17-12, PAL | the same, NTSC | X 177, K 10, tracks 24-33, PAL | X 120, K 3 | X 120, K 4, 2-block directory, `?` | X 120, K 5, starts on B's track 17 |
|---|---|---|---|---|---|---|
| boot | 2.23 s | 2.17 s | 2.23 s | 2.23 s | 2.23 s | 2.23 s |
| directory | 0.64 s | 0.51 s | 0.78 s | 0.64 s | 1.27 s (2 commands) | 0.64 s |
| file | 5.55 s: 46.2 ms a block, 5,478 B/s | 5.55 s: 46.2 ms, 5,479 B/s | 7.66 s: 43.3 ms, 5,857 B/s | 5.60 s: 46.7 ms, 5,421 B/s | 7.12 s: 59.3 ms, 4,267 B/s | 7.41 s: 61.7 ms, 4,102 B/s |
| read with the directory | 6.19 s: 51.6 ms, 4,910 B/s | 6.05 s: 50.4 ms, 5,021 B/s | 8.44 s: 47.7 ms, 5,316 B/s | 6.25 s | 8.39 s | 8.05 s |
| QUIT and the DOS back | 1.16 s | 1.15 s | 1.59 s | 1.16 s | 1.13 s | 1.13 s |
| total, boot to RUN | 9.58 s, 3,173 B/s | 9.37 s, 3,241 B/s | 12.26 s, 3,658 B/s | 9.63 s | 11.75 s | 11.41 s |
| commands (directory + file) | 1 + 7 | 1 + 7 | 1 + 11 | 1 + 7 | 2 + 9 | 1 + 10 |
| the KERNAL's `LOAD` / LD's read, total against it | 77.0 s / 12.5×, 8.0× | 76.8 s / 12.7×, 8.2× | 117.0 s / 13.9×, 9.5× | 77.3 s / 12.4×, 8.0× | 77.9 s / 9.3×, 6.6× | 78.8 s / 9.8×, 6.9× |

- A file alone on its tracks costs what lane B's tool-made sector list cost: one command a track and the learning one (block 0), steady 38.6 ms a block in zone 3 and 34 to 35 in zones 2 to 0. Against lane B the price is the directory: 0.5 to 0.8 s for one block (the seek to 18 and back, the rotational wait).
- `LdK4`: the second directory block costs a second command that asks for all 17 unread sectors (0.6 s). Track 16 takes two commands: its first is planned with track 17's K 1. `LdK5`: track 17, shared with B, takes three commands (20, 14, 9 records) before the walk has marked B's sectors. Both are lane A's shared-track cost, not new.
- `LdBig` (190 blocks, past the resident part): rst 7 after block 0, the KERNAL's `LOAD` from the trampoline over the resident part, RUN, memory exact. `LdMissing` (a name not on the disk): rst 6, NEW, READY. `Ld.test_fallback` (the last block never accepted): rst 4 after 119 blocks and 7 rejects, the KERNAL's `LOAD`, RUN, memory exact. `test_no_session`: rst 3, as lane B.

**Footprint.** LD is 28 blocks (6,868 bytes). Resident part 4,407 bytes (4,529 with the bench log) at `RBASE`, which ldtool picks (`$C000` if it fits below `UT1`, else page-aligned below it; `$B800` now); h4's up-link tables `$CA00`-`$CDFF` (`UT1`-`UT4`), the records at `$CE80`, the raw block at `$CF00`; the trampoline at `$033C`-`$03FC`; the bench build's log at `$0334`. These are lab addresses: a resident `ILOAD` hook has to move all of it out of `$BB00`-`$CFFF` (under the KERNAL, under I/O, `$11A0`-`$1FFF`, stubs in `$02A7`-`$03FF`).

**Review (hostile, by the author) and what stands.**
- *Bytes past the file's end.* Fixed for a right count (see "Review fixes"). A directory count longer than the chain (a damaged directory) still lets predicted blocks land below the count but past the real end, bounded by the count and `RBASE`, and the load then falls back (rst 8); a resident hook must cap at the chain's end or buffer the last track.
- *Name semantics.* The first entry matching the pattern decides, as the DOS's search does, with the DOS's rule that a name whose `$A0` comes where the pattern ends matches (`X<A0>,8,1` is `LOAD"X"`); anything but a closed PRG goes to the DOS, so its error (or its load of a non-PRG) is the DOS's own. Not handled by us: `*` alone meaning the last file loaded (no file has been loaded at boot), drive numbers (`0:X`), `@`, and the DOS's `,P`-style suffixes, which would just not match and fall back.
- *A wrong K never loads a wrong byte:* the walk accepts a block only by its predecessor's link and its XOR; a wrong K costs commands (`LdK4` before the fix: 115 commands, memory exact).
- *Per-track relearn on a shared track* may take a K that fits only that track; the next track's first command is then mispredicted once (track 16 in `LdK4`). Not fixed: it costs one command.
- *Disk swap* between `LOAD"LD"` and its run: caught only through the DOS's ID in its own memory (lane B's limit).
- *The hook's time:* the directory hook decodes 256 bytes and scans 8 entries per record; 17 records in one command arrived without a reject (`LdK4`). Not measured against a slot.

**Review fixes (2026-12-06).** A second review found that a rescued record (srv5's late block, no sector id of its own) mislabelled from another file on a shared track could pass the link check, and the walk could then follow that file's chain to its end and RUN it: the chain's end was never compared with the directory's count. Fixed in `chainload.py` and `ld.s`, each rule with a test that failed first:
- *The chain's length must be the directory's count.* An end before N − 1 or a link past it is a broken chain (rst 8); no grow mode. A block with no link is rejected below N − 1; the last block (N − 1) is asked and taken only as the walk's anchor, header-proven, never rescued. Cost: one command a file (`Ld` 1 + 8, `LdK5` 1 + 11).
- *A rescued block is taken only inside a track,* its link naming the sector predicted next; a track's last block and the file's last are never rescued.
- Host: `test_mislabel_never_loads_a_wrong_byte` (every sector of each file's tracks delivered once, rescued, with a neighbour's bytes, K 1 to 11): before, one wrong program RUN (K 1, block 0 labelled from 19/18) and writes outside the file; after, none, and fewer than 1 in 20 fall back. `test_nothing_written_past_the_file`: counts of N − 30, N − 1, N, N + 1, N + 40.
- VICE: `LdRescue` (ld.s's `RSCT` fault: on track 17, shared with B, every other record marked rescued and one sector once labelled as another): 16 rescued blocks placed, 11 rejected, memory exact. `Ld.test_run` now fills the RAM from above LD and X to `RBASE` with `$EE` and checks it after. `LdName`: X stored as `X<A0>,8,1`, a decoy `X` after it; the bench's KERNAL `LOAD"X"` loads the same bytes as LD (the old LD took the decoy: 30 blocks, not 40). `LdHigh`: X at `$3000`, no RUN, BASIC's end pointers as `LOAD` sets them.
- *The fallback's ends say what happened:* a KERNAL `LOAD` error prints its BASIC error (`?FILE NOT FOUND  ERROR`, `LdMissing` checks the screen; the old LD stopped at a bare READY), and a DOS that never comes back prints `?DEVICE NOT PRESENT  ERROR`.

On the fixed tip (a9f5dde; VICE, stock ROMs, PAL unless said): `Ld` file 5.51 s, 45.9 ms a block, 5,511 B/s, total 9.40 s; NTSC 49.3 ms, total 9.83 s; `LdZones` 43.9 ms, total 12.43 s; `LdK3` 46.5 ms; `LdK4` 60.7 ms, total 11.78 s; `LdK5` 63.8 ms, total 11.51 s; `LdName` (40 blocks) 49.1 ms. Every Ld class passes (`Ld`, `LdNtsc`, `LdZones`, `LdK3`, `LdK4`, `LdK5`, `LdRescue`, `LdName`, `LdHigh`, `LdBig`, `LdMissing`).

What stands: a rescued foreign block whose link stays on its track and names the sector predicted next, on a mispredicted shared track, followed by a foreign chain that ends exactly at N − 1, would still load a wrong program; it needs the drive's window to be wrong and two coincidences. The identity of a rescued block is the drive's (fast2.md "R measured").

**Not run.** Hardware (the physical 1541, drive A), JiffyDOS ROMs, a second device on the bus, a directory longer than two blocks, `*` patterns under VICE (host-free: only `?` and exact names ran), a real rescue under VICE (VICE sends none; `RSCT` fakes the mark). `make test-host` ran (no failure), smoke did not (lab files only).

**Not run.** Hardware (the physical 1541, drive A), JiffyDOS ROMs, NTSC for the K, big and missing cases, a second device on the bus, a directory longer than two blocks, `*` patterns under VICE (host-free: only `?` and exact names ran), files loading elsewhere than `$0801`. `make test-host` ran on the lab change (no failure), smoke did not (lab files only).

## First stage (loader lane D, 2026-12-06)

**The question.** LD is a 28-block PRG since lane C (23 before it), and the stock KERNAL loads it at about 390 B/s: 15 to 19 s before LD's first instruction. Can a first stage of 1 to 3 blocks, loaded by the KERNAL, bring LD in faster? Lab: `experiments/gcr/ldb.s` (the stage), `ldboot.py` (the disk), `test_ldboot.py` (VICE timing against LD on the same file). `ld.s`, `h4.s` and `ldtool.py` are unchanged; the stage loads ldtool's LD, renamed LD2, byte for byte.

**What it does.** `LOAD"LD",8,1` and `RUN` load a 3-block stage (635 bytes; ldboot.py builds in LD2's first T/S, its block count LD2B, the XOR CK of its blocks' 254 data bytes each, and the 1541 ROM's 3 bytes at `$D586`). At 2061 it copies its receiver (237 bytes) to `$C000` (LD2 uses `$C000` on only after its start), then:
- **Checks.** PAL or not by the cycles of one frame (CIA 2 timer A between two passes of raster line 48: `$4Cxx` is PAL; NTSC, old NTSC and PAL-N all run the C64 at 1.02 MHz and take the NTSC read timing below). `$BA` must be 8. Through the KERNAL: `OPEN 15,8,15` (no name, no bus traffic), `M-R $D586,3` must read `A9 80 D0` (stock 1541, 1541-II and the JiffyDOS 1541-II ROM; a 1581, an FNX or anything else does not), and every `OPEN`, `CHKOUT` and `CHKIN` must succeed.
- **Upload.** `M-W` of a 149-byte drive part to `$0500` in 32-byte pieces, `M-E`, `CLRCHN`, and from there no ATN.
- **Transfer.** The drive part checks its device-number jumpers read 0 (else it returns to the DOS without touching the lines), reads LD2 through the DOS's own job (`$D586`: job `$80` on buffer 0 at `$0300`, its retries included), follows the T/S chain itself for at most LD2B blocks, and sends each block's link track and its 254 data bytes two bits at a time. After each read it gives up if ATN is asserted (the C64 has fallen back). The C64 stores the bytes from `$07FF` (block 0's load address lands under `$0801`) and XORs them as it goes.
- **The end.** After LD2B blocks the last link must be 0 and the XOR must be CK. Then `$0800` = 0, `$DD00` back, `CLALL`, `JMP 2061`: LD2 starts exactly as RUN would start it. The drive part ends with an RTS back to the DOS; LD2's own `OPEN 15` and `M-W` then work as in lane B.
- **Timeouts.** 0.73 s for the drive part to start; 8.8 s for each block's link byte (the drive's read comes first: a spin-up after the motor stopped, retries); 0.73 s for each data byte.
- **Fallback.** On any failed check, a timeout, a chain that ends before LD2B blocks or goes on after them, or a wrong XOR: `$DD00` back, `$0800` = 0, `$02A7` = 1 (the flag the tests read; 0 on the fast path), `CLALL`, the KERNAL's `LOAD"LD2",$BA,1`, `JMP 2061`. If that LOAD fails: NEW and READY.

**The wire is Michael Steil's fastboot1541** (`start.s`). Its licence, the README's whole text on it: "Do anything you want with it, but giving credit and emailing me about its use is very much appreciated". That is adoptable under the policy with credit, and the credit is in `ldb.s`'s header; the email is the owner's call (fast-io.md 4).
- **Taken from it:** the nybble table, the VIC-bank EOR, the raster guard (not on a line 2 mod 8 from 50 on), and both timed sequences, cycle for cycle.
- **Not taken:** its stack-overwrite autostart, its fixed track-18 sector table, and running the drive code in place from the loaded sector. The stage is a plain BASIC stub and an M-W.
- **Added:** the chain walk, the link byte ahead of each block, the checks, the timeouts and the fallback, and the NTSC delay below.

**NTSC: one cycle more.** fastboot1541 has a single timing path, and its first `$DD00` read is 14 C64 cycles after the go. Under VICE NTSC every read came one bit pair early: LD2's BASIC line number arrived as `$24` instead of `$0A`, which a model of the wire reproduces exactly for reads one slot early. The C64's 8-cycle read spacing is 8.12 µs on PAL and 7.82 µs on NTSC, against the drive's 8 µs.
- **The fit.** Taking the drive's first pair as valid from 7 to 14 µs after the go (its 7-cycle poll), the reads must start in [14, 15) µs. PAL's 14 cycles are 14.21 µs. NTSC's 14 cycles are 13.69 µs (early); 15 cycles are 14.67 µs.
- **The fix.** Unless the frame measures PAL, the stage turns the 3-cycle `BIT $00` into `NOP NOP` (4 cycles). The fourth read's drift leaves NTSC a margin of about 0.1 to 0.3 µs in this model, against about 0.2 to 0.8 µs on PAL. That model is fitted to VICE; it is not a hardware measurement.

**LD2's interleave: 13, set by the DOS's job loop.** The send is not what limits the rate: the DOS's read latency is.
- **Where a block's time goes** (`LdBootProbe`, `LdBootDrive`):
  - Sending 254 bytes takes 38 ms.
  - The job loop runs on the drive's timer IRQ (every 14.85 ms). It reads the next header that passes and starts a read only when the target sector is 2 to 7 sectors past that header (`$F423`-`$F481`); otherwise it leaves and tries again on the next IRQ.
  - A read returns about 36 ms after its data passed (the GCR decode).
  - So the next sector must be more than about 115 ms after the last, or a revolution is lost.
- **The sweep** (`LdBootIl<k>`, PAL, 23-block LD2, ms a block): IL 4 252, 5 263, 6 272, 7 274, 8 283, 10 313, 11 218, **12 150**, 13 160, 14 170, 15 180. The default is 13, one sector past the edge.
- **A disk whose LD2 is laid out at 10** (the DOS's own interleave, as a disk written by the 1541 itself would have it) misses a revolution every block: 313 ms a block, 8.8 s for 28 blocks, against 4.4 s. The stage still works there, only slower; the image tool must lay LD2 at 13, and `ldboot.py` does. The stage reads LD2 by the T/S built into it, so a disk whose LD2 was rewritten or moved after the build gives a wrong chain or a wrong XOR, and the stage falls back to the KERNAL.

**Measured** (VICE in the container, warp, screen on, 120-block X on tracks 12-17, the same file and the same LD2 in both cases).
- **Timing:** the monitor's stopwatch, from BASIC's call of the KERNAL's `LOAD` (`$FFD5`, the autostart's `LOAD"*",8,1`) to X's store to `$03FC` after RUN. LD2's own times (boot, read, QUIT) are lane B's and lane C's and are the same in both columns.
- **Every case was checked:** LD2 is LD byte for byte; at LD2's entry (`$080D`) the memory from `$0801` is LD2's bytes; the stage's fallback flag is 0; the memory equals the file; LD's fallback reason is 0; no block was rejected.
- **Runs** at 0c2d3e2 (LD2 28 blocks): `LdBoot` and `LdBootNtsc` on stock ROMs and in both `BREADBIN_CI_JIFFY` modes; `LdBootDrean` (PAL-N) on stock ROMs.

| ROMs | LOAD to the stage's start | checks, M-W, M-E | LD2's 28 blocks | LOAD to X running | LD alone (the KERNAL's LOAD of LD) | |
|---|---|---|---|---|---|---|
| stock, PAL | 3.48 s | 0.36 s | 4.41 s (157 ms a block) | **17.83 s** | 28.82 s (LD from 19.22) | 1.62× |
| stock, NTSC | 3.48 s | 0.35 s | 4.42 s | **17.82 s** | 28.82 s | 1.62× |
| stock, PAL-N | 3.47 s | | | 17.80 s | not run | |
| JiffyDOS drive, stock KERNAL, PAL | 2.16 s | 0.36 s | 4.15 s | **16.27 s** | 24.46 s | 1.50× |
| the same, NTSC | 2.14 s | 0.36 s | 4.17 s | 16.25 s | 24.45 s | 1.50× |
| JiffyDOS KERNAL and drive, PAL | 1.15 s | 0.21 s | 4.12 s | 14.87 s | **13.46 s** (LD from 3.97) | 0.91× |
| the same, NTSC | 1.15 s | 0.21 s | 4.11 s | 14.86 s | **13.46 s** | 0.91× |

The 2-block stage before the review's fixes (456 bytes, no checks) did 17.23 s on stock PAL; the checks cost 0.60 s (a third block's KERNAL LOAD 0.45 s, the frame measure, the `M-R` and the longer `M-W` 0.12 s). Before lane C (LD2 23 blocks) the 2-block stage did 16.07 s against 25.16 s. On the stock KERNAL the stage turns about 19.3 s of KERNAL loading (LD's start) into 8.2 s: 3.5 for its own 3 blocks (most of that is the directory search), 0.36 for the checks and the upload, 4.4 for LD2.

**The paths, each run once under VICE (PAL, stock ROMs, at 0c2d3e2):**
- `LdBootIdle`: RUN 5.3 s after the stage's LOAD (a delay loop entered at the stage's start), so the drive's motor is off: the fast path (flag 0), 0.9 s slower (the spin-up). With the earlier 0.72 s wait for every byte, this case would time out during the spin-up, and the KERNAL's LOAD would then meet a drive part about to send (the review's first blocker; argued from the timings, not run against the old stage).
- `LdBootBadCk` (CK built wrong): the whole fast transfer, then the fallback (flag 1); X loads, 35.8 s.
- `LdBootSig` (the expected ROM bytes built wrong): the fallback before any `M-W` (flag 1); X loads, 31.2 s.

**Under a JiffyDOS KERNAL the stage loses about 1.4 s.** JiffyDOS loads LD's 28 blocks at about 140 ms a block, the same rate as the DOS-job-bound transfer here. The stage's own LOAD, checks and upload (1.4 s) come on top. The owner's hardware is JiffyDOS on both sides. Ways out, none built:
- **The stage notices JiffyDOS and LOADs LD2 with the KERNAL.** That saves nothing over LD alone: the stage's 1.4 s is still paid.
- **A distribution with both** (`LD` for stock, `LDJ` = LD itself for JiffyDOS). A user choice.
- **A faster LD2 transfer.** Its own GCR read in the drive part (srv5's job) instead of the DOS's job and decode: lane B's 47 ms a block would make LD2 about 1.3 s and win under JiffyDOS too. But that means uploading a reader, which is what LD2 is for.

**Levers not pulled.**
- **A smaller stage.** Each block of it is about 0.45 s of KERNAL LOAD. One block (254 bytes, 635 now) would need fastboot1541's in-place `M-E`, a smaller receiver, and most checks dropped; two blocks need about 130 bytes off.
- **Forcing the job loop's IRQ** right after the job is posted (by loading VIA 2's timer) would take up to 15 ms off each block and allow IL 10 to 11: about 0.4 s on 28 blocks. That pokes the DOS's timer, so it was not done.
- **A smaller LD** (lane B's list) is still worth 157 ms a block here.

**Contracts and limits.**
- **Device 8 must be alone on the bus.** The drive part's ready test reads all of `$1800`: ATN in must be released and the device-number jumpers must read 0, which is true of device 8 only (the drive part checks the jumpers before it holds CLK; the C64 checks `$BA`). Before the `M-E` the KERNAL's commands are standard.
- **Raster timing is assumed.** Screen on is fine, but YSCROLL must be 3 (the stock badline phase: the guard skips lines 2 mod 8), there must be no sprites, and the CPU must run at 1 MHz. An NMI (RESTORE) during the transfer breaks a byte's timing; the XOR catches most such errors.
- **What gets overwritten:**
  - `$C000`-`$C0EC` (the receiver).
  - `$07FF` (sprite pointer 7: the load address's low byte, `$01`, stays there).
  - Up to 253 bytes past LD2's end (its last block is stored whole: LD2 is followed by free memory).
  - Zero page `$02`, `$FB`-`$FE`; `$02A7` (the flag); CIA 2 timer A's latch (the control register is put back to `$08`).
  - In the drive: buffers 0 and 2 (`$0300`, `$0500`), the job's T/S at `$06`/`$07`, and `$F9`.
- **The XOR is an 8-bit check over the whole of LD2**, not a CRC: it catches any single wrong byte and any odd number of flipped bits in a bit position, and misses an even number of flips in the same position. The DOS's read has its own GCR and checksum checks and retries; the 2-bit send has only this.
- **A drive part that the C64 has left behind**: after a fallback, the C64's KERNAL `LOAD` asserts ATN. A drive part still in its read sees it when the read returns and gives up; a drive part waiting in its send loop does not look at ATN (one more test there would move the wire's timing). The C64 only gives up on a data byte after 0.73 s with nothing from the drive, so the drive part is then not in its send loop; this is argued, not tested.
- **The interleave margin** is one sector (12 is the edge under VICE's drive). A drive whose job loop or decode is slower than VICE's 1541 could lose a revolution a block: slower, not wrong.
- **The ROM:** the JiffyDOS 1541-II ROM's `$D586`, `$D50E`, `$E9AE`, `$F2B0` and `$F423` are byte for byte the stock ones (checked on the ROM image, and run); at run time the stage checks only the 3 bytes at `$D586`.
- **Not run:**
  - Hardware: the physical 1541, the Ultimate's drive A, the FNX (whose ROM should fail the signature and fall back).
  - A second device on the bus; the drive part's jumper and ATN exits.
  - Sprites or another YSCROLL.
  - The KERNAL's LOAD failing after a fallback (NEW and READY).
  - A file not at `$0801`.
  - Smoke (lab files only; `make test-host` passed).
  - The NTSC margin under any condition other than VICE's.

**The review** (a hostile reviewer on the stage at aad6c21; each finding fixed, rebutted or left to the owner):
- **Fixed:** the hang when RUN comes after the motor stopped (the 8.8 s link wait; `LdBootIdle`); a runaway or a corrupt chain (LD2B blocks on both sides, the last link 0, the XOR; `LdBootBadCk`); PAL-N taken for PAL by `$02A6` (the frame measure; `LdBootDrean`); delivery unchecked (the XOR, and the tests compare LD2 at its entry); a non-1541 ROM at device 8 (the `M-R` signature; `LdBootSig`); a device other than 8 and the jumpers (`$BA`, the drive part's check); `CHKOUT`/`CHKIN` errors ignored; the `M-W` loop's limit (`DRVN` ≤ 224 asserted); `$0800` not zeroed on the fallback; this section's figures (IRQ period, overwritten bytes, timeouts).
- **Left as risks** (above): an NMI during the transfer, the interleave margin of one sector, a drive part left in its send loop.
- **For the owner:** the email to Michael Steil that fastboot1541's licence asks for; whether to ship the stage at all, given that it loses under a JiffyDOS KERNAL.

## Read speed (lane E, 2026-12-06)

**The question.** How much faster can srv5 read a standard-format disk (no dense format), lever by lever, each gated by a measured number? Target (owner): about 7 kB/s typical, as Krill's loader quotes (7.7 at best, about 7 typical). Lab code only: `experiments/gcr/srv5.s`, `boot.s`, the pre-step request in `ld.s`'s `mkcmd`; measured with `Ld.test_bench` (120 blocks, tracks 17-12, zone 3) and `LdZones.test_bench` (177 blocks, tracks 24-33, zones 2-0), VICE in the container, PAL, screen on, emulated seconds.

**Shrydar stepping (pre-step).** After the last wanted block of a READ, before its send, srv5 steps the head to the next track the host named: a half-step, about 3.4 ms (VIA 1's T2 from the block's end, `SSD` 13 units of 256 cycles: Krill's `SINGLESTEPSPEED` + 1), the second half-step, then the 256-byte send (about 20 ms) while the head travels on and settles. The next READ then seeks nothing. The technique and its timing are from Krill's loader (`drivecode1541.s`, "Shrydar Stepping"; Loader by Krill, BSD-3, Copyright 2022 Gunnar Ruthenberg); the idea is Shrydar's, as Krill credits it. srv5's `pst` is our own code following that description. The host asks for it in the READ's op: bit 4 clear, bit 3 the direction (set: in). Every older host sends bit 4 set, so nothing changes for them. `ld.s` asks only when the chain's next track (the first entry not yet read and not this track, the one `rmain` takes next) is adjacent; otherwise the next READ seeks as before. A step the host did not need costs a normal seek back, never a wrong block: `cur` follows the head.

**The motor check.** rd0 compared the whole of VIA 2's port B to decide whether the motor was off; the SYNC bit (bit 7) changes under a running motor, so it sometimes waited 330 ms for a spin-up that was not needed (seen once: 363.8 ms to the first record of track 26). It now tests the motor bit alone. A correctness fix: it did not show in the runs below.

**The motor at boot.** boot.s turns the motor (and the LED) on before the stream, about 1.7 s before the first READ; srv5's init enters `idle` instead of `out` (which turns the motor off), and idle's quiet timeout (about 1.5 s with no session) turns it off. The first READ then needs no 330 ms spin-up.

| lever (each row adds to the one above) | Ld read (zone 3) | LdZones read (zones 2-0) | command to first record |
|---|---|---|---|
| baseline (47d5ebc) | 5.707 s, 5,323 B/s | 7.594 s, 5,907 B/s | first 467 / 626 ms, later about 100 |
| motor-bit fix + motor at boot (pre-step off: ac32f06 with `mkcmd` asking none) | 5.380 s, 5,646 B/s (−5.7%) | 7.289 s, 6,154 B/s (−4.0%) | first 142 / 309 ms, later 92 / 98-104 |
| + pre-step (ac32f06) | 5.167 s, 5,880 B/s (−4.0%) | 6.789 s, 6,608 B/s (−6.9%) | later 30-33 (zone 3) / 38-40 |
| all, against baseline | −9.5% | −10.6% | |

Each cell is one run; the same tips measured again agree within about 30 ms (5.117 to 5.167 s, 6.767 to 6.789 s). The steady rate within a track did not move (38-40 ms a block in zone 3 at 4 revolutions, 31.8-35.5 in zones 2-0 at 3). Total boot to RUN, 120 blocks: 9.06 s before, 8.63 s now; boot 2.23 to 2.31 s (the larger stream).

**Not built, by the numbers.**
- *A faster in-command seek* (Krill's 6 to 4 ms half-steps, no fixed settle): only the first READ of a load still seeks (18 to 17 or 24), about 30 to 50 ms a load under VICE. Without a settle on hardware, a header from the old track ends the command (`cmp trkp`, `bne tmo`), so the gain is not worth that risk until hardware says how long the head takes.
- *Zone 3 at a step of 3* (up to about 22% on tracks 1-17): the send and the turnaround would have to fit about 19.4 ms (above, "Why not 3 revolutions everywhere"): under about 70 host cycles a byte with the screen on. That is the host's receive loop (h4), not srv5.
- *A faster boot stream* (about 1.7 s at about 119 host cycles a bit): the drive's poll and byte work against a bad line that delays one edge leave little to trim; a real gain needs another boot protocol.

**Review (hater, 2026-12-06) and what was done.**
- *The motor runs on when no session starts* (boot.s stalls: the stream lost, `test_no_session`): rebutted, with a caveat. The drive is then in boot.s with interrupts off, which only a drive reset ends (the loader ends at READY, "the drive needs a reset", above); before this change the motor was in whatever state the DOS left at `M-E`, which after `LOAD"LD"` and the `M-R`/`M-W` is likely still running. Not measured. A timeout in boot.s's receive would add to its poll loop, which the host's blind bit timing cannot afford. For the owner.
- *Init in idle takes ATN as a command* for up to 1.5 s after the stream: accepted as a contract. ld raises no ATN between the stream and the session; a host that does (a silencer, another device) must do it before the boot.
- *The direction guessed by the DOS's rule*: fixed (ac32f06), `mkcmd` reads the chain.
- *The gain is the deleted settle, measured where settling is free*: true, below.
- *A retry after a rejected block seeks back*: cost only (the drive steps when it has read every wanted block, before the host checks them).
- *Another track's data under a good header from an unsettled head*: as before, the loader's link and load-address checks and the XOR are what catch it, not srv5.

**Contracts.**
- The host must not ask for an out-step on track 1 (the stop: `cur` would leave the head).
- A write's op keeps bit 4 set (a LOAD op of `$02` jumping to `wr` would pre-step outward after the read-back).
- Lab stubs LOADed at `BUF` (`probe5`, 125 bytes at `$0600`) overwrite `pst` at `$0655`: srv5 checks `pdir` in page 3 before jumping there, and a session that ran one must not ask for a pre-step.
- No ATN between the stream and the session (init is in `idle`).
- Pages 3 and 4-5 are full after this (256/256, 512/512).

**What only hardware can prove.** VICE moves the head at once and does not model spin-up. It cannot show whether the head has settled by the next READ's first header (about 40 ms after the second half-step: the send, the host's turnaround, the session start), nor whether 1.7 s of stream is enough spin-up for the first READ (the DOS's own wait is longer than srv5's 330 ms). A header from the old track ends the command with a `$FF` record and the host retries, so an unsettled head costs a command, not a wrong block. Not run: the physical 1541, drive A, JiffyDOS ROMs, `make test-host`, the full suite. `Srv4.test_boot_and_read` fails at its build (896 != 899, srv4's chunk list): nothing in this lane touches srv4.s or `Srv4.build` (not run on the base).

**On the merged tree (loader/int).** Lane C replaced the chain table the pre-step read, so the next track is not known when a command is built. `ld.s` now asks for the pre-step only when `plan` sees the file continue past the track (blocks left to the last one >= the track's free sectors), in the DOS's direction (away from 18; none on 18, 1 and 35 up). A wrong guess costs a step back, not a wrong byte. VICE PAL: `Ld` file 5.31 s, 5,718 B/s (lane C alone 5.51 s, 5,511); `LdZones` 7.36 s, 6,094 B/s (lane C alone 5,785).

## Resident LOAD (loader lane F, 2026-12-07)

This lane makes lane C's chain loader resident, as a replacement for the KERNAL's `LOAD` from drive 8. `LOAD"H",8,1:RUN` installs it and points `ILOAD` (`$0330`) at a stub. From then on, BASIC's `LOAD"NAME",8,1` (or `,8`) and `JSR $FFD5` take the fast path.

Lab code:
- `ld.s` with `HOOK`.
- `hookcfg.inc`: the memory.
- `hookins.s`: the installer and the stub.
- `hookres.s`: the glue.
- `hookdrv.s`: the VICE tests' driver, built with `TEST`.
- `ldtool.py --hook [--test]`.
- `test_gcr_write.Hook` and `HookNtsc`.

Nothing in the kernel or the module changed. Plain LD builds as before (6,868 bytes).

**One LOAD.** The stub checks three things:
- the device is 8;
- A is 0 (a verify goes to the original vector);
- the resident part's signature (2 bytes at `$E000`) is present.

It then banks the KERNAL and BASIC out (`$01` = the caller's `& $F8 | 5`: RAM at `$A000`-`$BFFF` and `$E000`-`$FFFF`, I/O in) and jumps in with IRQs off. The glue then works in eight steps.
1. It does what the ROM's `ILOAD` does first: `$93`, `$90`, SEARCHING FOR in direct mode, and `$B9` = `$60`.
2. It passes these calls to the original vector untouched:
   - no name, or one longer than 16 characters;
   - a file open on device 8 (QUIT resets the drive);
   - a `:` or `,` in the name;
   - a name starting with `$` or `@`;
   - `*` alone.
3. It sends `I0` and reads the error channel, which must say `00`. After the last LOAD's QUIT, the DOS has reset and knows no disk, and the disk may have changed since.
4. It does `M-R $12,6`: the ID the DOS learnt and the last header's ID must agree. Then it does the `M-W` of boot.s to `$0500` in 32-byte pieces, and `M-E`. All of this goes through the KERNAL's serial calls on the command channel, with no `OPEN` and no file-table entry. The calls are made from a trampoline in the stub, with the caller's `$01`.
5. It streams srv5 in two parts staged through `UT1`-`UT4` (boot.s has no timeout), builds h4's up-link tables there, and starts a session.
6. It runs lane C's core: the directory, then the chain. With SA 0, block 0's address is taken from `$C3`/`$C4`.
7. It QUITs, puts the state back, and waits for the DOS (lane B's probe). It then reads the error channel to its end (`TALK 15`, up to 40 bytes, `UNTALK`). The reset DOS holds `73,CBM DOS V2.6 1541` until it is read, and a caller that checks the error channel after `LOAD` (DTB does) must see `00`, as after the ROM's `LOAD`.
8. It prints LOADING, sets `$90` = `$40` and `$AE`/`$AF` = the end, and returns with C clear, X/Y the end and `$B9` = `$60`.

Every way out puts this state back:
- `$02` and `$FB`-`$FE`.
- `$DD00` and `$DD02`.
- CIA 1 timer A: the latch from `$02A6`, the control registers as found. Also timer B's control.
- RAM `$FFFA`-`$FFFF`. The code runs with the KERNAL out, so it puts an RTI there for NMI and IRQ, then restores the caller's bytes. DTB keeps its NMI vector there.
- `$01`. The stub's CLI comes before its RTS, so the call returns with IRQs on (DTB waits for the jiffy clock).

A failure anywhere after step 3 goes this way:
1. QUIT if srv5 runs.
2. Put the state back and wait for the DOS.
3. Hand the same call to the original `ILOAD` (`rst` 1 to 8, as in lane C). In direct mode, SEARCHING FOR then prints twice.

If the DOS does not come back, the answer is DEVICE NOT PRESENT (C set, A 5).

**Accepted gap: a directory that overstates a file** (owner, 2026-12-09: document it, do not spend code on it). If a file's directory entry gives more blocks than its chain has, predicted blocks can land past the file's real end (never past the entry's count, nor into the hook) before the load falls back (`rst` 8). The original `ILOAD` then loads the file correctly, but the memory just past its end may have been overwritten. A count that understates the file only falls back.

The drive keeps nothing between LOADs: each LOAD starts a session and QUITs. This is a measured choice; see "Where the time goes" below.

**Measured** (5f7850b):
- VICE in the container, stock ROMs, warp, screen on.
- Time is CIA 2's 32-bit count from just before `JSR $FFD5` to its return, in emulated seconds.
- X has DTB's shape: a 44,958-byte PRG at `$2000` ending at `$CF9B`, 177 blocks, seeded random. It is laid out by the DOS's rule at K 10 on tracks 17 to 9 (zone 3), which is where a SAVE to a fresh disk puts it.
- Each load is SA 0 with X/Y `$2000` and `$01` `$37`, after filling `$2000`-`$CFFF` with each page's number (DTB's fill).
- X is loaded twice, then once more through the ROM's `ILOAD`.

| | PAL, first LOAD | PAL, second | PAL, after the ROM's | NTSC (RG 15), first | NTSC, second |
|---|---|---|---|---|---|
| `I0` and its `00` | 1.36 s | 1.47 s | 1.19 s | 1.36 s | 1.48 s |
| `M-R`, `M-W` boot.s, `M-E` | 0.27 s | 0.26 s | 0.26 s | 0.26 s | 0.26 s |
| srv5's stream and the session | 2.05 s | 2.05 s | 2.05 s | 2.00 s | 2.00 s |
| the directory (18/1) | 0.56 s | 0.56 s | 0.56 s | 0.42 s | 0.42 s |
| the file: 177 blocks, 0 rejects | 8.15 s, 5,516 B/s | 8.15 s | 8.15 s | 8.15 s | 8.35 s, 5,384 B/s |
| QUIT, the DOS back, its error channel | 1.12 s | 1.12 s | 1.12 s | 1.12 s | 1.12 s |
| LOADING and the return | < 1 ms | < 1 ms | < 1 ms | < 1 ms | < 1 ms |
| **total** | **13.51 s, 3,327 B/s** | 13.62 s, 3,300 B/s | 13.34 s, 3,371 B/s | 13.30 s, 3,379 B/s | 13.62 s, 3,300 B/s |
| the ROM's `ILOAD` of the same | 112.8 s, 399 B/s | | | 112.6 s, 399 B/s | |

The hook is 8.3× the ROM's `LOAD` on both standards. The NTSC second load's file took one revolution more somewhere (8.35 s against 8.15 s); not chased. Every run checked:
- memory byte-exact in [load, end);
- the fill above the end intact up to `$D000`;
- `$0200`-`$1FFF` untouched apart from the driver's variables and the stub;
- RAM `$FFFA`-`$FFFF` holding the caller's bytes;
- `$01` at `$37` and ST at `$40`;
- the jiffy clock moving after the return.

**DTB v1.1's own score** (the `test/dtb-benchmark` harness, unreviewed, used read-only on 52c1eff, the same code as 5f7850b; VICE without warp, stock ROMs; DTB's SAVE is the stock one):

| | load | B/s | ratio | score | verified |
|---|---|---|---|---|---|
| PAL | 11.7 s | 3,842 | 9.61× | 10 | yes |
| NTSC | 10.7 s | 4,201 | 10.5× | 11 | yes |

DTB reports the hooked vector (`$02A7`) and checks the error channel for `00` after the LOAD; before the error-channel read in step 7 it found `73` and timed out. DTB's figure is about 1.8 s under ours (and NTSC is faster than PAL there, not here). DTB loads right after its own SAVE of the file, so the DOS is initialised and the head sits near the file, which shortens the `I0` and the directory; we have not split DTB's time to prove this.

**Where the time goes, against the standalone's 5,500 B/s.** The file phase alone runs at 5,515 B/s, which is lane C's figure for zone 3 (45.9 to 46.2 ms a block). The rest is a fixed 5.3 s that every LOAD pays:
- `I0`: 1.19 to 1.48 s. QUIT resets the drive, and the reset DOS has no head position (`$22` = 0), so `I0` bumps the head and seeks to 18. It costs more after a load that ended on track 9, and least after the ROM's `LOAD`, which leaves the DOS initialised.
- srv5's stream: 2.05 s for 1,770 bytes, about 0.9 kB/s. boot.s's receive is the bottleneck; that is lane D's subject (a small boot stage).
- QUIT and the DOS back: 1.12 s, the drive's own reset and initialisation, and the error channel read to its end.
- The directory: 0.56 s, a seek to 18 and back.
- The KERNAL's `M-W`: 0.26 s.

On the 177-block file that fixed cost is 39% of the time. A 40-block file would take about 1.8 s of file plus 5.3 s of overhead: about 1.4 kB/s.

JiffyDOS reaches 3,810 B/s on this load. By our own clock (3,300 to 3,380 B/s) the hook loses to it on this file; by DTB's (3,842 on PAL) it is level. Either way the hook gains on JiffyDOS only as files grow, and loses clearly on small ones. **As built, the resident hook beats the stock ROM 8 to 10× and is at JiffyDOS's level on DTB's file, not above it.** The standalone LD paid most of the same overhead (boot 2.23 s, QUIT 1.16 to 1.59 s), but the KERNAL had just loaded LD itself, so the DOS was initialised and LD needed no `I0`.

**Levers, not built, largest first:**
- *Keep the drive between LOADs* (no QUIT). This saves `I0`, the stream and QUIT: about 4.5 s, which puts our 13.5 s at about 9 s, 5.0 kB/s. The costs:
  - The bus belongs to srv5 between LOADs. Every other KERNAL access to drive 8 (`OPEN`, `SAVE`, the DOS's own `$` and error channel) would need the hook to QUIT first.
  - `I0` no longer sees a disk change; srv5 would have to read the ID from a header.
  - Drive 8 must be alone on the bus for the whole time, because of the ATN up-link.

  Not built in this lane: its contract is a stock `LOAD` with nothing else changed on the bus. This is the decision that would beat JiffyDOS.
- *A faster boot stage* (lane D): the 2 s stream is the largest single item.
- *QUIT without a reset:* return to the DOS's main loop with its state kept (`$22`, the BAM). The `I0` then becomes a buffer check instead of a head bump. This is srv5's side (lane E).
- *The directory:* cache the file's T/S across LOADs, keyed by the disk ID. This saves 0.4 to 0.6 s, but a SAVE in between invalidates the cache.

**Memory map** (for the SAVE hook, which must not overlap it). Product build `ldtool --hook`: H is 7,457 bytes, 30 blocks; the resident part is 5,174 bytes.

| range | what | when |
|---|---|---|
| `$0330`/`$0331` | `ILOAD`, pointed at `$02A7` | resident |
| `$02A7`-`$02F8` | the stub: `hook` (the vector's target), `pass`, and `kc`/`kj`, the KERNAL trampoline (its JSR is patched for each call) | resident |
| `$0334`-`$033A` | `gnm` (the name's bytes by `LDA ($BB),Y` with the KERNAL in), `hs01` and `hb35` (the caller's `$01` and the hook's), `orig` (the `ILOAD` it replaced) | resident |
| `$D000`-`$D7FF` (RAM under I/O) | boot.s (118 bytes) and srv5's record stream (1,770), copied out on each LOAD with `$01` all RAM | resident |
| `$E000`-`$F435` | the resident part: the signature `$B4 $D1`, h4, the core, the glue. Its variables (`rst`, `tms`, `pat`, `kst`) are inside it and move with every build: `ldtool.build` returns the labels | resident |
| `$F436`-`$F8FF` | free (1,226 bytes) | |
| `$F900`-`$FCFF` | `UT1`-`UT4`: the stream's stage, then h4's up-link tables | during a LOAD |
| `$FD00`-`$FD91` | free | |
| `$FD92`-`$FDFF` | h4's records (`REC`) | during a LOAD |
| `$FE00`-`$FEFF` | `BUFP`: boot.s for the `M-W`, then the raw block | during a LOAD |
| `$FF00`-`$FFF9` | free (the BENCH build's command log goes here) | |
| `$FFFA`-`$FFFF` (RAM) | NMI and IRQ point to an RTI; the caller's bytes are put back | during a LOAD |
| `$11A0`-`$1FFF`, `$033C`-`$03FF` | not used | |

Zero page: the ROM's own `ILOAD` cells and the KERNAL serial calls' own cells (`$90`, `$93`, `$AE`/`$AF`, `$B9`, `$C3`/`$C4`), plus `$02` and `$FB`-`$FE`, which are saved and restored.

The installer is the PRG at `$0801` (SYS `$080D`). It sets RAM `$FFFA`/`$FFFB` once and copies everything out, so memory from `$0801` up is free once it returns. Run again, it keeps the `orig` it already holds.

**Contracts and limits.**
- *KERNAL semantics, tested:*
  - SA 1 loads to the file's address. SA 0 loads to X/Y (tested at `$1800` and `$2000`).
  - The end is returned in X/Y and `$AE`/`$AF`, with ST `$40`, `$B9` `$60` and C clear.
  - A name not on the disk falls back (rst 6), and the ROM answers FILE NOT FOUND (C set, A 4).
  - A verify is the ROM's. Its ST `$10` across `$A000` is the stock answer: `VERIFY` reads BASIC's ROM there.
  - Device 9 gets the ROM's DEVICE NOT PRESENT. `$` is the ROM's.
  - Direct mode `LOAD"X",8,1` prints SEARCHING FOR X and LOADING, and sets BASIC's end pointer.
- *Never past the end:* lane C's rule applies unchanged. The directory's count must equal the chain's length, and only the last block goes at N − 1. A file that would end above `$CFFF` goes to the ROM (rst 7), which writes I/O there as the stock `LOAD` does.
- *RUN/STOP* is read between commands (`hstop`, reading the keyboard row directly since IRQs are off). It QUITs and answers BREAK (C set, A 0), as the ROM does. Not tested.
- *RESTORE during a LOAD* hits the RTI. With the burst (below) an NMI can cost it a bit pair, so `hrti` marks the block being read (`nmf`) and the host asks for it again (`HookResMore.test_nmi`).
- *RUN/STOP+RESTORE between LOADs* runs the KERNAL's `RESTOR`, which puts `$0330` back to `$F4A5`. The hook stays off until `LOAD"H",8,1:RUN` again. Not tested.
- *A program that overwrites the resident part:* the stub checks only the 2 bytes at `$E000`. If a program clears `$E000`, the hook passes calls through. If it changes bytes higher up and leaves `$E000` alone, the next LOAD crashes. The same holds for `$D000`-`$D7FF`.
- *IRQs are off* from the stub to the return, about 13 s:
  - The jiffy clock (TI) loses that time.
  - CIA 1 timer A is restarted, not corrected.
  - TOD keeps running, so DTB's own timing is unaffected.
  - CIA 2's timers keep running.
- *The bus:* drive 8 must be alone, because the up-link is ATN. Since lane H the hook checks this first and gives the LOAD to the ROM when another device answers ("Other devices (lane H)").
- *Unsupported:* RS-232 (CIA 2's NMIs go to the RTI).
- *Untested:* JiffyDOS ROMs, sprites during the transfer, a second drive.

**Review (hostile, by the author; no separate reviewer was run).**
- *Fixed: the stub passed its signature byte in A.* The first runs fell back with rst 1 because `$90` started as `$D1`. hmain now begins with `LDA #0`. The test caught it.
- *Fixed: VERIFY's expected ST.* The error was in the test (BASIC's ROM across `$A000`). The test now asserts `$10`, and `rst` left untouched shows that the hook stepped aside.
- *Fixed: the error channel after the LOAD.* QUIT resets the DOS, which then says `73`; DTB timed out on it. Step 7 now reads the channel to its end; the tests assert `00` from the caller's side (`OPEN 15`, as DTB does).
- *Open: the error-channel read after QUIT* takes at most 40 bytes and stops at EOI; a DOS that answers with something other than `73` is read and discarded, not checked.
- *Open: a disk swapped during a LOAD.* Only the `I0` and the ID check at the LOAD's start see the disk.
- *Open: a dead bus.* The KERNAL's `LISTEN` to a drive that does not answer has no timeout in the handshake. Our `I0` goes out before anything of ours runs on the drive, so this is the ROM's own behaviour on a dead bus.
- *Open: other users of the stub's memory.* Some programs use `$02A7`-`$02F8` and `$0334`-`$033A` (`$02A7`-`$02FF` is the classic "free" area). A program that puts code there and then LOADs crashes.
- *Open: rst values the tests do not cover.* rst 1 to 5 and 7 to 9 are not tested here. rst 6 is tested. Lane B and lane C's tests cover the core's fallbacks, not the hook's.

**Not run.**
- Hardware: no physical 1541 or drive A in this lane.
- JiffyDOS ROMs.
- A second device on the bus.
- RUN/STOP and RESTORE.
- Other files, zones and sizes than X.
- Smoke: lab files only, the kernel and its image are unchanged. `make test-host` passed on 5f7850b. The Ld classes passed on e5b8a04 (lane C's merge), not again on 5f7850b; the changes since touch `ld.s` only under `HOOK`.

**DTB 1.1 on the merged tree (ce26db4).** VICE, default ROMs, `ldtool --hook`, `--allow-stock-save`, one run each. PAL: LOAD 10.1 s, 4,451 B/s, 11.13x (lane F alone: 3,842, 9.61x). NTSC: LOAD 10.8 s, 4,163 B/s, 10.4x (alone: 4,201, 10.5x). Load and save verified byte for byte; SAVE is the stock ROM (about 1x). Not hardware.

## Fixed cost (lane G, 2026-12-07)

Lane F's LOAD spent about 5 s of 12.6 outside the file: the `I0`, the slow stream, and a QUIT that reset the drive through its self-test. Lane G cuts three of these. All code is lab code in `experiments/gcr/`, and all of it is behind the hook (`ld.s` with `HOOK`); the standalone loader keeps lane C's path and its resident size (4,568 bytes at `$B800`).

**1. QUIT without the self-test** (`quit5.s`, 233 bytes with item 3's park and its own check).
- The host LOADs the stub to `KR_PAGE` (`$0700`) with srv5's LOAD op and jumps there.
- *Its own check first* (added after the review): fa's two sums over the stub, against the two bytes `ldtool.qsum` appends. srv5's LOAD op checks only the 26-byte frame, so a byte bent on the way would otherwise run, guard included. A mismatch is the stock reset.
- *The guard:* the 146 ROM bytes the reset would run before `$EB22` (`$EAA0`-`$EB21` and `$FF10`-`$FF1F`) must give the stock sums. The stock 1541, the 1541-II and JiffyDOS's 1541-II ROMs carry the same bytes there. `$EB22` must also hold one of the two stock entries: `A2 45 9A`, or `4C 49 FF` with `$FF49`'s seven bytes. Otherwise the stub does the stock reset, `jmp ($fffc)`.
- *Past the guard:* the stub sets up the reset's own state at `$EAEA` and runs the ROM's RAM test and init from there. Only the zero-page test and the ROM checksum are skipped, about 0.9 s.
- *Tested:* py65 on all three ROMs shows `$0000`-`$07FF`, VIA 1's ports and the CPU registers at `$EB25` equal to the full reset's, except `$22` (item 3). It also shows that GBAD, single-bit ROM changes (nine addresses, plus `$FF4C` on the 1541-II) and six bent stub bytes past the check (two of them the check bytes) are refused (`Quit5`).
- The guard is a checksum, not a byte compare: a different ROM with the same two sums and a stock `$EB22` would pass.
- The standalone loader keeps the op 0 QUIT. The stub's resident bytes moved LD bench's `RBASE` down a page, so the 177-block file stopped fitting.

**2. srv5 by the fast link** (`fs5.s`, `hfst` in `hookres.s`).
- boot.s's one-bit stream (about 1,000 cycles a byte) now carries only srv5's page 6 (`ld0`, `rcv`) and `fs5.s`.
- fs5 builds `hi`/`ex` as srv5's init does. It then takes the rest of srv5 and kr's tables as chunks by `rcv`, the W2 up-link at about 117 cycles a byte, each after a preamble shaped like `scmd`'s. Page 5 (fs5 itself) comes last and jumps to srv5's start.
- There is no check in the fast stage. As with boot.s's stream, a wrong byte is the host's to find: it accepts only checked blocks.

**3. No `I0`, no ID `M-R`.**
- *The disk's ID comes from the disk, on every LOAD.* The first directory command reads 18/0 with 18/1 (`hdir`, `idck` in `ld.s`). 18/0 must decode with a good XOR, link to 18/1, and carry in `$A2`/`$A3` the ID its own header gives (`hk ^ 0 ^ 18`). Then every directory block's header checksum must agree with that ID once the command is done. Any disagreement, or no 18/0 after `MAXT` commands, falls back with rst 10.
- *A swapped disk* is read with its own ID: nothing is cached. A disk whose BAM ID was edited away from its headers' ID falls back.
- *The track across QUIT:* quit5 leaves the head on srv5's own track, at most 17 (zone 1, the density the DOS's init sets). If the stepper phase there is 2, it moves one track more, because the init forces phase 0 (`$F259`) and only a phase-0 track holds the head still. It then writes that track to `$22` after its zero-page clear; an odd phase gives `$22` 0.
- *Deviation from the brief:* the hook still sends `M-R $22,1` (one byte, about 30 ms). It runs the `I0` only when `$22` is 0, because the DOS has lost the track: a stock reset, a refused guard, or another loader's reset. Without that, srv5 would recalibrate with a guessed stop phase (srv5's init), and a head one track off is what the XOR-only header check cannot always see.
- *Tests:* `Hook.test_swap` (a second D64 with another ID and other bytes is attached between LOADs; both LOADs take the fast path and are byte-exact). `Hook.test_badid` (lab define `BADID`: rst 10, the ROM's LOAD byte-exact, twice). `test_guard` covers the `$22` 0 path (the refused guard, then the next LOAD with the `I0`).
- *Tried and dropped:* turning the motor on in fs5 to overlap srv5's 330 ms spin-up. It measured nothing (−0.01 s). Why is not known: srv5's idle and `iex` paths stop the motor (`mof`), and whether one runs before the first READ was not traced. Parking on track 16 measured no gain either: the seek moves from QUIT into the next directory read.

**Measured** (VICE, `Hook.test_dtb`/`HookNtsc.test_dtb`; two LOADs of the 177-block DTB file, the second after a QUIT):

| tree | PAL first | PAL second | NTSC first | NTSC second |
|---|---|---|---|---|
| lane F merged (fbbc624) | 12.613 s | 12.759 s | 12.422 s | 12.552 s |
| item 1: QUIT 1.12 s → 0.25 s | 11.661 s | 11.958 s | 11.469 s | 11.744 s |
| item 2: stream+session 2.12 s → 0.63 s | 9.980 s | 10.350 s | 9.962 s | 10.351 s |
| item 3: `I0`+`M-W`+`M-E` 1.45/1.82 s → 0.27 s | 9.185 s | 9.375 s | 9.179 s | 9.167 s |

The file itself is still 7.55 s (5,953 B/s). The rest is now about 1.6 s:
- `M-R`, `M-W` and `M-E`: 0.27 s.
- The stream and the session: 0.63 s.
- The directory, including srv5's motor spin-up and the seek to 18: 0.47 to 0.67 s.
- QUIT: 0.26 s.

**DTB 1.1 (50b7278).** VICE, default ROMs, `ldtool --hook`, `--allow-stock-save`, one run each. PAL: LOAD 7.7 s, 5,838 B/s, 14.6x (lane F merged: 4,451, 11.13x). NTSC: 5,838 B/s, 14.6x (4,163, 10.4x). Load and save are verified; SAVE is stock. Again on 7df2309 (quit5 with its check): the same, 5,838 B/s, 14.6x, PAL and NTSC; `Hook.test_dtb` there 9.122/9.367 s PAL and 9.112/9.359 s NTSC (the check adds about 7 ms to QUIT).

**Only hardware can answer:**
- Whether the real drive's reset path from `$EAEA` settles as VICE's does. The DOS must answer `dwait` within its retries, and the error channel must say `73` and then `00`.
- Whether the phase-0 park holds the head on real mechanics through the init's phase write. A head that moves makes `$22` wrong. The next LOAD's headers then fail and it falls back, but the DOS itself would be a track off until it re-reads.
- srv5's 330 ms spin-up against a real motor now that no `I0` spins it first. A short spin-up gives rejected blocks, not wrong ones.
- The fast stage's preambles with other devices on the bus. The silencers are untouched: drive 8 must be alone, as before.
- JiffyDOS ROMs on the drive. The guard's sums match JiffyDOS 1541-II in py65, but the path has not run in VICE with them.

**The review (hater, 2026-12-07) and its triage.** Ten objections:
1. *The fast stage puts ATN on the bus before the session, unchecked.* Rebutted for the contract, residual brought to the owner.
   - The session's own commands already assert ATN on lane F's tree (`hookres.s`: "base $07 asserts ATN"), so the hook has always needed drive 8 alone on the bus (`ld.s`: "every other device on the bus must be silenced or off").
   - `Hook.test_drive9` breaks that contract with an idle 1541 as drive 9. This tree: reason 10, DEVICE NOT PRESENT in about 8 s, no wrong bytes. Lane F's tree, the same test ported: reason 6, DEVICE NOT PRESENT in 13.3 s. On both, drive 8 is left out of its DOS and a second LOAD hangs (900 s). Nothing new, and no worse.
   - What stays: srv5 and kr's tables arrive unchecked, as they did by boot.s's stream. A check cannot live in fs5, which the last chunk overwrites; it belongs in srv5's init (srv5.s, the Srv5 suite). With the bus probe the module plan already has (`busscan`), it is product work.
2. *quit5's payload is unchecked.* Fixed: quit5 checks its own sums first (item 1).
3. *The device gate is weaker.* Rebutted in part: lane F's gate (`I0`, "00", `M-R $12`) was no drive-type check either (it asks only that the DOS answers and that two zero-page pairs agree). A type probe (busscan's signatures) belongs with the bus probe. Not run: VICE with device 8 a 1581 or a 1571.
4. *A stale `$22` is untested.* Fixed: `Hook.test_stale` pokes drive 8's `$22` to the park ±1 and ±2 (fallback, reason 10, the ROM's LOAD byte-exact, the next LOAD fast) and 0 (the `I0` path, fast). quit5's park in VICE: `$22` 9, the file's last track. The contrived case (a BAM copy at 19/0 with the head a track out) is rebutted: hdir needs `$A2^$A3 == hk^18`; on 19/0, `hk` is `0^19^id`, so an exact copy fails by 1. Only a disk made so that its copy's ID differs by the track XOR would pass.
5. *No write after a quit5 QUIT.* Rebutted in part: DTB's SAVE (stock, verified) runs after hook LOADs. Scratch and validate are not run.
6. *Phase 2 and a track past 17 only on py65.* Brought to the owner: the DTB file ends on track 9 (phase 0); VICE's stepper does not show the real mechanics anyway. A hardware run logging `$22` against the next LOAD's first header is the answer.
7. *JiffyDOS not run end to end.* Brought to the owner: `BREADBIN_CI_JIFFY` is not proven in the container; hardware.
8. *Deviations from the brief* (the `M-R $22`, the `I0` when it is 0; a swapped disk loads fast with its own ID). Brought to the owner; both stated above.
9. *No disk and open door untested.* Fixed: `Hook.test_nodisk` (detached between LOADs): reason 10, FILE NOT FOUND, about 8 s, no hang; the disk back, the next LOAD fast.
10. *ldtool's page-5 assert.* Fixed: no fast chunk may touch `$0500`-`$05FF`.

## Other devices (lane H, 2026-12-07)

**The failure.** Once its drive code runs, the hook (and LD) uses ATN as a data line. Every other device on the bus takes the ATN edges as the start of a command and holds DATA. With a second drive on the bus, the LOAD ended in DEVICE NOT PRESENT with drive 8 left outside its DOS, and a second LOAD hung. The owner's bench always has one: a 1581-compatible with JiffyDOS.

**1. Never break: probe, then fall back** (`bus.inc`, `hbus`; used by `hookres.s` and by `ld.s` without `HOOK`).
- *When:* before anything of ours reaches drive 8. In the hook it runs before the state save and the `M-R $22`. In LD it runs before `kboot`.
- *How:* for n = 4 to 30, except 8: the KERNAL's `LISTEN n`, then `UNLSN`.
  - `LISTEN` leaves ATN held. A device that is not n takes the byte, then lets go of DATA. So `UNLSN` finds no acknowledge (ST `$80`) unless n holds DATA as a listener (ST 0).
  - Any other ST means that when `UNLSN` started, a device was still holding DATA over the LISTEN byte and nobody took the next byte (ST `$03`). VICE shows this with only drive 8 on the bus, right after autostart's LOAD and right after QUIT's DOS reset. The first version read "bit 7 clear" as present, so `Ld` and `HookNtsc.test_dtb` fell back about one run in three.
  - That n is now asked again, up to 8 times. If it never gives `$80` or 0, it counts as present, so an unclear bus costs speed, never the bus.
- *If a device answers:* rst 11, and the stock LOAD runs before drive 8 has left its DOS. The hook passes the call to the original `ILOAD`; LD takes `fback`, the KERNAL's LOAD from the cassette buffer and its RUN.
- *Why `LISTEN`/`UNLSN` and not busscan's `LISTEN`/`SECOND 15`/`UNLSN`:* one byte fewer per device, and no secondary address reaches the device that answers. busscan's form is the one proven on hardware; this one has run only on VICE.
- *Cost* (VICE, 26 devices absent, no retries): about 3.8 ms a device, about 0.1 s a LOAD. Bytes: the hook's resident part grows by 85 (5,712 to 5,797). LD's transient part grows by 63 (6,976 to 7,039 bytes on disk); its resident part is unchanged (4,446).
- *Tests* (VICE, `Hook`, `HookNtsc`; each LOAD is byte-exact with the ROM's own result and checked with `check_dtb`):
  - `test_drive9` (a 1541 as drive 9), `test_drive9_1581` (a 1581 as drive 9), `test_drive11` (a 1541 as drive 11): two LOADs each, both rst 11. The other drive's error channel answers `73` (its power-on message, unread) and then `00`. A third LOAD reads drive 8's channel: `00`.
  - `test_printer`: VICE's IEC printer as device 4, two LOADs, both rst 11. Drive 8's error channel then reads `00`.
  - `LdDrive9`: LD with a 1541 as drive 9: rst 11, then the KERNAL loads X and RUNs it.
  - Each fallback is the ROM's speed, about 112 s for the 177-block DTB file.

**2. Stay fast: silencing other drives. Not built. The reasons, by drive:**
- *How Krill does it* (`krill-loader-v194`, BSD-3, read but not copied).
  - The installer scans the bus (`drvlistn`, then `READSS`) and identifies each drive by `M-R`: `$E5C6` '4' is a 1541, '7' a 1570/71; `$FEA4` 'f'/'h' a CMD FD/HD; `$A6E9` '8' a 1581.
  - It uploads a silencer to every passive drive. On a 1541 it mirrors ATN into ATNA; on a 1581 it clears the ATNA enable (`$4001` bit 4).
  - A passive drive leaves its silencer through a watchdog, `jmp ($fffc)`: a reset, not a return to its DOS. A drive it cannot identify is an install error.
- *1541, 1541-II and JiffyDOS 1541-II* (`sil.s`, ours, returns to the DOS): not clearly safe with srv5 and h4. It was proven against Srv3 and `rxs3` only. Not shown:
  - the wake rule against `pss`'s DATA-level session start;
  - its 13-cycle DATA glitch against the W2 up-link and `fs5`'s preambles;
  - the "no ordinary IEC while live" rule. The hook's own `I0`, `M-R` and error-channel read are ordinary IEC to drive 8, so they would have to move before the install or after the exit. The install-order lesson ("Path step 3": 33 of 56 runs bad when `M-W` followed a live `sil.s`) shows that this is not free.
- *1581, FNX-1591 and JiffyDOS 1581* (`sil81.s`): possible, not clearly safe.
  - It leaves on 26.9 ms of CLK and DATA held with ATN released. h4's `pex` exit holds them for 50 ms, which would end it (fine as the last act, but not proven as the exit signal).
  - Neither srv5's command waits nor the hook's error-channel read has been shown to stay under 26.9 ms of such a hold.
  - It needs a `#` buffer opened without the caller's `OPEN` table, and closed again.
  - It needs the exit signal on every way out: `rok`, `fback`, the RUN/STOP path and the error paths. A host lost mid-LOAD (a reset without the bus reset, as an Ultimate's menu can do) leaves the 1581 deaf until it is power-cycled.
  - Never run with srv5 under VICE or on hardware.
- *1570/1571, CMD FD/HD, SD2IEC, the Ultimate's software IEC, printers:* no silencer of ours, and no safe one known (Krill's reset-out is not "usable after LOAD" for a drive whose state the user has; a printer cannot be silenced at all). They keep the fallback.
- *Decision:* the fallback stays for every device. Building `sil81` into the hook is a lane of its own: the hold analysis of h4/srv5/fs5 against 26.9 ms; the exit on every path; VICE with a 1581 as drive 9 under srv5; then hardware with the FNX-1591.

**The standalone loader** gets the same probe (`LdDrive9`). Its `boot.s` test of `$1800` (the jumpers and ATN) stays as the second line of defence.

**Measured** (VICE, `Hook.test_dtb`/`HookNtsc.test_dtb`, two LOADs of the 177-block DTB file; lane G's figures from 7df2309):

| tree | PAL first | PAL second | NTSC first | NTSC second | `I0`+`M-W`+`M-E` (PAL) |
|---|---|---|---|---|---|
| lane G (7df2309) | 9.122 s | 9.367 s | 9.112 s | 9.359 s | 0.27 s |
| lane H (the probe) | 9.195 s | 9.459 s | 9.207 s | 9.470 s | 0.365 s |

**DTB 1.1** (VICE, default ROMs, `ldtool --hook`, `--allow-stock-save`, one run each): 5,764 B/s, 14.41x, PAL and NTSC (lane G: 5,838 B/s, 14.6x). LOAD 7.8 s; load and save verified, SAVE stock. The difference is the probe.

**Not run.**
- Hardware: no physical 1541, no FNX and no drive A in this lane.
- JiffyDOS ROMs. `LISTEN` and `UNLSN` go through the KERNAL's vectors; a JiffyDOS KERNAL answers them with its own code, which is not tested.
- A 1571 as the other device. The container has no 1571 ROM, so VICE's drive 9 never answered: a test with one hung in the KERNAL's `TKSA` turnaround on drive 9's error channel. It was dropped as no evidence either way.
- CMD drives, SD2IEC.
- Smoke: lab files only.

**Review (hostile, by the author).**
1. *A device switched on, or plugged in, after the probe.* Open. It answers the session's ATN edges: the old failure (DEVICE NOT PRESENT, drive 8 out of its DOS). The window is one LOAD, about 9 s.
2. *The retry hides a present device.* Rebutted by the protocol. A device n that is present is addressed by the `LISTEN`, so it holds DATA while the KERNAL holds CLK before `UNLSN`'s byte (ST never `$80`) and takes the byte (ST 0). A slow n gives `$03` at worst, and after 8 tries that counts as present. Runs: `test_drive9`, `test_drive9_1581`, `test_drive11` and `test_printer` give rst 11 on every LOAD, PAL and NTSC.
3. *The retry was found by accident.* Fixed. The first version (23d5e09) took any ST without bit 7 as present. It fell back on a bus with drive 8 alone: `Ld.test_bench`, `Ld.test_no_session`, `LdZones`, `LdMissing`, `LdK5.test_bench`, `LdName.test_run` and the second LOAD of `HookNtsc.test_dtb` failed, all with rst 11. A diagnostic build showed device 17 with ST `$03` right after autostart. With the retry, all 69 tests above pass on 875e2a9.
4. *On hardware, a busy drive 8 could give `$03` longer than 8 tries.* Open, but it fails safe: the stock LOAD, slow. Only hardware can show how often this happens.
5. *The probe talks to every device.* Rebutted: `LISTEN` and `UNLSN` carry no data and no secondary address. The other drive's error channel reads `73` (its power-on message, still unread) and then `00`, so it was not disturbed.
6. *0.1 s on every LOAD.* Accepted: DTB 5,838 to 5,764 B/s. Probing only 9 to 11 would save most of it, but a printer at 4 and a drive at 12 or above would then break the bus. Correctness first.
7. *JiffyDOS KERNAL.* Open: the owner's machine has one. The probe uses the KERNAL vectors, so it should hold; not run.
8. *Device numbers 0-3 and 31.* Rebutted: 0-3 are not IEC devices, and 31 is the UNLISTEN code itself.

## Hardware test kit

The first run of the hook on the real machine. `tools/hw/loadkit.py` builds two things:
- `build/loadkit/kit.d64`, for the physical disk: `H` (the product hook) and `X` (DTB's shape: 44,956 bytes, 177 blocks, a generated pattern in which no two blocks are alike).
- `build/loadkit/kit.prg` (`experiments/gcr/hwkit.s`), started by DMA. It drives itself, because a REST memory read halts the 6510 and breaks an IEC transfer. The harness sends nothing after the start until a fixed wait has passed, then reads once.

**By hand, before the run** (the harness cannot do these):
1. The physical 1541 (JiffyDOS drive ROM) is device 8 and switched on.
2. It is the only thing on the serial bus. Unplug the FNX-1591 (and any 1581 or printer) from the chain; do not only switch it off.
3. A floppy that may be overwritten is in the drive, not write protected, door closed.
4. The C64 Ultimate is on, with the JiffyDOS KERNAL, turbo off and CPU Speed 1, no cartridge, printer emulation off, its menu closed. Keep the screen on and in view. The harness refuses (before writing anything) another KERNAL, another CPU speed or an enabled printer; it cannot see a cartridge or the external bus.
5. On the runner: `BREADBIN_ULTIMATE` (or `.breadbin-local.env`), `ca65`, and for `--write-disk` `NIBBLER=<local path of keym.d.nibbler.prg>` (`tools/hw/README.md`).
6. The owner's go. During the run nothing else touches the machine: no menu, no web page, no other REST client.

**Run** (from the repo root; it takes the `ultimate` lock itself):

```sh
python3 tools/hw/loadkit.py run --dry-run                       # no hardware: the flow against a fake
NIBBLER=<path> python3 tools/hw/loadkit.py run --write-disk     # write kit.d64, then the fixed steps
python3 tools/hw/loadkit.py run --soak 40                       # same disk: the fixed steps and 40 more LOADs
```

A run waits a fixed time before its one read: about 8 minutes for soak 0, 38 for 40, 83 for 100, plus about a minute for `--write-disk`. Start it where nothing limits a command's run time. The disk does not depend on `--soak` (0 to 100), so one write serves every run of one tree. After a change to the hook, write again: the program refuses an `H` that is not this build's.

**What the harness changes, and puts back:** the software IEC drive goes to `Disabled` (with a reboot) and the emulated drives A and B go off; they, the KERNAL ROM and drive A's bus number return to what they were, also after a failure, Ctrl-C or a kill (not `kill -9`). Aborting during the wait reboots the machine: that run is void. It never reloads the configuration from flash. `--write-disk` is `tools/hw/write-physical.sh`, with its own changes and restore; an interrupt waits for it to finish. It leaves `kit.d64` mounted on drive A (not undone). That script has not run end to end in its current form.

**Steps** (one screen line each: number, name, SA, mm:ss since the start, the LOAD's seconds, `R` the hook's reason, `E` the error channel, `OK` or `F` and the verdict bits in hex):

| step | what | expected |
|---|---|---|
| (install) | the ROM's `LOAD "H",8,1`, checked by end address and Fletcher sums, then run | |
| COLD, WARM, WARM | the first LOAD after the install, then two more (SA 1, 0, 1) | `R00 E00`, 177 blocks |
| ROM | the original `ILOAD` | `R--` (hook not run) `E00` |
| AFTROM x2 | the hook after the ROM has used the drive | `R00 E00` |
| MISSING | `LOAD "NOPE"` | FILE NOT FOUND, `R06`, the channel `62` then `00` |
| AFTMISS, SOAK x N | | `R00 E00` |

Every LOAD is compared byte for byte with the pattern, and the memory around it (`$1F00-$CFFF`) with its fill. Wrong bytes or a wrong KERNAL result end the run after one CONTROL step, the ROM's LOAD of `X`: if CONTROL is wrong too, suspect the disk; if it is right, the loader. A fallback with right bytes fails its step (`F08`) and the run goes on. Border green: pass; red: fail. Verdict bits: 01 KERNAL result, 02 file bytes, 04 outside the file, 08 path, 10 error channel, 20 block count. Reasons: 1 KERNAL call, error channel or ID, 2 boot, 3 session, 4 track, 5 DOS not back, 6 directory, 7 address or size, 8 chain, 9 RUN/STOP, 10 disk ID, 11 another device.

**The log** (`build/loadkit/run-<time>.log`): the screen, and per step the clock time it began, seconds, B/s, reason, error channel, rejected and rescued blocks. Exit 0 pass, 1 a failed step, 2 refused, harness failure, or no complete result (hang or short wait; `--wait` overrides the default of 90 s + 45 s a step). After the read the harness restores the configuration, which usually reboots the machine: the logged screen, and what you saw and heard before, are the evidence. If the read itself failed (network), the restore probably failed too (the log says `config NOT restored`) and the machine still shows the result: before anything else run `python3 tools/hw/loadkit.py read`, then put the settings in the log's `before:` line back by hand.

**What it answers** of the "only hardware" questions: the DOS coming back after QUIT (`R05`, `E`), the head left where `$22` says (WARM and AFTROM: `R10` or `R04` if not), the spin-up without `I0` (rejects), the probe on a real bus (`R11`), and the JiffyDOS KERNAL and drive ROM. **It does not answer:** SAVE after a LOAD, other devices on the bus, a disk swap, RUN/STOP, or the NTSC clock (the System Mode is used as found and logged; NTSC-50 runs the PAL clock). Listen to the head: a knock is a finding even when the step passes.

## The burst: LOAD at 8 kB/s (2026-12-11)

Built in the lab tree (1a8d298 to b0ee948). LOAD's read phase only; SAVE, the directory and the reads that want raw GCR still use the old send.

**Why the floor was where it was.** A block's data takes 8.5 ms to pass the head, and the next wanted header comes whole sectors later, so a track costs a whole number of revolutions. The old send took 18.5 ms a block (72 drive cycles a byte: ATN handshake for every bit pair) and so 3 revolutions in every zone, 6,158 B/s in DTB. Nothing that leaves the send above 9.9 ms moves that in zone 3 (tracks 1-17); anything below does, by a third. Shaving the setup could not reach 7 kB/s alone: about 1.3 s of a 7.3 s LOAD, most of it the drive's motor, seek and upload.

**What it does.** The handshake goes and the two clocks are trusted for half a block at a time.
- *The drive* (srv5's `sgo`, `g0`, `sl4`) sends a block as two passes of 128 bytes and the last four bytes. Each pass starts with a four-edge ATN synchronisation, then a bit pair every 8 cycles: 32 cycles a byte, its GCR still raw. 8.9 ms a block with the syncs and the turnaround.
- *The host* (h4.s, `BST`) reads a byte and pushes it: the buffer is the stack page, saved around the LOAD. Screen, sprites and IRQs are off (the owner allows a blanked loader). The block is decoded from `$0100` afterwards, while the drive reads the next.
- *Drift* is what limits a pass: 128 bytes is 4 ms, in which a crystal 100 ppm off the other's moves 0.4 µs. The sampling point against the pair's window: 0.52 µs late at worst and 3.99 early on PAL, 0.69 and 3.53 on NTSC (the read gaps are patched, as before).
- *A bad byte is a rejected block,* never a wrong one: header checksum, block checksum and chain link are checked as before. 24 rejects end in the ROM's LOAD. An NMI in a block spoils it on purpose (`nmf`).

**The interleave.** LOAD predicts a track's chain from the DOS's rules; a wrong guess costs a command, and at two revolutions a track a command is a third of it. Two faults showed in whole-disk loads (the fourth file 5,176 B/s, the others 7,050 to 7,650):
- A file whose first block is alone on its track left LOAD guessing 10 for the next. It now starts at 6 (SAVE's, JiffyDOS's 1541's), and a track's first pair is tried as the last K, 6, 10, then the smallest.
- SAVE's skew into a new zone wrapped by the sector count of the track the head was on, not the one the block goes to: 31/12 linked to 0, not 1. `v_nx` asks the DOS (`$f24b`). `HookSaveSkew` is the test: 38 commands before, 5 after.

**Measured** on the physical 1541 (stock DOS ROM, JiffyDOS KERNAL, NTSC-50):

| | before | now |
|---|---|---|
| DTB 1.1, LOAD | 5,167 to 6,158 B/s | 8,028 to 8,174 B/s (seven runs, 0 bad bytes) |
| DTB 1.1, SAVE | 3,079 B/s | 3,079 B/s |
| four 149-block files over the whole disk, first two commits' build | | 7,650 / 7,364 / 7,050 / 5,176 B/s |
| the same, with the interleave fixes | | 7,534 / 7,370 / 7,098 / 6,564 B/s, 10 or 11 commands a file, 0 bad bytes |

The resident part went from 6,110 to 5,772 bytes.

The fourth file lies on tracks 25 to 35, where a revolution holds 17 or 18 blocks, not 21; it has the same 1.3 s of setup over 38 kB. A DTB-sized file there would not make 7 kB/s by much, if at all.

**What is left.** The setup, about 1.3 s: 18/0 and 18/1 in one pass (210 ms), block 0 read alone (150 ms), the upload (550 ms). In the send nothing: zone 3 in one revolution would need interleave 1 and a block sent in the 1.0 ms between two sectors.

At e681f82: 8,174 B/s (JiffyDOS KERNAL, NTSC-50), 8,028 (PAL), 8,325 (stock KERNAL, NTSC-50), SAVE 3,038 to 3,079, 0 bad bytes.

**Not measured:** the NTSC clock and a JiffyDOS drive ROM on hardware with this build (both pass in VICE); other makes of 1541.

## A screen-on build: design notes (2026-12-11, not built)

The owner plans a best-effort screen-on alternate for the package, below the blanked floor. Nothing here has run; the rates marked *est.* are arithmetic. The speed comes in whole revolutions, so what matters is which step the send fits: the next wanted header must come round after it. The room is (step × the sector time) − 8.5 ms of data − 0.6 ms of header and gaps, turnaround included:

| zone (sector time) | 2 revolutions | 3 revolutions |
|---|---|---|
| 3, tracks 1-17 (9.5 ms) | 9.9 ms | 19.4 ms |
| 2, 18-24 (10.5) | 12.0 | 22.5 |
| 1, 25-30 (11.1) | 13.1 | 24.2 |
| 0, 31-35 (11.8) | 14.4 | 26.2 |

**A: the old loop, 2fb9d81's.** The host paces each bit pair by an ATN flip, so a bad line or a sprite only makes it late, never wrong. Take that tree and leave `hm9`'s `$d011`/`$d015` writes out (and `hout`'s). Its 18.5 ms send grows past 19.4 with bad lines, so zone 3 goes to 4 revolutions: the file phase was 7.55 s screen on against 6.55 blanked (b6f8d03, VICE), so about 5,400 B/s in DTB on the drive *est.* (6,158 blanked). It does not shrink far: 15 of a pair's 19 cycles are the drive's poll and answer, and Krill's loop sits at the same 72 to 75 a byte. On the current tree it is srv5's `RES` send and `SND_KR` back under a define, with `BST` off.

**B: the burst between bad lines. Recommended.** The burst needs about 33 cycles a byte that nothing steals; between two bad lines there are 441 (PAL: 8 lines of 63, less the 63 of the bad one).
- *Eight bytes a window, 32 windows and the last four bytes.* Sync (about 45) + 8 × 33 = 310 of the 441. The drive's code barely changes: `sgo`'s pass becomes 8 bytes (`ldy #2`) and the passes 32. It waits at `g0` for the host's edge as long as it must.
- *The host* waits, before each pass's T0, for `$d012 & 7` to be the line after the bad one. It takes YSCROLL from `$d011` once at the start (IRQs are off, nothing moves it after). The same rule in the border, for simplicity: 504 cycles a window, about 16.6 ms a block whatever the raster is doing.
- *So:* 16.6 < 19.4: zone 3 at 3 revolutions, where the blanked old build was. About 6,000 B/s in DTB *est.*
- *Then, if wanted:* ten bytes a window (about 375 of 441), and back to back in the border. About 11.6 ms on average, 13 at worst: 2 revolutions in zone 0, perhaps 1, not zone 3 (9.9 is out of reach with bad lines).
- *Sprites off still.* One sprite in a window moves the reads. Or: `$d015` not 0, use A.
- *The rest stands:* the buffer in the stack page, `nmf`, `MAXJ`, the NTSC patch points (65 × 8 = 520 cycles a window, more room). A window judged wrong is a rejected block, not wrong bytes.

**C, not worth building:** FLD or a shortened screen (the display moves or goes, so the point is lost); a burst with a retry on a bad line (25 a frame, so nearly every block is hit).

**Either way:** raster splits and music stop, since LOAD runs with IRQs off; SAVE needs its raster guard back (before 9d6d76b: 2,512 against 3,058 B/s in VICE, JiffyDOS ROMs). Make it an assembly define with two `H` files: the tables and the send differ, and there is no reason to carry both resident.

## 1581 LOAD on hardware: the hook against the ROM path (2026-12-13)

Measured on the 1581 clone (device 8 after a software renumber), DTB's 44,956 bytes, JiffyDOS C64, 1541 off the bus,
`tools/hw/dtbhw.py --drive81 --no-1541 --trace` (the IEC bursts of the LOAD from the debug stream):

| path | LOAD | first block | blocks (177) | track/side changes |
|---|---|---|---|---|
| ROM (hook fell back) | 5,838 B/s, 7.7 s | 1.2 s | 36.7 ms each | inside the ROM's pace |
| hook, boot stream PBD 18 | 4,451 B/s, 10.1 s | 2.9 s | 27.2 ms pitch (19.2 wire + 8) | 8 x ~0.27 s |
| hook, boot stream PBD 10 | 4,635 B/s, 9.7 s | 2.5 s | same | same |

Hardware findings the VICE tests do not show: PBD 2 and a motor-on write (`lda $4000 / and #$fb / sta $4000` in
boot81) each make the hook fall back to the ROM LOAD (no "up" within hsup's 1.1 s). PBD 10 and 18 engage. A run with
the clone off the bus or at the wrong number also looks like a fallback; check the device first.

Where the 9.7 s go: 1.3 s boot stream and handshake, 1.2 s directory, spin-up and first track, 4.8 s wire,
1.4 s of 8 ms per block between blocks, 2.1 s of side and track changes (one revolution of 200 ms plus the step).

### Plan B (primary): beat the ROM path with what is there
1. Per-block pitch (8 ms of 27.2): find what the host and drive do between a block's last byte and the next block's
   first; it is shared with the 1541 hook, so a win there lands on both. Check whether the host's copy/chain work
   can overlap the drive's next send, and whether the drive's `ck`/`hk` tail can shrink.
2. First-block wait (1.2 s after the stream): start the motor early by a way that survives hardware (the DOS's
   own routine with DSTATE set, not a port-A read-modify-write; test on hardware only), and issue the directory
   job's seek while the stream is still running if the drive allows it.
3. Stream length: PBD between 4 and 10, one hardware run each (2 fails).
4. Gate: the hook is used on a 1581 only if it beats the ROM path on hardware (5,838 B/s); otherwise the mixed-bus
   hook (S4) leaves the 1581 to the ROM LOAD.

### Plan A (fallback, only if B is not enough): read-ahead with direct WD1770 driving
The ROM job is synchronous (`BRK` through $FF54 waits for the job) and the controller's cache holds one side. Shape:
1. Drive the 1770 from srv81 itself: seek, then read-track into a second 20-page side buffer, polling the status
   between blocks of the wire, never inside a bit window.
2. Two side buffers (2 x 5 KB) do not fit under the $073a limit with the code: the buffers go in the DOS's idle
   RAM ($1000-$1FFF is free on the 1581 apart from the job queue; verify on hardware), the code stays small.
3. Order the next side's read for the revolution the wire is on: the side change then costs the step alone
   (about 3 ms a track plus the side select), not a revolution plus the step. Best case: 2.1 s becomes about 0.3 s.
4. Risks: the 1770's DRQ needs service at 2 MHz inside the wire's polls; the ROM's IRQ and our `sei`; the clone's
   FDC emulation timing. Prove the track read in the Srv81 lab (VICE has no 1770 timing, so hardware only).
Best case with A and B: about 6,100 B/s; the 6,600 floor needs the per-block pitch cut as well.

### Burst on the 1581 (2026-12-13, hardware)
The burst send runs on the 1581 clone: 133 cycles per two bytes at 2 MHz, which matches the NTSC host's timing. The
data phase of a track side is about 10.2 ms a block (20 blocks per 204 ms, 240 ATN edges), with about 280 ms of
side change between sides; the 177 blocks of DTB's file take about 5.2 s of wire, so about 6,900 B/s end to end
if the hook finishes cleanly.
Two faults stand between that and a pass of the gate (5,838 B/s, 5 runs, no fallback):
1. The hook declined at the start (rst 11): the bus probe gave up after 8 retries on a drive that answers ST 3 while
   it decides. The retry count is 80 now (3 of 3 runs engaged).
2. The LOAD ends with rst 8 and the ROM reloads the whole file (13.7 s, slower than the ROM's 7.7 s). The stream
   completes; the failing check is after it (fhk not 0 or 2, or the last block never seen), not a bad block.
   Not read out yet: the fallback exits go to the ROM's LOAD without a debug copy.
Reading the trace: a hook burst has the PC in $E0xx-$E6xx; the ROM path shows PC fb09 with no ATN edges. REST
readmem sees the CPU's view, so hook variables under the KERNAL ROM read wrong: debug into low RAM ($03D0), not
the labels. If fault 2 is not found by 2026-12-20, the 1581 path is guarded off (rst 12, the ROM LOAD).
