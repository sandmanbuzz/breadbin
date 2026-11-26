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
- **Blanked: the drive is the critical path.** After busy (cycle 49) it spends about 46 cycles before it signals ready: the loop, `PLA` and the shifts. With the handshake latency, that is about 110 a byte. The host's own loop is about 93, so shrinking the drive alone gains about 15 cycles a byte.
- **Screen on: the guard costs about 54 cycles a byte.** It waits whenever a bad line is under 3 lines away, which is 3/8 of the time, and the check itself runs every byte.
- **The floor of a per-byte handshake** is about 90 to 100 cycles: four pairs about 10.5 cycles apart (the drive's 7-cycle poll for go sets the spacing), the store, status and busy, and the two edges. That is about 25 ms a block: interleave 3 to 4, about 35 ms a block.
- **Faster means no handshake per byte.** One option: the host clocks each pair on ATN, which is badline-proof and needs no guard, about 60 cycles a byte with the screen on. Caveat: every other drive on the bus pulls DATA in hardware when ATN falls, and the owner's bus has several. That needs a hardware look before anything is built on it. Clocking on CLK with one bit on DATA works on a shared bus, but is no faster than today blanked.

By the arithmetic above (T is 29.8 to 43.9 ms plus the end of the decode), the server loop should give about 40 to 55 ms a block across a track, against v1's 113. Step 2 measures it.

## Step 2 measured: the server loop (2026-11-26)

`srv.s` (drive) and `rxs.s` (C64). The host asks for every sector of the track. The drive takes each wanted sector as its header comes round and decodes it in the pass, then sends the sector number, the block and the checksum: 258 bytes in snd's protocol. The header's sector and track are decoded with `rd`'s own tables and compared in permuted form, so the server needs no tables of its own. In read mode the code is the $0200 page plus 159 bytes of zero page. `rd`'s loop, snd's window and the host's window are shared include files (`rdloop.inc`, `sndwin.inc`, `rxwin.inc`). VICE, `test_gcr_write.Srv`: every block byte-exact, checksum right:

| track (sectors) | screen on: ms a block | revolutions a track | blanked: ms a block | revolutions |
|---|---|---|---|---|
| 1 (21) | 58.1 | 6.08 | 48.1 | 5.03 |
| 18 (19) | 63.2 | 5.97 | 42.1 | 4.01 |
| 25 (18) | 55.6 | 5.01 | 45.1 | 4.08 |
| 31 (17) | 58.7 | 4.98 | 47.1 | 3.98 |

v1 is 113 to 115 ms a block on hardware, so the screen-on figure is about 2×, with one request a track instead of an `M-E` a block. The first block takes 43 to 58 ms: the wait for a wanted header, the read and the send. The steady rate is the send time rounded up to whole sectors. That leaves T as the only lever, and every sector it gains under one sector time saves a sector a block:
- **Two bytes a handshake.** Eight pairs in one window, about 85 cycles. This halves the round trips, about 85 cycles a byte blanked (T about 22 ms, interleave 3 to 4). The drive prepares two bytes before ready; the host does the second store after busy.
- **A shorter guard.** With a window that ends at most 2 lines after the raster read, `cmp #2` is enough. That makes the wait probability 2/8 rather than 3/8, worth about 15 to 20 cycles a byte with the screen on. It needs a cycle check against the bad line's start, cycle 12 to 15 of the line.
- **The drive's preparation.** About 15 cycles a byte while the drive is the critical path (blanked).
- **Out of reach with a handshake per byte or two:** interleave 2 (T under one sector, about 37 cycles a byte). That takes a host-clocked or block-synchronous protocol, with the multi-drive caveat above.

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
- **Hardware first or VICE first.** SBX (`$CB`) on the Ultimate's emulated drive is unverified. One `rd` run under the lock would settle it before more is built on it.
