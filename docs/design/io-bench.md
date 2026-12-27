# The OS IO bench (LP0, 2026-12-13)

The gate table of `transition-0.2.md` section 4: one repeatable measure of the OS's own IO, per bus path and per drive type, so that "beats `JIFFY=1`" is a number and not an opinion. VICE only, in the container. Hardware is not in it yet.

## How to run it

```sh
tools/iobench.py                     # every cell, 4 at a time (4 VICE slots); a markdown table on stdout
tools/iobench.py --only 1581         # the cells whose name holds the text
tools/iobench.py --list              # the cells, and the ones skipped for want of a ROM
tools/iobench.py --nowarp            # real speed: a cross-check, the times must not move
BREADBIN_IOBENCH="drive=1581 mods=d81,fast2" LAB=1 tools/ci/run.sh test-only T=tests.iobench_vice   # one cell
```

`tests/iobench_vice.py` is one cell. It has no `test_` prefix, so the shards do not run it. A full table is 19 cells, about 25 minutes at `--jobs 5`.

**A cell** is a drive, a ROM set, a kernel and the modules loaded:
- **Drive:** `boot` is the file set under `/bench` on the boot 1541 itself. `1541`, `1571` and `1581` put the set on drive 9 (a d64, a d64 in the 1571's 1541 mode, or a d81), mounted at `/mnt`, with the boot 1541 on drive 8.
- **ROM:** `stock` is VICE's ROMs. `jiffy` is the JiffyDOS KERNAL and drive ROMs from `BREADBIN_CI_JIFFY` (`--jiffy`, default `~/.cache/breadbin-ci/jiffy`). A drive type gets the jiffy cells only if that directory holds its ROM: `JiffyDOS_1541-II.bin`, `JiffyDOS_1571.bin` or `JiffyDOS_1581.bin` (`run.sh` now passes the last two to VICE when they are there).
- **Kernel:** `std` is `JIFFY=0`, standard IEC only. `jiffy` is `JIFFY=1`, today's default.
- **Module:** `fast` (needs `JIFFY=1`) or `fast2` (the 1581; run on both kernels). Every cell is built with `LAB=1`, so `fast2.km` is on the disk.

**The file set:**
- `big`: 8,192 bytes of xorshift32 data (seed `$2545F491`, no runs).
- `e`: empty.
- `d/`: 16 files of 200 bytes.

**The operations,** in this order, each one command at the shell (`D` is `/mnt`, or `/bench` on the boot drive):

| op | command | what it measures |
|---|---|---|
| null | `cat D/e` | a command's fixed cost: exec of `cat` from the boot drive, an open, a close |
| walk | `ls -l D/d` | a directory and 16 inodes |
| read | `cat D/big > /dev/null` | a sequential read of 33 blocks |
| write | `cp D/big D/c;sync` | a read and a write on the same drive, to the disk (the write-back cache is flushed) |
| readback | `cat D/c > /dev/null` | the copy, read back |

The host then reads `/c` out of the image and compares it with `big`. `bad` is the number of wrong bytes, and every cell must show 0.

**The clock.** A monitor breakpoint on the kernel's `proc_exit` and VICE's stopwatch time each op from the RETURN to the last process exit, in emulated seconds. Warp therefore does not change the numbers. The same cell (`1541/jiffy/jiffy/fast`) at real speed and in warp agreed within 0.35 s an op: null 3.11/3.46, walk 8.95/9.29, read 30.17/30.50, write 280.48/280.62, readback 31.22/31.87 (that run used a 16 KB `big`).

**The columns:**
- `read B/s` is 8,192 over the read's time. It includes `cat`'s exec.
- `net B/s` takes the null op's time off first. It is the drive's sequential rate, but it is rough where the read is short next to null (the fast2 rows).
- `carried` and `fell back` are the module's counters over all five ops. They include the boot drive's blocks when `fast` serves drive 8.
- `k retry/fail` is the kernel's (`IOSTAT=1`).
- `jif` is 1 when the kernel used the JiffyDOS protocol on drive 9's reads.

## The baseline (24ccb09; the `1571/jiffy` and `1581/jiffy` rows f6b52ba, the same kernel and module sources; VICE PAL, emulated s)

| cell (drive/ROM/kernel/module) | null | walk | read | write | readback | read B/s | net B/s | carried | fell back | k retry/fail | jif | bad |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| boot/stock/std/- | 9.64 | 30.10 | 38.20 | 354.14 | 39.80 | 214 | 286 | - | - | 0/0 | - | 0 |
| boot/stock/jiffy/- | 9.64 | 107.77 | 37.07 | 360.14 | 40.26 | 221 | 299 | - | - | 0/0 | 0 | 0 |
| boot/stock/jiffy/fast | 5.11 | 57.23 | 15.39 | 233.68 | 17.59 | 532 | 796 | 456 | 0 | 0/0 | 0 | 0 |
| boot/jiffy/std/- | 6.35 | 21.78 | 33.51 | 271.42 | 35.10 | 244 | 301 | - | - | 0/0 | - | 0 |
| boot/jiffy/jiffy/- | 3.82 | 41.72 | 17.41 | 133.10 | 18.83 | 471 | 603 | - | - | 0/0 | 1 | 0 |
| boot/jiffy/jiffy/fast | 2.86 | 30.97 | 13.12 | 132.79 | 14.74 | 625 | 799 | 440 | 0 | 0/0 | 1 | 0 |
| 1541/stock/std/- | 9.36 | 27.09 | 39.13 | 298.59 | 40.29 | 209 | 275 | - | - | 0/0 | - | 0 |
| 1541/stock/jiffy/- | 9.78 | 27.26 | 39.36 | 300.71 | 40.29 | 208 | 277 | - | - | 0/0 | 0 | 0 |
| 1541/stock/jiffy/fast | 7.14 | 21.74 | 34.78 | 330.81 | 36.38 | 236 | 297 | 72 | 2 | 0/0 | 0 | 0 |
| 1541/jiffy/std/- | 6.81 | 21.32 | 35.35 | 243.71 | 35.37 | 232 | 287 | - | - | 0/0 | - | 0 |
| 1541/jiffy/jiffy/- | 4.12 | 11.24 | 18.31 | 113.62 | 18.99 | 447 | 577 | - | - | 0/0 | 1 | 0 |
| 1541/jiffy/jiffy/fast | 3.46 | 9.29 | 17.54 | 130.67 | 18.47 | 467 | 582 | 74 | 0 | 0/0 | 1 | 0 |
| 1571/stock/std/- | 9.42 | 26.83 | 39.18 | 295.20 | 39.99 | 209 | 275 | - | - | 0/0 | - | 0 |
| 1571/stock/jiffy/- | 9.57 | 27.20 | 39.27 | 297.10 | 40.16 | 209 | 276 | - | - | 0/0 | 0 | 0 |
| 1571/stock/jiffy/fast | 6.90 | 20.70 | 34.55 | 326.23 | 36.13 | 237 | 296 | 74 | 0 | 0/0 | 0 | 0 |
| 1571/jiffy/std/- | 7.58 | 23.95 | 36.91 | 291.44 | 37.25 | 222 | 279 | - | - | 0/0 | - | 0 |
| 1571/jiffy/jiffy/- | 4.53 | 11.93 | 19.36 | 150.84 | 19.81 | 423 | 552 | - | - | 0/0 | 1 | 0 |
| 1571/jiffy/jiffy/fast | 3.80 | 10.26 | 18.50 | 165.79 | 19.65 | 443 | 558 | 74 | 0 | 0/0 | 1 | 0 |
| 1581/stock/std/- | 9.10 | 26.59 | 33.24 | 269.53 | 34.65 | 246 | 339 | - | - | 0/0 | - | 0 |
| 1581/stock/jiffy/- | 9.34 | 26.69 | 33.67 | 272.68 | 35.12 | 243 | 336 | - | - | 0/0 | 0 | 0 |
| 1581/stock/jiffy/fast2 | 9.93 | 18.91 | 12.47 | 127.83 | 13.31 | 657 | 3227 | 270 | 0 | 0/0 | 0 | 0 |
| 1581/stock/std/fast2 | 9.85 | 18.66 | 12.23 | 127.57 | 13.31 | 670 | 3441 | 270 | 0 | 0/0 | - | 0 |
| 1581/jiffy/std/- | 7.46 | 23.21 | 30.61 | 266.08 | 32.10 | 268 | 354 | - | - | 0/0 | - | 0 |
| 1581/jiffy/jiffy/- | 4.50 | 12.16 | 10.78 | 119.85 | 11.77 | 760 | 1306 | - | - | 0/0 | 1 | 0 |
| 1581/jiffy/jiffy/fast2 | 4.80 | 10.63 | 6.82 | 113.53 | 7.66 | 1201 | 4051 | 270 | 0 | 0/0 | 1 | 0 |
| 1581/jiffy/std/fast2 | 8.17 | 15.26 | 9.93 | 123.99 | 10.85 | 825 | 4638 | 270 | 0 | 0/0 | - | 0 |

The JiffyDOS 1571 and 1581 rows came on 2026-12-14, from the owner's ROM drop: JiffyDOS 6.01 for the 1571 (the 310654 replacement) and the 1581. Both are byte-identical to the ones in the Ultimate's `/Flash/roms`. They live in the CI ROM directory, never in the repo.

## What the table says

**`JIFFY=1` is the bar, and only where the drive speaks JiffyDOS.** On a JiffyDOS 1541 the JiffyDOS protocol doubles the sequential read (net 577 B/s against 287) and more than halves the write (114 s against 244). On a stock drive the `JIFFY=1` kernel costs nothing and gains nothing (277 against 275).

**`fast.km` now serves a second 1541 (2026-12-15, `fast.s` reserves `#2`).** It declined drive 9 because the kernel's `#` channel there holds drive buffer 3, not 2. The cause, by a monitor dump of both drives' RAM under VICE (`$A7` is the channel-to-buffer table, `$0256/$0257` the DOS's buffer-use bits): a drive the boot LOAD has not touched gives the first `#` its highest free buffer, 3 (`$A7` = 3, `$0256` = `$0E`, `$0257` = 0 on drive 9 after the mount); the boot drive has buffer 3 left taken after the LOAD that started the system (`$0257` = `$08`, and extra channel state at `$025C`), so it gives 2. The physical 1541 note (`hardware-notes.md`, buffer 3 on a clean drive) agrees: buffer 2 was the boot drive's accident. Both opens are the same bytes (`i0`, then `#`, `iec_open`), so the kernel is not at fault and was not changed. The module now accepts 2 or 3; on 3 it opens `#2` itself on a third secondary (6) next to `#0` and `#1`, so buffers 0, 1 and 2 are the module's and the kernel's channel keeps 3 (drive 9 after install: `$A7..` = 3, 2, 0, 1). The raw second sector already ran on over buffers 3 and 4. `fast` grew 31 bytes (3,473 to 3,504); the kernel did not change. Drive 9, `fast` loaded: stock ROMs net 905 B/s against 287 (3.2 times), JiffyDOS ROMs net 842 against `JIFFY=1`'s 594 (the bar is 577), 0 bad bytes in both, the write and readback exact, and `tests.test_fast.Fast9` checks the drive's DOS afterwards (remount, a copy through the module and one through the standard path). The stock row shows 1 fall back (the old baseline shows 2 on the boot drive alone; which drive's block it was is not isolated, the counter is global); the module's state ends at 1, so it was not three in a row. The old text said the module never served a second drive: that was true up to this change. **Buffer 3 is the kernel's there, so the module keeps its data out of the way by forgetting.** The module's second raw sector (`$0645-$078A`) and the write overlay (`$0650`) overlap `$0600-$06FF`, which on drive 9 is the kernel's channel buffer: a block that goes the standard way (read, write, or a fast block that failed) overwrites them. Moving them was not possible (the second sector needs 325 contiguous bytes after `$0645`, and `$0700-$0789` is all that is otherwise free), so every standard-way block now calls `ft_stale`: the drive's overlay flag (`ovl`) is cleared (the next write puts it up again) and the drive's `ft_inval` is set (M-W zeroes the drive's held key d_kt). `ft_inval` is per drive now: with a global flag a read on the other drive cleared it, and the first drive then returned a sector held from before a write (`fast-io.md`, Staleness). `ft_pt`, `ft_ps`, `ft_s1` and `ft_wq` (the hint's guess for the next sector and the write-quiet count) are still shared by both drives: that costs a wrong guess, a wasted second sector at worst, never a wrong byte (the drive checks the held sector's track and header bytes). `tests.test_fast.Fast9.test_fallback_then_write` makes every write on drive 9 fail its result check (the module's compare and its give-up count are patched in the image), copies through the standard path, then copies through the module again and compares every file byte for byte; the previous module hangs in it (the overlay run from a clobbered buffer). Two limits stay: drive 9 has no free buffer for another channel while the module holds 0, 1, 2 and the kernel 3 (no kernel path opens another channel on a mounted drive), and `unreserve` also closes secondary 6, which was never opened when the drive gave buffer 2 (a close of a channel that is not open is harmless).

**`fast2.km` on the 1581** is about ten times the kernel's path (net 3.2 to 3.4 kB/s against 336) and writes in half the time (128 s against 270). It needs no `JIFFY=1`: the `std` kernel row is the same. 3.4 kB/s is in line with the hardware's 57.6 ms a block (about 4.4 kB/s, `fast2.md`).

**The boot drive is the floor under every command.** On a stock boot drive each command pays about 9.5 s before it touches the volume (the null op: `cat`'s exec, 13 block reads), against 3.8 s with JiffyDOS on both ends and 2.9 s with `fast.km`. In the fast2 profile below, 15.0 of the 19.7 s of `cp /mnt/as /dev/null` are 15 block reads from the boot drive.

**Writes are slow on every path, and not because of the wire.** A 33-block `cp` and `sync` on one drive takes 114 to 360 s: 3.4 to 11 s a block. The kernel reads 122 blocks for it on drive 9 (33 are the source, about 13 are `cp`'s exec) and 145 on the boot drive. Metadata is re-read again and again through six buffers. This is LP3's ground (metadata off the critical path), and no wire lever touches it.

**`ls -l` on the boot drive reads three times as much under a `JIFFY=1` build.** `walk` reads 96 blocks on a `JIFFY=1` kernel and 30 on a `JIFFY=0` one, with either ROM set. On drive 9 it is 29 for both kernels. The two boot images differ only in layout: `/bench` lands two blocks later in the `JIFFY=1` image, and the inode numbers are the same. 96 is 16 × 6, which looks like six buffers cycling once per file. The cause is not found yet. It looks like the `/dev` layout cliff in `fast2.md` ("The 4 s"), and it belongs with LP3.

**A JiffyDOS 1581 raises the bar, and fast2 still clears it by three times.** `JIFFY=1` against a JiffyDOS 1581 reads at a net 1,306 B/s, four times the standard path. That is the one place `JIFFY=1` is more than 600 B/s. fast2 on the same drive reads at 4,051 B/s (`JIFFY=1` kernel) and 4,638 B/s (`std` kernel), with 270 blocks carried and 0 fallbacks: the JiffyDOS 1581 ROM leaves fast2's entry points alone, as the FNX-1591 dump said. Writes are 114 to 124 s on both. For the 0.2 gate on the 1581, `JIFFY=1` is beaten.

**A JiffyDOS 1571 (the "other JiffyDOS device") is a 1541 to every path:** net 552 B/s with `JIFFY=1` against 279 standard. `fast.km` adds nothing, because it declines drive 9 (558). The second-device gap is the same as on a 1541.

**The 1571 runs at the 1541's numbers** in its 1541 mode with stock ROMs, on every path. That includes `fast.km` declining it as drive 9.

## LP3: file data is evicted before metadata (2026-12-14)

**What changed.** The block cache still has six buffers, but it no longer evicts by age alone. Each buffer now has a class (`b_cls` in `blk.s`): file data or metadata. `fs_read` (and so exec's loads and directory listings) and `fs_write` mark the block they request as file data. `cache_victim` takes the oldest file-data buffer first, and evicts metadata only when no data buffer is left.

A copy therefore recycles one or two buffers. The bitmap, the inode blocks and the directory blocks stay cached between blocks and between commands. This is LP5's lever 2.

**Before this, an age bias was tried and dropped** (data entering the LRU 96 lookups old). The cache's clock is 8 bits, so the bias aliased inside a 256-lookup window. The class needs no clock arithmetic.

**Directories are read as data on purpose.** A listing streams the whole directory once. `namei`'s own reads use plain `bread`, so the next lookup marks those blocks as metadata again. Excluding directories cost `walk` 10.49 s against 8.88 s.

1541 on drive 9, JiffyDOS ROMs, `JIFFY=1` kernel. Each cell is seconds / blocks read on drive 9.

| op | before (cabee5d) | after (1584341) |
|---|---|---|
| null | 4.12 / 13 | 3.80 / 10 |
| walk | 11.24 / 29 | 8.88 / 23 |
| read | 18.29 / 48 | 17.59 / 46 |
| write (`cp` 33 blocks + `sync`) | 119.08 / 122 | 71.29 / 60 |
| readback | 19.12 / 49 | 18.64 / 45 |

`bad` is 0 in every row.

A 1581 with `fast2` and stock ROMs, measured on 04049f2 (directories excluded):
- `write`: 127.83 to 65.95 s
- `walk`: 18.91 to 17.12 s
- `null`: 9.93 to 8.80 s
- `read`: 12.47 to 10.33 s
- `bad`: 0

**What is left in `write`** (71 s for 33 blocks):
- **The wire.** About 0.85 s a block to send it, plus about 0.54 s waiting on the status while the drive writes it. That is a wire lever (a fast write path), not a cache one.
- **The write-back timer (2 s when measured).** It runs during the copy and writes the bitmap and the inode out again each time: about 20 metadata writes, about 15 s. The timer bounds what a power-off loses on a busy system (an idle system flushes at once). Holding metadata until `close` or `sync` would save the 15 s, but a power-off would then lose more.
  - **Decided (owner, 2026-12-14: lengthen it; the value was left to this work): 512 jiffies, about 8.5 s** (`WB_HI` in `blk.s`). The same `write` cell (1541, JiffyDOS, on 69bdb5c): 2 s 71.3 s; 8.5 s 62.3 s; 17 s 60.2 s; never (WB_HI 255, about 18 min) 60.0 s; `bad` 0 in each. 8.5 s takes 9.0 of the 11.3 s there is to take, at half the loss window of 17 s.
  - **The window grows only on a busy system.** The scheduler flushes as soon as nothing is runnable, and `close`, `exit`, `sync` and `umount` flush at once. So the 8.5 s bound matters only while something keeps running: a long copy (whose partial file a power-off ruins anyway), or a program writing without closing beside a busy one.
  - **The stall does not grow.** A flush writes at most the six buffers, whatever the age, and the data class (above) keeps most of them clean.

**Order is unchanged.** Dirty file data still goes out before dirty metadata (`bflush`'s two passes, `victim_flush`). Frees are still flushed before reuse (`fr_pend`). The class changes only which clean buffer is reused.

**The first write of a boot.** On a boot with the REU cache, the epoch check (`ep_chk`) reads the superblock into a buffer it must keep. It marks that buffer as metadata and newest. Without that, an append as the boot's first change took the epoch's buffer for its data, and the append was lost. `Cache.test_first_change_is_file_data` covers this: a mutant without the reset fails it with `['one']` instead of `['one', 'two']`.

**Accepted from the review.** Two readers interleaved (two processes each streaming a file) can evict each other's current data block, where pure LRU might have kept it. Each pays at most one extra read per switch. No test or workload here does that.

Size: the room below `$CF00` is 874 bytes on 1584341 (908 with the dropped bias version).

## LP5: where the boot-drive floor goes (2026-12-14, 0e05be1)

**Result: the floor is block reads and nothing else.** The null op (`cat /mnt/e`, cold after the mount, drive 9 a 1541, no REU) was profiled under `vprof` at real speed with a tracepoint on every block request (device and block in the registers), every bus read, exec, name lookup, inode read and process exit (`OpProf` in `tests/iobench_vice.py`). Exec, the name lookups and the inode reads together take under 0.1 s of CPU. Everything else is the drive answering one block at a time.

| ROMs, module | `cat /mnt/e` | boot-drive reads | a boot block | drive-9 reads | the `clear` before it |
|---|---|---|---|---|---|
| stock, - | 8.63 s | 5 = 4.81 s | 0.81 to 1.12 s | 3 = 3.77 s | 5.25 s (5 reads) |
| JiffyDOS, - | 3.56 s | 5 = 2.01 s | 0.33 to 0.45 s | 3 = 1.50 s | 2.14 s |
| JiffyDOS, `fast.km` | 3.07 s | 5 = 1.27 s | 0.21 to 0.31 s | 3 = 1.75 s | 1.63 s |

The `JIFFY=1` kernel in each row. The table above has 9.4 to 9.8 s for the stock null op; the profile's stopwatch starts at the spawn, not at RETURN.

**The five boot-drive reads of `cat`:** `cat`'s inode block, its three data blocks (638 bytes), and one block on the way to `/mnt` (most likely the root directory's). `/`, `/bin` and their inodes were still in the buffers. Two of the five, the inode block and the directory block, were read by the command before (`clear`), and `cat`'s own three data blocks pushed them out of the six buffers. `clear` is 42 bytes, one block, yet costs five reads: its exec found the metadata gone after `mount`.

**The levers, by payoff per command:**

1. **The boot drive's block cost.** `fast.km` takes a boot block from 0.33 s (JiffyDOS) or about 1 s (stock) down to a quarter second. On a stock boot drive that is about 3.5 s a command, the biggest lever, and it exists. It needs nothing new except being loaded early (the boot path, M0-8).
2. **Keep metadata in the buffers across commands** (built in LP3, above: by class, not by age). The cache is pure LRU, and a program's data blocks (and a file's) evict the inode and directory blocks the next command needs. If exec's and sequential file reads entered at the old end of the LRU, about two boot reads a command would stay cached: about 2 s stock, 0.75 s JiffyDOS, 0.5 s `fast.km`. Cost: a few bytes in `blk.s` (a "read once" age for `bread`'s callers in `cx_load` and `fs_read`). It also helps every drive-9 walk, and it is LP3's ground (metadata re-read through six buffers).
3. **The REU cache (Expanded tier) removes repeated reads within a boot** (`CACHE=2`, the default build since 0.2.1; every boot starts with it empty): with an REU a command that ran before in the same boot costs no boot-disk read. The bench runs without an REU on purpose (Classic tier).
4. **Fewer blocks per hot program.** `clear` as a shell builtin saves five reads a time; `cat` in two blocks instead of three saves one. Small and local, worth doing only after lever 2, which takes most of the same reads.
5. **The cold lookup on the volume** (three reads after a mount: the root directory, `/e`'s directory block and its inode block) is once per mount once lever 2 holds the blocks. It is not a per-command floor.
6. **CPU in exec, namei and iget:** under 0.1 s. Nothing to win there.

The next measurement is lever 2: it is cheap, it needs no module, and the same profile shows its payoff (the reads before `iget` should disappear in the second of two commands).

## LP1: drive-led sequential reads on the 1581

**Result: the drive-led part already exists, and what is left is worth about 15%.** The 1581 reads a whole side of a track (20 sectors) into its track cache in one revolution, and fast2 already sends a batch's blocks from that cache as fast as the host takes them. VICE numbers are in the table above: `1581/stock/*/fast2` reads the 8 KB file at a net 3.2 to 3.4 kB/s, against 336 B/s for the kernel's own path. That is the plan's 3 to 4 kB/s. The test file is 31 blocks on track 1 of the d81, across both sides.

**Where a file's time goes**, batch by batch, from points in the drive. The command was `cp /mnt/as /dev/null` after the same copy had run once, on the stock build.

| What | Count | Each | Total |
|---|---|---|---|
| The first batch's READ job: the drive spins up and reads the side | 1 | 1,195 ms | 1.20 s |
| The second batch's READ job: a new place on the disk (the inode, then the data) | 1 | 401 ms | 0.40 s |
| `ahead`'s U1 of side 1, paid at the next batch's M-E | 1 | 175 ms | 0.18 s |
| The M-E that starts a batch, from `one` to the drive's DGO | 9 | 38 ms | 0.35 s |
| A block from the cache to the host | 31 | 21.5 ms | 0.67 s |
| The batch's tail, from the last block to the drive's exit | 9 | 22 ms | 0.20 s |
| The READ job of a side the cache already holds | 6 | 0.1 to 2 ms | ~0 |

- **The cold reads (1.8 s) are the disk.** The stock path pays the same spin-up, seek and revolution.
- **The batch overhead is the only lever left: about 60 ms a batch, 0.55 s a file.** A drive program that stays resident and serves the next block when the host asks, with no new M-E, would turn about 3.3 s into about 2.8 s. That is roughly 3.9 kB/s net. It needs drive code space: the DW page has 0 bytes free and the DB page has 11. A bigger host store with fewer, longer batches is the cheaper half. Starting at the full batch (8 blocks) instead of doubling gave 8 batches against 9, 2.03 s against 2.09 s (f9e5488).
- **Skipping the READ job on a cached side saves nothing** (tried in 3076e79 and backed out in 828e534). The 1581 ROM's job already hits its cache. An earlier average of "about 180 ms in the drive per batch" was the three cold reads spread over nine batches.
- **How it was measured:** `tools/vprof.py` now takes drive points (`9:0500`), and on VICE they count on the computer's scale. Use `BREADBIN_FAST_POINTS="fast2:one fast2:ahead 9:0500 9:0527 9:0531 9:0543 9:05eb" BREADBIN_FAST_ANCHOR=9:0500 BREADBIN_VPROF_SEQ=1 BREADBIN_FAST_BENCH=2 LAB=1 tools/ci/run.sh test-only T=tests.fast2_vice.Fast2Prof`. `seq` lists each event with the milliseconds since the one before. The drive addresses come from `build/mod/fast2.lbl`: DGO, d_job, d_jf, d_ck and d_x.

**What still dominates a command is the boot drive, not the 1581.** In the same profile, 15.0 of the 19.7 s were 15 block reads from the stock boot drive, and fast2's whole file took about 3.3 s. The gap the owner named, where a second device on the bus moots the loader, runs the other way too: the 1581 is fast, and every command still waits on the 1541 it loads from.

**Unrelated, found on the way:** `tests.fast2_vice.Fast2D81.test_power_off_after_write` fails on f9e5488 too. The file reads back as `x\0` against `''`, `x` or `x\n`. That is fast2's own test and lab code, and it is not caused by LP1.
