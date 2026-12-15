# The kernel bus session (LP2, design note, 2026-12-14)

A design note with byte estimates. No code until the loader's silencer contract settles (transition plan, LP2). The parts it builds on are in `fast2.md` (path step 3: `sil.s`, `sil81.s`, `hstart.inc`, `busscan.s`, the install order and the exit signal). This note says what the kernel has to own so a fast link that silences the other drives is safe under an OS, and what that costs.

## What the session is

A **bus session** is the time during which one drive (the active drive) talks over a fast link that needs every other drive on the bus silenced: the ATN-clocked link (Krill-shaped, `fast2.md` path step 1). The CLK/DATA two-byte window (`fast.km`, `fast2.km` today) needs no session, because it is safe on any bus.

- **Open:** know the bus (the probe), upload the active drive's server, then silence the passive drives in install order (`sil81` first, `sil.s` last, at most one `sil.s`), then run each silencer's start handshake (`hstart`).
- **Inside:** only the fast link to the active drive. No ordinary IEC to any device, the active one included (`fast2.md`: ordinary IEC under a live `sil.s` bends bytes, and a long talker hold under `sil81` is its exit signal).
- **Close:** the exit signal: CLK and DATA held, ATN released, at least 63 ms for a mixed bus (42 ms is the bound of `sil.s` alone). Then the passive drives are back in their DOS, with their channels.

## The one invariant, and where the kernel keeps it

**No ordinary IEC while a session is open: no frame, and no channel left addressed across the open.** Everything else follows from it.

- **The check sits in `blk.s`, not in `iec.s`.** Only `blk.s` calls into `iec.s`: seven sites, all entering by `iec_ch_open`, `iec_out_begin` or `iec_in_begin`. Every block read and write, command, error-channel read, `/dev` channel file, `mount` and `umount` comes through them. A session flag tested before those seven calls (`bit sess` / `bmi` to the close) catches every kernel path.
  - **Not in `iec.s`: it has no room.** `iec.s` is page-timed. The untimed channel level is padded so that `io_set` lands at `IO_AT`. On this tip that padding is 1 byte, and `IO_AT` may rise only to `$a7` (`iec.s:85`). `io_atn_begin` sits ahead of the timed code (`io_tx`, `bus_acptr`, the JiffyDOS windows), so any byte added there moves validated page crossings. Putting the check there would mean re-validating IEC timing on VICE, the physical 1541 and the Ultimate. It belongs one layer up.
  - **The close runs with interrupts on.** Each path into `io_atn_begin` is already inside `php`/`sei` (`bus_first`, `io_first`). A close from there would hold I set through the exit signal's 63 ms: about four lost jiffies, and the jiffies drive preemption and the 2-second write-back timer. The `blk.s` call sites come before that `sei`.
- **Nothing may stay addressed across an open.** A talker held with ATN released for longer than 26.9 ms is `sil81`'s exit signal (`fast2.md`). A channel that was addressed before the open and continued after it would release the passive drives without ever reaching a frame start. So the open runs only when no device is listening or talking: the kernel unlistens and untalks after every block and command today. The module asserts it.
- **Modules are on contract.** The kernel hands modules `io_set`, `io_txd` and `io_eoi` (`src/mod/kapi.txt`), and `fast2.km` drives the bus raw. A module's own IEC therefore bypasses the `blk.s` check. The contract is that a module calls the session's close before any IEC of its own; the session module's own link is the only exemption. Today's modules address through `blk.s` first, so they comply by accident, not by design.
- **Close is lazy, and lives in the kernel, not in a process.**
  - Killing a process (Ctrl-C, `kill`) never leaves the bus silenced, because the next block request closes the session, whoever sends it.
  - The NMI handler is `rti` (`main.s`), so RESTORE cannot skip the close either.
  - **Unloading the session module** with a session open would leave the close vector pointing into freed pages. Its `fini` closes the session first, or refuses the unload (`fini` may refuse, `exec.s`).
  - A reset of the C64 skips the close. It leaves the passive drives silenced with no timeout, because neither silencer has one (`fast2.md`). A **dead-man timeout in the silencers** is the only defence: the drive returns to its DOS after, say, 2 s with no bus activity from the C64. That is a silencer-contract question (below).
- **The block cache does not change the order of writes.** A write-back of a dirty block on another device is a block request like any other, so it closes the session first. LP3's order is kept: file data before metadata, and frees before reuse. A session changes only when a block moves, not which block moves first.

## When to open one

Opening costs much more than closing.

- **Close:** about 63 ms.
- **Open:** the server upload by `M-W` (about 250 bytes) plus each silencer's upload (`sil.s` 226 bytes on this branch, 195 before the 1571 clock fix; `sil81` 93), their `M-E`s, and the start handshake. The handshake waits for each passive drive to finish its jobs; the lab allows up to about 5.6 s. Not measured as a whole. **Measure it before deciding the policy below.**

