# `fast` v2: a resident drive server on our own GCR (proposal, 2026-11-26)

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
3. The bus probe and the fallback rule above, decided with the owner before the module is built.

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

**Results.** VICE, the same tracks as `Srv2`, on 446ddd8 (361 s). Every block is byte-exact with the checksum right, in all three modes. Each cell is ms a block / revolutions a track:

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

**How firm these are.** Each cell is one run. Revolutions are measured from the start, so they include a random wait of up to one sector for the first header. Differences of a tenth of a revolution (2.99 against 3.13) are noise; the one-revolution steps are not. A second run on a6f7476 (the checksum gap at 30) reproduced every cell within that noise; on track 19, screen on and on + sprites swapped (3.94 and 4.13). `Srv2` in the same run: 3.99 to 5.16 screen on.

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

**What it is.** `sil.s`, 121 bytes, position independent. The host uploads it with `M-W` into the buffer the DOS hands out for a `#` channel; the buffer number is the first byte read from that channel (the lab read 0, `$0300`). `M-E` starts it in the DOS's command context, and it ends with `RTS`. Open files, channels and the BAM are untouched, so drive 9 is a DOS drive again afterwards. No reset, unlike the active drive.

**How it follows ATN.** A 1541 pulls DATA in hardware while ATN (`PB7`) differs from `ATNA` (`PB4`). A passive drive must therefore copy every ATN edge into `ATNA` about as fast as the active drive answers.
- **ATN released.** The drive polls VIA1's interrupt flag register (`bit IFR`/`bpl`). With interrupts off, bit 7 is the OR of the enabled flags: CA1 (the ATN assert edge, already set up by the DOS) and T1 (ours, `IER=$C0`). One test catches both the edge and the timeout, so the timeout adds nothing to the loop.
- **On the flag.** It writes `ATNA` on first, at most 13 to 14 cycles after the edge, then checks T1 (`bvs`).
- **ATN asserted.** It polls `PB7` and turns `ATNA` off on release.
- **One chore per edge.** After the assert it clears CA1 (`bit PA`); after the release it restarts T1 (`stx T1CH`, which also clears T1's flag). Each chore ends by about 20 cycles after its edge. The next edge comes at least 18 host cycles later (17.6 drive cycles at NTSC), and the poll is back by 21, so that edge is still seen within 13.
- **A first draft had a flaw.** It restarted T1 and cleared CA1 both after the assert. That pushed the release poll to about 28 cycles, and the release could then go unanswered for up to 16. Caught in review, before the first run.

**The exit signal.** The host holds CLK and DATA with ATN released. K timeouts in a row that each see both lines held end it, between K × T and (K+1) × T. The lab uses T = 8.2 ms (`TH=$20`) and K = 4, so 33 to 41 ms; the host holds the lines for 60.
- **Why only a timed level.** Under a host stall, burst data can leave any CLK/DATA level on the bus, so no level alone is safe. The active drive's busy after an ack is CLK only, which never shows both lines held.
- **What it requires of the kernel.** The kernel must not stall a burst for K × T with ATN released while the active drive shows both lines held. This invariant goes into the module's contract.
- **A cost of the zero-cycle timeout.** A timeout with no edge leaves `ATNA` on with ATN released for about 10 cycles, so drive 9 pulls DATA that long. This happens once every T, and only when the bus is quiet: the active drive busy, or the exit signal. Nothing reads DATA then: the host waits on CLK for ready. The kernel's slow path must not, though. Its first talk to the bus after a burst is the exit signal, so any glitch overlaps a level it holds itself.
- **Start.** The drive holds DATA; the host answers by holding CLK; the drive releases DATA and mirrors; the host releases CLK.
- **Return to the DOS.** T1 off in `IER`, the T1 and CA1 flags cleared (no stale ATN edge for the DOS), the port value restored, `plp`, `rts`.

**The lab** (`test_gcr_write.Sil`, C64 side `h9.s` on the stock KERNAL). A second 1541 is drive 9 with a blank disk.
1. `h9` p1: OPEN `TEST,S,W` on drive 9 and write 300 bytes (more than a buffer, so the DOS has written a block). Open `#`, read the buffer number. `M-W` the silencer, `M-E`, handshake.
2. ATN bursts from drive 8 (`Srv3`'s send) on tracks 19 and 31, screen on and screen on + 8 sprites.
3. Drive 8 is given back by a reset. `h9` p2: the exit signal, 200 more bytes into the same file, CLOSE, the error channel, CLOSE 15.
4. The D64 of drive 9 is read back: `TEST` must be the 500 pattern bytes.

**Results** (VICE, PAL; on f290df8, 257 s). Every block byte-exact. The error channel reads `00, OK,00,00` and `TEST` reads back all 500 bytes. Times match `Srv3` without drive 9: track 19 4.07 and 4.09 revolutions, track 31 3.03 and 3.02 (screen on, on + sprites). The control (57c1f09) runs the same burst with drive 9 left in its DOS: all 19 blocks bad. So the test sees a drive that is not silent.

**Not tested yet.**
- **Margin.** The silencer's latency against the host's read gap. A sweep of the host gap down from 14 with drive 9 on would show how much the silencer costs against the active drive alone.
- **Hardware and NTSC**, together with the owner (above). The 13-cycle bound holds on paper at NTSC's slower drive-to-host ratio; VICE has run only PAL. VICE's VIA may not model the flag sync delay of a real 6522 (a cycle or so).
- **JiffyDOS in drive 9.** It changes the DOS that the silencer returns to, not the silencer itself (stock VIA use). One run with the owner's JiffyDOS 1541.
- **A 1571 or 1581 as the passive drive.** Different hardware: ATN acknowledgement in the 1581 is a CIA and gate, not `PB4` on a VIA. Out of scope for now (non-1541 devices are nice-to-have), and a reason for the probe in step 3 to refuse the ATN link.
- **A stall test.** The host stops in mid-burst with ATN released, both lines held, for longer than K × T. By the invariant above it must not happen; a test would show what breaks (drive 9 leaves while the burst goes on, and its DATA pull ruins the rest).
- **The DOS at `M-E`.** The lab assumes no job is running when `M-E` executes. True after an `UNLISTEN` with the file's buffer written; for a drive in the middle of a job queue (a write in flight), the silencer should wait for the job queue to be empty first. Not built.

## Acceptance: the head-to-head (owner, 2026-11-26)

Once v2 is a module, run three configurations end to end, same workloads, VICE and hardware: `fast` v1, "JiffyDOS everywhere" (`JIFFY=1`, JiffyDOS ROMs in the C64 and drives), and `fast` v2. Each run states the pool size, the ms a block for sequential read and for write, and the caveats. The questions it answers:
- **Keep v2, remove v1?** The owner's prior: yes, unless v2's caveats are too ugly (DOS-free drive, mode switches, out-of-order delivery, multi-drive bus).
- **Prefer v2 over `JIFFY=1` where JiffyDOS is everywhere?** The owner's prior: only if one accelerated path is worth a marginal gap, because it simplifies.
- **`fast` as a default module, enabled, with opt-out to reach a slow path?** A product decision. It probably costs pool unless the kernel is overhauled to integrate it. Bring numbers, caveats and risks, and a recommendation.

## What has to be built, in order

0. **Bootstrap.** Every lab piece is poked and started by the debugger. Under a live DOS its stack is in page 1 (`$0100` up from the DOS's stack pointer) and its buffer pointers in zero page, so `gen.s`, `gen_rd.s` and the jobs cannot be written there by `M-W`. A short loader in a DOS buffer (`M-W`, `M-E`) takes the drive (`SEI`, its own stack pointer), then receives the rest on the fast protocol. Hater finding on `gen_rd` (2026-11-26).
1. **Sender with the permutation folded in** (lab; done, measured above). `rd` then the send of the stack page in v1's protocol, to a host receive loop in the lab. Measure T, with the screen on.
2. **Server loop** (lab; done for one track, measured above: no command loop, seek or header map yet). Command, seek, header map of the track (one revolution, or learnt from reads), read a set, send in arrival order. Measure ms a block across a track, per zone.
3. **Timeouts.** A sync or revolution count everywhere `rd` and the server wait. The lab code has none; a resident server without them hangs the drive on a missing sector.
4. **Errors.** `rd` does not see invalid GCR (`fast-io.md` 18.20). The host compares the checksum. On a mismatch it retries and then falls back to a DOS read, which means resetting the drive to the DOS: costly, rare, and it must be safe.
5. **Write mode.** Switch, `wr2` per sector, verify by reading back (a mode switch again, or a raw compare against the written GCR, which `rd`'s tables cannot do; open).
6. **Integration as a module** (`fast` v2 or a new name). This includes what the kernel must stop assuming about the drive (DOS channels, the `#` buffer, the status channel) while the server owns it.

## Questions for the owner

- **Resident and DOS-free.** Is it acceptable that, while `fast` v2 is loaded, the drive is not a CBM DOS device (no command channel, no directory from the DOS) until it is reset? v1 is a guest of the DOS; v2 would be the drive's OS.
- **Out-of-order delivery.** The host receives the blocks of a request in the order the disk serves them. Is that acceptable at the block-layer interface, or must the module reorder?
- **Disk swaps.** The DOS's own change detection is gone (the server would have to watch the write-protect sensor itself, as the DOS does). v1's held-block rule (18.16) would carry over.
- **The ATN link** (Krill's shape, above). It requires silencing every other drive on the bus for the length of a burst, and falling back to the CLK/DATA window when any device cannot be silenced. Is that acceptable for Breadbin's bus, given a silencer that returns to the DOS rather than resetting it? *Owner, 2026-11-26: approved as a line of inquiry, robust without overreach (path step 2). The probe and fallback rule (step 3) are still open.*
- **Hardware first or VICE first.** SBX (`$CB`) on the Ultimate's emulated drive is unverified. One `rd` run under the lock would settle it before more is built on it.
