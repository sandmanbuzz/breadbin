# fast2 on the 1581: plan (2026-12-12)

Owner lane (2026-12-11): 1581 in scope for the KERNAL PRG: investigate, plan, execute. Floors by DTB 1.1: LOAD 6,600 B/s, SAVE 2,000 B/s. Reference: 1581 with JiffyDOS LOAD 6,515 B/s (the article in `fast2.md`), our JiffyDOS LOAD on the FNX-1591 5,935 to 6,546 B/s, so 6,600 is JiffyDOS parity. The 1541 lane (8,000+ LOAD, about 3,080 SAVE) is landed and is not touched here.

## What exists

- `srv81.s` (lab, `fast2.md` "srv81 measured"): reads whole sides through the ROM's READ job, 20.4 ms a block on hardware, 12,451 B/s raw. W2 ATN up-link, h4 host, the dirty-cache TRKWRT first, sector 40 and up refused. `sil81.s`, `mute81.s`, `busscan.s` (1541/1581 signatures, hardware-checked).
- The hook (`hookins.s`, `hookres.s`, `ld.s`, `srv5.s`) is 1541 only and has **no drive-type check**: `kboot` M-Ws a 1541 boot.s into a 1581's `$0500` and M-Es it.

## Baseline (S1, measured 2026-12-12)

DTB 1.1, JiffyDOS KERNAL, the 1581 clone (JiffyDOS 6.0 ROM) as device 8 by software renumber, no hook (`tools/hw/dtbhw.py --no-hook --drive81`, NTSC-50, freshly formatted disk, bytes right): **LOAD 5,838 B/s (7.7 s), SAVE 1,881 B/s (23.9 s)**. So LOAD needs +13% over JiffyDOS to reach 6,600, and SAVE is only 6% under its 2,000 floor with the ROM's own JiffyDOS SAVE. The SAVE floor is nearly a tuning job; the LOAD floor needs the srv81 path.

## Steps, each gated by a number

1. **S0, guard (small, do first, benefits every user).** In `kboot`, before the M-W: M-R `$E5C6` and `$A6E9`; `$34` and `$80`-class values are the 1541 family, anything else goes to the ROM's LOAD/SAVE untouched (`hpass`, `hsv` path). Gate: VICE with a 1581 as device 8 (Hook class variant: ROM LOAD completes, bytes right, rst names the reason) and the physical 1541 unchanged (DTB). Cost: bytes in the hook's resident or under-I/O area, both full; measure, say so before spending.
2. **S1, baseline.** DTB 1.1 on the FNX-1591 as device 8 with JiffyDOS KERNAL: LOAD and SAVE as the rig reads them today. The hardware 1581 and the FNX-1591 are one physical clone, the only 3.5" drive (owner, 2026-12-12), device 10 by its switches, answering `73,(C) 1989 JIFFYDOS 6.0 1581`. No DIP switch changes: renumber in software. First try the 1581 DOS's own command, `OPEN15,10,15,"U0>"+CHR$(8)` (the 1581 manual's U0> device-number command; untested on this ROM); fallback, an `M-W` of the device number in the drive's RAM as done for the 1541 (`hardware-notes.md`, 2026-11-02, `$0077/$0078` there; the 1581's addresses unknown, find by `M-R` of the zero page before and after a `U0>`). The drive's ROM is not stock (JiffyDOS 6.0); the stock ROM may be in one of its flash slots, selection unknown and the vendor docs gone, so stock-ROM runs are optional. Needs the ultimate lock (held by the format thread now). Gate: two numbers to beat.
3. **S2, LOAD on the 1581.** The planner is 1541-shaped (zones, interleave guesses, the predicted-last sector, the rescue). On a 1581 a command can name a whole side's 20 sectors and the cache answers in any order, so the planner shrinks to: read the chain by whole-side commands, send only the sectors the file uses, with block 0 and the directory in the first command. Boot upload is srv81 plus tables (smaller than srv5). Gate: VICE `Srv81`-style hook test, then DTB at or over 6,600 B/s on hardware, bytes exact (`saverep`-style whole-disk check on a 1581).
4. **S3, SAVE on the 1581.** Open design: write through the ROM's job queue (fill the cache with the file's sectors of a side, one TRKWRT, then BAM and directory by the DOS or ours). Gate: byte-exact read-back, DTB SAVE at or over 2,000 B/s. Needs research on the DOS's BAM update path and which sector order the 1581 DOS allocates (interleave) so `LOAD` by the ROM reads the file back.
5. **S4, fit.** One hook that dispatches by drive type, within the byte budget (`make size`-style ledger for the PRG); if the two servers do not fit the resident area together, the 1581 server uploads only when seen (it is a drive-side upload, not host bytes).

## Risks and open questions

- Device number: the hook is hardwired to device 8; the 1581 is device 10 today and is renumbered in software (S1); the renumber is RAM-only and a power cycle undoes it. Whether the hook should take the device from the LOAD instead of assuming 8 is S2's question.
- Hook bytes: the resident and under-I/O areas are full (a few bytes free). A dispatch by type is host bytes. Check what the Opus pass freed on the landed tree before promising S2.
- JiffyDOS on the 1581 changes the DOS ROM's internal addresses? Stated byte-identical for the READ path in the stock and FNX ROMs (`fast2.md`); check the dirty-cache and job addresses on both.
- A mixed bus (1541 as 8, 1581 as 9, or the reverse) is S4's problem; S0 decides by the device the LOAD names.

## First action

S0 as its own commit on `loader/int`, VICE-gated. S1 when the owner can put the FNX on device 8; I will ask rather than assume.

## S0 result (2026-12-11)

`hty` (hookres.s, 8285f64): before `kboot`, M-R `$E5C6` must read `'4'`; otherwise rst 12 and the ROM's
LOAD/SAVE. Skipped when srv5 is resident. VICE: Hook (15), HookRes, HookSave and HookNtsc pass; the new
`Hook.test_drive8_1581` (a lone 1581 as device 8) gives rst 12 and a byte-exact ROM LOAD, twice. First
version had the carry inverted (every 1541 fell back: caught by Hook.test_dtb).

Not proven: the hooked DTB on the physical 1541. With the 1581 clone powered at device 10 `hbus` refuses
the fast path (rst 11) before `hty` matters, so the run fell back to 401 B/s. This is the mixed-bus problem
of S4, not a regression of S0 (hbus is unchanged). A hooked 1541 run needs the clone off the bus.

S0 hardware (2026-12-12, 1581 clone off the bus by the owner, 1541 power cycled): hooked DTB on the physical
JiffyDOS 1541, NTSC, at cb3463c: LOAD 8,028 B/s (20x), SAVE 3,079 B/s (8x), bad_bytes 0. The guard does not
disturb the 1541 path; the earlier 401 B/s was the clone on the bus (rst 11).