So a session pays only for a long stream on one device. Proposed policy:

1. **Open on a stream, not on a block:** when a block request finds the last K requests on the same device (K about 4) and the request is a data read (`b_dn` set: `fs_read` or exec's load), or when a caller asks for one (a whole-file LOAD/SAVE utility).
2. **Never across devices.** A copy between two drives alternates devices block by block: since LP3, every new source block evicts the destination's dirty data block, which is a write to the other drive. Rule 1 then never opens a session. That is the intent: such a copy uses the CLK/DATA window on both drives, or ordinary IEC. A cross-device copy at session speed would need the cache to hold the destination's writes for a whole batch. That is a separate lever (a write-behind batch); it is not part of LP2.
3. **Writes do not open sessions (v1).** `sys_return` calls `bflush_due` on every syscall return (`jtab.s`), so a dirty block on any drive forces a close about every 8.5 s (the write-back age, `WB_HI`), while an open can wait up to 5.6 s in the handshake. A write stream would pay an open every 8.5 s. Write streams keep the window until the write-back age or a write path over the session link is decided. A read stream with a dirty block elsewhere pays the same close; measure how often.
4. **Close on the first block request of anything else** (the invariant), and at idle: when nothing is runnable the scheduler already calls `bflush` (`proc.s`), and a session left open closes there too. An idle bus is never silenced for long.

## The probe

The silencers are chosen per device kind (`busscan.s`: `$E5C6` `'4'`/`'7'` the 1541 family, `$A6E9` `'8'` a 1581). The ATN link is used only if every other present device has a silencer that returns to the DOS, and at most one of them is a `sil.s` (the install-order rule). Otherwise the window.

- **When:** at module load, at each `mount`, and again after a failed session start or repeated checksum failures. The kernel has no other signal that the bus changed (a drive switched on). A drive that appears unprobed answers ATN and breaks the session's first block: the link's checksum catches it, and the fallback (re-probe, then the window) handles it.
- **The 157x:** the probe refuses a 1571 left at 2 MHz unless its silencer holds it at 1 MHz (`sil.s` on main does this and restores the clock). `fast.km`'s own probe refuses one (25ecfc9).

## Bytes

| where | what | estimate | notes |
|---|---|---|---|
| kernel (resident) | the session flag, one shared test-and-close routine, the close vector | about 10 B | in `blk.s`, interrupts on |
| kernel (resident) | a call before each of the seven `iec.s` entries | about 21 B | or fewer, by routing the seven through one helper |
| kernel (resident) | the close at idle | 3 to 6 B | a call beside the idle `bflush` |
| module | probe (`busscan.s` builds to 344 B as lab code) | about 150 B | the manifesto's tight form: a table of signatures, one `M-R` loop |
| module | `hstart` and the exit signal | about 80 B | shared by both silencers |
| module | open policy (rule 1), session state, the no-channel-addressed assert, `fini` close | about 50 B | hooks `bread_io` as `fast.km` does |
| module (payload) | `sil.s` 226 B, `sil81` 93 B, the server | about 350 B plus the server | drive code, uploaded by `M-W`: it could load from `/lib` on demand, but a boot-drive read is exactly the cost LP5 measures, so carry it |

The resident part is about 30 to 35 B of the 874 bytes below `$CF00` on this branch, and none of `iec.s`'s 1 byte of padding: the kernel owns only the invariant. Everything else is a module, and a Classic machine without the module pays only the flag test.

## Open questions for the loader's silencer contract

These settle what the backport must expect from the loader (the reason LP2 exists):

1. **A dead-man timeout in the silencers.** Without one, a C64 reset during a session leaves the passive drives silenced until power-off. Recommended: yes, with a timeout above the longest gap between two blocks of a session (and below a human's patience: 1 to 2 s).
2. **The exit signal's constants** (the hold that keeps the silencers, the hold that releases them), shared by the loader and the OS. The kernel's own long holds (a busy talker) must stay below the release bound, which is what limits ordinary IEC under `sil81` today.
3. **One `M-E` heard by every 1541 at once** (same buffer number on each), which would lift the "at most one `sil.s`" rule. Wanted for a bus of two 1541s; not needed for 0.2.
4. **Whether the active drive's server returns to its DOS or resets** (v2 resets it). The OS can live with a reset of the active drive only if no channel is open on it. Recommended: the server returns, like the silencers.
5. **Who owns the `#` buffer** the silencer is uploaded to on each drive. The kernel's own `#` channel on drive 9 gets buffer 3, and `fast.km` needs 2 (`io-bench.md`). The contract should name the buffer, or take any.

## What is not decided here

- The policy's K, and whether the open cost allows sessions for anything shorter than a whole-file LOAD: measure the open first.
- The write-behind batch that would let a cross-device copy use sessions (rule 2).
- The 1571 in double-sided or 2 MHz mode as the active drive (`1571-sizing.md`: deferred).
