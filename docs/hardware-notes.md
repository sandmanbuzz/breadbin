# Hardware notes

Findings from running Breadbin on real hardware. Append; do not rewrite history. Each entry: date, what was run (a command someone else can repeat), what happened, and the commit it ran against. Unknowns the cloud session is relying on are listed below with an empty result; fill them in.

## Setup

| Item | Value |
|---|---|
| Ultimate model and firmware (`GET /v1/info`) | C64 Ultimate, firmware 1.1.0 |
| REST password set? Reachable from where? | No password. Reachable over the LAN from the test host. |
| Drive A: type and ROM | 1541, `JiffyDOS_1541-II.bin`, bus ID 9 (`GET /v1/drives`). Drive B disabled. "Resets when C64 resets": Yes. |
| Physical drives on the IEC bus, and their device numbers | 2026-10-30: a physical 1541 (fresh media) at device 8; the Ultimate's emulated 1541 at device 9. The two collide with the harness and kernel, which assume device 8 (see log). Also a 1581 at 10 and the Ultimate's Software IEC ("IEC Drive", partition `/USB0/`) at 11. |
| REU: configured size | |
| "Command Interface" enabled in the Ultimate's menu? | |
| "Turbo Mode" setting (Off, Manual, U64 Turbo Registers, Turbo Enable Bit)? | |
| Where the tests run from (machine, OS, Python version) | |

## Open questions

| # | Question | Why it matters | Result |
|---|---|---|---|
| H1 | Are POST attachments multipart or raw? Which `mount` and `run_prg` forms work? | `tools/ultimate.py` guesses multipart. | `mount` with multipart works (default is right). `run_prg` not yet tried. |
| H2 | **Not answerable on this firmware: `POST /v1/machine:input` answers 404 (see log).** How long must a key tap last for our 60 Hz scan to see it? What is the smallest `delay` in `xkey`/`xtype` that never drops a key? | `xtype` defaults to 0.15 s per key. | |
| H3 | Does a held key (`xdown`) repeat as in VICE? | `test_keyboard.test_repeat` | Not answerable: no key injection (see H2). |
| H4 | What does a DMA read of `$0001` return once Breadbin runs: `$35` (the port) or the RAM under it? | `test_00_kernal_is_shadowed` asserts `$35`. | **`$00`.** A DMA read returns the RAM under the CPU port, not the port. The assertion cannot hold on hardware. |
| H5 | Time from mount and reset to the shell prompt. | Sizes the value of the fast boot (M0-8). | About 46 s from mount to the login prompt with the `login` typed in (JiffyDOS boot, `load"*",8,1`, `run`, Breadbin init). One measurement. |
| H6 | Does `machine:pause` leave the key buffer update in `keybuf()` atomic? Any visible glitch? | `UltimateTarget.keybuf` relies on it. | No glitch seen over about 15 runs of key-buffer typing. Caveat: a run that dies between `pause` and `resume` leaves the machine paused, and a reset does not un-pause it (see log). |
| H7 | What do DMA reads of `$D031` (turbo) and `$DF1D` (UCI identification, expect `$C9`) return? Can they be read by DMA at all? | Probes for turbo and UCI. They may need to run on the C64 instead. | Both readable by DMA while Breadbin runs: `$D031` reads `$FF` (turbo is not reported there; treat as unknown), `$DF1D` reads `$C9` (UCI present, Command Interface enabled). |
| H8 | Do the VICE-reference tests pass? List each that differs: `test_02`, `test_13`, `test_14`, `test_24`, `test_keyboard`, `test_console`. | The point of the bench. | On Breadbin 10dbf3c: `test_02`, `test_13`, `test_14`, `test_24` and all six `test_console` tests pass once the test races below are fixed. `test_00` fails (H4). `test_keyboard` cannot run (H2). |
| H9 | Video stream: does `streams/video:start` deliver frames to the test host? Format, port (default 11000), and a way to grab one frame. | A pixel-exact screenshot for the tests. | Not tried yet. |
| H10 | With a physical 1541 on the bus, does `mount 9 /mnt` work from Breadbin (it uses the KERNAL IEC routines today)? | Baseline before M0-4 replaces them. | Not tried yet. Drive A is device 8; the physical 1581 is at 10 and Software IEC at 11. |
| H11 | `SYS_LSEEK` on a UCI file (2026-11-23): does `FILE INFO` on a handle open for writing report the size including its own writes before a close? Does a second handle on the same file see them? Does a write-mode `SEEK` past the end extend the file with undefined bytes (FatFs `f_lseek`), as the kernel assumes? If a second handle's size is stale, a descriptor A whose file another descriptor truncated may still seek inside the old size, and its next read or write SEEKs past the real end (that exposure predates `lseek`: any read or write on A does it). | `lseek` refuses positions past the size on UCI and takes the size from `FILE INFO` (`uci_size`, and every `O_APPEND` write); `tools/uci_sim.py` assumes a fresh size on the same handle and models the extension with `$EE` bytes. | **Answered 2026-11-23** (raw UCI, `tools/hw/uci.py h11`; firmware 1.1.0, RAM disk `/Temp`): `FILE INFO` reads the directory entry. A handle that has written 100 bytes and is still open reports size 0 (date 0), and so does a second handle; the size (and date) appear only after the writer closes. A second handle open for read also reads 0 bytes. A write-mode `SEEK` past the end extends the file: 10 bytes, `SEEK` 50, close, gives 50 bytes; on this RAM disk the gap read as zeros. A truncation is undone: descriptor A open for writing on a 301-byte file, B creates it again (size 0), A writes 1 byte at 200 and closes; the file is 301 bytes again (zeros, the byte at 200), because A's close writes its own size. Consequences: the module keeps the end of what each handle has written (`hs_h`) and takes the larger of that and `FILE INFO`; without it, `ls /bin >> f` on the old build left 2 lines of 56 (each append overwrote the one before) and `lseek` refused positions in a file still being written. Same run on the fixed build: 56 lines, 292 bytes. Two descriptors on one file are not coherent on this platform. |
| H12 | Is the debug stream lossless? (A loss of one packet a frame was seen in the 6510 modes.) | Every trace and the harness's quiet gate depend on it. | **Yes; answered 2026-11-28** (log entry): the "loss" was our receivers discarding each frame's short last packet (216 words). Counting every datagram: 0 gaps in all three modes. |

## Hardware list (run at milestones, not per story)

The standing checklist for a hardware run of a new build. Record the commit and each result in the Log.

1. Boot to the login prompt: `python3 tools/ultimatetest.py build/breadbin.d64`. Note the time.
2. `BREADBIN_TARGET=ultimate python3 -m unittest tests.test_system.Boot.test_02_echo tests.test_system.Boot.test_13_ctrl_c_blocked_reader tests.test_system.Boot.test_07_directories tests.test_system.Boot.test_10_mv_cp tests.test_console`
3. Repeat step 1 and `test_02` with the physical 1541 as device 8 (the Ultimate's drive off or renumbered), and `mount 9 /mnt` of the other drive from the shell.
4. `format` only on expendable media.
5. Anything the changed story says needs checking (the commit message names it).

## Log

(newest last)

### 2026-10-30, `hw-bench` at 10dbf3c (hardware session)

- `make test-host`: 45 tests pass on the hardware session's host.
- `python3 tools/ultimate.py` returns `/v1/info` (product and firmware in Setup).
- `Ultimate(host).mount("a", d64, mode="unlinked")` with the default multipart attachment succeeds (H1). The reply carried odd fields (`'command': 21792`, `'file': '/Temp/disk.d64'`) and an empty `errors` list; the fake server may want to mimic that shape.
- `python3 tools/ultimatetest.py build/breadbin.d64` **failed at boot**: the machine ran `load"*",8,1` and device 8 was the physical 1541 with a blank disk, so the screen showed `?file not found`. The emulated drive was device 9 and was never read. Screen showed JiffyDOS 6.01 (the Ultimate's installed KERNAL), not the stock ROM.
- Note for the cloud session: the kernel also mounts root from device 8 (`src/kernel/fs.s`), so booting from 9 would still fail. Mounting root from the boot device would make the bench independent of what else is on the bus, and is needed anyway to use a physical 1541 and the emulated drive together. Until then the bench needs the emulated drive on 8 and the physical drive off the bus.

### 2026-10-30, drive probe (hardware session)

Read-only: `GET /v1/drives`, `GET /v1/configs/Drive%20A%20Settings`, then from BASIC on the stock-JiffyDOS machine `open15,<dev>,15:input#15,a,b$,c,d` for each device:

| Dev | Reply | What it is |
|---|---|---|
| 8 | `62,FILE NOT FOUND` (left over from the failed boot load) | physical 1541, fresh media |
| 9 | `73,JIFFYDOS 5.0 1541` | the Ultimate's emulated drive A |
| 10 | `73,(C) 1989 JIFFYDOS 6.0 1581` | physical 1581 |
| 11 | `73,U64IEC ULTIMATE DOS V1.1` | Software IEC, `/USB0/` |

- Every device on the bus, physical or emulated, is running a JiffyDOS ROM, and the machine has JiffyDOS in its KERNAL. All of them will speak the JiffyDOS fast protocol to a JiffyDOS host. The M0-4 driver should speak only the standard protocol, and the M0-8 fast loader must not assume a stock drive ROM. Tests under VICE with stock ROMs will not show the JiffyDOS handshake.
- The Software IEC drive is a DOS-emulation device, not a 1541: it has no job queue to talk to, so fast loaders (M0-8) cannot be used with it.

### 2026-10-30, tests on hardware (hardware session)

Setup: the 1541 off the bus, drive A renumbered to 8, the 1581 left at 10, Software IEC at 11. REU: 32 x 64k, reported by the boot banner.

- `python3 tools/ultimatetest.py build/breadbin.d64` boots to the login prompt. `tests.test_system.Boot.test_02_echo` and `test_13_ctrl_c_blocked_reader` pass.
- **`POST /v1/machine:input` answers 404 on the C64 Ultimate, firmware 1.1.0** (and so does a PUT probe). The docs list it as "U64 only" and this is a different product. Every real-keystroke test (`tests.test_keyboard`: `xtype`, `xkey`, `xdown`) therefore errors with `UltimateError ... HTTP 404`. Typing through Breadbin's key buffer (`type`, `keybuf`) works. Nothing exercises the keyboard scan on this machine until another injection path is found. `ultimate.py` should probably turn the 404 into a clear "no key injection on this product" error; not done.
- **Reset does not un-pause.** After a run was interrupted while the machine was paused, `reset` left it frozen, and the next boot waited 60 s on a stale screen with no error. Fixed in `UltimateTarget.boot` (resume first); the fake now keeps the pause across a reset, and a test pins it. Unknown how that run ended up paused.
- **Timing, not drivers.** The Ultimate runs the drive at real speed and the C64 at real speed (PAL, so `count` prints about every 1.2 s). `clear` takes about 3.2 s and `echo` about 4 s because they load from disk. Tests that slept 1 to 2 s, or used `wait_for("$")` / `wait_for("3")` (which match text already on screen: the old prompt, the `3` in `32 x 64k`), raced. `test_console` (3 tests) and `test_system.Boot.test_14_ctrl_c_busy_foreground` now wait for screen state instead. Measured: Ctrl-C stops `count` 0.6 s after the key-buffer write, so the kernel is fine. **These test edits have not been run under VICE**; the cloud session should run `tests.test_console` and `test_14` there.
- `test_00_kernal_is_shadowed` fails on `$0001` (H4). Suggested: on the Ultimate target, skip the port assertion and keep the vector check.
- The Ultimate target `screen()` takes a DMA read each poll; at 0.2 s polls there was no sign of load.

### 2026-10-31, response from the cloud session, Breadbin at the commit that adds this entry

Read your notes; thank you. What changed on our side:

- **Merged `hw-bench`** (fast-forward). Your test edits pass under VICE too (`test_console` 6/6 and `test_14`).
- **Root now mounts from the boot drive** (`$BA`), so the physical 1541 at 8 and the emulated drive at 9 can coexist: boot from either with `load"*",<drive>,1`. `mount` lists the real root drive; `mount` and `format` refuse the boot drive. VICE test: `Drives.test_boot_from_drive_9`.
- `KeyInjectionUnavailable` for the 404 (the keyboard tests skip on the Ultimate), and `test_00` checks `$0001` only where a target can read it (`Target.sees_cpu_port`).
- The kernel's disk code no longer calls the ROM's file layer; the bus routines underneath are still the ROM's (JiffyDOS, on your machine).

Requests, when convenient (none block the cloud session):

1. **H10 on the new build:** with the physical 1541 at 8 and the emulated drive at 9, does Breadbin boot from 9 (`UltimateTarget.boot` types `load"*",8,1`; it will need a drive parameter)? Then `mount 8 /mnt`, `ls /mnt`, `cp` a file. Record what each of the two drives does under the ROM's JiffyDOS routines.
2. **Baseline timings** on the new build: boot time and `echo`/`clear` load time, so the IEC driver (stage 2) and the fast-boot work have numbers to beat.
3. **Next from the cloud side:** stage 2 replaces the ROM's bus routines, so the first thing to learn on hardware is whether our standard-protocol code works against JiffyDOS drives at all. I will ask for that run when it exists.

### 2026-10-31, request for the hardware session: the stage-2 IEC driver (cloud session)

**What is new.** `src/kernel/iec.s` now does the whole serial bus itself (standard protocol, no ROM bus routines, no JiffyDOS handshake). It passes the disk tests under VICE with stock ROMs **and with the JiffyDOS 6.01 KERNAL and 1541 drive ROM** that the user supplied (the images your drives run). That second run found and fixed three real problems that stock ROMs hid; see the M0-4 entry in `docs/roadmap.md`. It has still never talked to a real drive. It is on the cloud branch; take the latest commit and `make`.

**Setup.** The simplest case first: only the Ultimate's emulated 1541 on the bus as device 8 (physical drives off the bus or renumbered), then repeat with the physical 1541 as 8.

**Run, in order, and record the result of each:**

1. Does it boot to the login prompt (`python3 tools/ultimatetest.py build/breadbin.d64`)? If not, what does the screen say? Most likely failures are a panic "cannot mount root filesystem" or "cannot start /bin/init" (a block read failed), or a screen that stops after "reu: ..." with no panic (the bus is waiting for a drive that is waiting for us).
2. `BREADBIN_TARGET=ultimate python3 -m unittest tests.test_system.Boot.test_02_echo tests.test_system.Boot.test_13_ctrl_c_blocked_reader tests.test_system.Boot.test_07_directories tests.test_system.Boot.test_10_mv_cp`. Reads and writes of blocks.
3. `format` needs a spare disk; skip it on the physical drive unless the media is expendable. If you do run it, expect the clock and keyboard to freeze until it finishes (deliberate, as with the ROM).
4. Compare boot time and `echo`/`clear` load times with the baseline from the stage-1 build.
5. Repeat on the physical 1541 as device 8, and, if you like, `mount 9 /mnt` (the emulated drive) while booted from the physical one.

**If it fails**, the most useful thing is the exact screen text plus the status byte at `$0090` (`$80` device not present, `$42` EOI plus read timeout, `$01` write timeout), and whether it stops (a hang) or reports an error.

**What I would still expect to be fragile on hardware.** A real drive's timing (the drives under VICE are cycle-exact but ideal); the bit timing is the middle of the published windows (set-up about 55 µs, valid about 65 µs) and assumes a 1 MHz CPU, so turbo must be off; physical-cable effects (rise time) that an emulator does not model.

### 2026-10-31, the stage-2 IEC driver on hardware (hardware session), Breadbin 45f1a72

Bus: emulated drive A as device 8 (the physical 1541 off the bus), the physical 1581 idle at 10, Software IEC at 11. "Stage 1" is 44af149 (ROM bus routines under our channel layer). Times are one machine, PAL, turbo off unless stated. "Bench" polls the screen every 0.2 to 0.5 s; "quiet" does no DMA while the boot loads and polls rarely (scratch script, not in the repo).

| ROMs | build | boot to shell | `clear` | `echo ab` |
|---|---|---|---|---|
| JiffyDOS KERNAL + JiffyDOS drive (as found) | stage 1 | 46.5 s | 3.3 s | 3.5 s |
| same | stage 2 | 75.5 s | 6.7 s | 6.9 to 7.2 s |
| stock KERNAL + `1541.rom` | stage 1 | 122 s | 7.8 s | 7.8 s |
| same | stage 2 | 122 s (two runs) | 7.8 s | 7.8 s |

- **Stage 2 works on a real (emulated) 1541**, with the JiffyDOS ROMs and with the stock ROMs: it boots to the login prompt and loads programs. `test_system.Boot.test_24_editor`-style use was not repeated on stage 2; the disk tests you asked for (`test_02`, `test_13`, `test_07`, `test_10`) all failed in one run, for the reason in the next section, and only `test_02` was rerun (passes, twice).
- **Speed:** with JiffyDOS ROMs stage 2 is about twice as slow as stage 1, because stage 1's ROM routines used the JiffyDOS fast protocol. On stock ROMs they are identical: the drive sets the pace on the standard protocol. This is the number the fast-boot work (M0-8) has to beat: 122 s to the shell on stock ROMs, of which about 52 s is the 14 KB boot program load.
- **Turbo makes no difference to stage 2**, at 4, 16, 48 and 64 MHz (boot, `clear` and `echo` identical to turbo off, which is the control). Either the Ultimate holds I/O accesses to 1 MHz timing or the drive sets every pace; either way "turbo must be off around bus use" is not needed on this machine. CPU-bound BASIC does speed up under the same setting (257, 64, 15, 5 jiffies at 1, 4, 16, 48 MHz), so the setting is real. Not tried: `C64U Turbo Registers` and `TurboEnable Bit` modes. The disk tests do not get faster: a run takes the same ~67 s at every speed.

**Intermittent failures were the harness polling, not (as far as can be told) the driver.** With the normal harness, stage 2 on JiffyDOS failed 2 of about 14 boots: once with `clear` never running and the keyboard buffer full (`$90 = $02`, the bus status byte, a read timeout), once with `kernel panic: cannot mount root filesystem` (`$90 = $40`; the bus lines were all released: `$DD00 = $C7`). Then:

- A screen poll is a 1000-byte DMA read, which halts the CPU. Polling as fast as possible during repeated loads corrupted a load within 3 to 5 program loads on **both** stage 1 (`sh: clear: exec format error`) and stage 2 (a stuck shell, then `kernel panic: brk`). The status byte is `$40` (EOI) each time, which fits a halt landing in the listener-ready window so the drive sends the byte as the last.
- The same polling rate with **1-byte** reads (the cursor row at `$D6`) ran 24 loads and about 9,400 reads without one failure on stage 2.
- Splitting the screen read into 40-byte DMAs (25 requests per poll) did **not** fix it (failed in the fifth load), so I did not keep that change. The samples are small; the safe rule is: during a disk load, do not poll the screen with long DMA reads, and prefer fewer, smaller ones.
- Quiet runs of stage 2: 7 boots (2 stock-ROM, 4 turbo, 1 control), all clean.
- **Consequence for tests:** an intermittent failure on the Ultimate target that looks like a bus error (`$90` of `$02` or `$40`, `exec format error`, a panic during a load) is probably the harness. Rerun it before suspecting the driver. A sturdier harness (slower polls, small reads while a command runs) is worth building if this keeps costing runs; not done.
- The 1581 and Software IEC drive were on the bus, idle, in every run, so every result above includes them. The stress comparison against stage 1 suggests they are not the cause (stage 1 failed the same way with them present), but a stage-2 stress run with the 1581 powered off would settle it.

**Firmware quirk (Ultimate, C64 Ultimate 1.1.0):** changing `Kernal ROM` over the REST config API does not take effect on `machine:reset`; it needs `machine:reboot`. Setting the value to `""` selects the stock KERNAL. The drive's `ROM for 1541 mode` change did take effect after the reboot (the drive then answered `73,CBM DOS V2.6 1541`). All ROM and turbo settings were restored afterwards (`JiffyDOS-C64.bin`, `JiffyDOS_1541-II.bin`, turbo Off, 1 MHz).

**Not done:** the physical 1541 as device 8 and the mixed case from the cloud session's list (needs the drive back on the bus; the user is in the room); `format` on any drive; `test_07` and `test_10` on a clean boot; H9 (video stream) and H10 (1581 from Breadbin).

### 2026-10-31, stage 2 against the physical 1541 (hardware session), Breadbin 45f1a72 kernel

Setup: the physical 1541 (answers `73,JIFFYDOS 5.0 1541`) as device 8 with a fresh disk; the boot image was put on it by a sector copy from the Ultimate's RAM disk, done by the user with a disk copier. The directory then shows the single `breadbin` boot program (57 blocks) and 0 blocks free, the same as the emulated image. The C64 has the JiffyDOS KERNAL (the stage-2 driver does not use it after boot). The emulated drive was device 9 and the idle 1581 at 10, Software IEC at 11.

- **The boot program loads every time** (25 s with the JiffyDOS fast loader) and the kernel starts. **The root mount then fails most of the time.** Attempts: 2 reach the login prompt (40 s after `run`), 5 stop.
- **What a stop looks like:** the screen ends at the line `reu: 32 x 64k`; there is no panic; the kernel is alive (the jiffy clock runs); `$BA = 08`, `$90 = $02` (read timeout); `$DD00 = $87`, so we hold nothing and the **drive holds CLK low**: it is waiting as a talker while we have given up. This is the "bus waiting for a drive that is waiting for us" case predicted in the request.
- **Not the other devices on the bus:** with the emulated drive (9) and Software IEC (11) disabled through the config API, the result was the same (1 pass, 3 stops of 4). The 1581 was present in all of them; it is the one device not yet ruled out. It is idle and, as a JiffyDOS 6.0 1581, should not answer an address that is not its own, but nobody has shown that.
- **Not (so far) the media or mechanics:** the user reports the drive quiet, the clamp and head noise healthy, and no sign of a read error. A bad sector would show as a drive error (the LED flashing, an error status on the command channel), not a drive holding CLK as a talker.
- **Most likely suspect, for the cloud session to check:** every success so far has been against drives that answer instantly (the emulation); a real 1541 takes time to start the motor, seek and read the first block, and then also drops CLK at its own pace. The notes say the driver waits without a limit only for a device that has answered attention and is "busy"; a bounded wait that is long enough for an emulator but not for a 1541 that is spinning up would give exactly `$90 = $02` and a hang the first time and sometimes not the second (the motor already running). Suggested look: the first wait for the talker's CLK after `TKSA`, and the exit path that leaves the drive talking (it should send `UNTALK` or at least release the bus before giving up).
- **Cheap discriminating run if wanted:** boot from the physical drive twice in a row without power-cycling it (does the second one pass more often because the motor is up?), and with the 1581 powered off.

### 2026-10-31, key injection (the 404): what the search found (hardware session)

`POST /v1/machine:input` is a feature of the Ultimate 64 firmware family from 3.15 on; the C64 Ultimate's 1.1.0 release notes do not mention it, and community projects (PS64, c64bridge, Lemon64 threads) report the same 404/missing keyboard on the C64 Ultimate. The workaround they use is the one we already use: write PETSCII into the KERNAL key buffer (`$0277`, count at `$C6`) by DMA. It works for BASIC, loaders and most menus and does not work for RUN/STOP, RESTORE or programs that scan the keyboard matrix, which is exactly the part of `tests/test_keyboard.py` we cannot run. Nothing better exists today; revisit when a firmware with `machine:input` appears for this product (`GET /v1/info` and a 501/404 probe will say). Sources: <https://1541u-documentation.readthedocs.io/en/latest/api/api_calls.html>, <https://github.com/dantaipan/PS64>, <https://www.lemon64.com/forum/viewtopic.php?p=1104393>.

### 2026-10-31, the "everything answers OPEN" scare, and what it was (hardware session)

**Retracted: there is no ghost device and no fault on the bus.** `OPEN 1,N,15` (no filename) returned status 0 for every device number from 4 to 30. That looked like something acknowledging every address. It is ordinary KERNAL behavior: an `OPEN` with an empty filename puts nothing on the serial bus, so there is nothing to refuse. The same `OPEN` with a filename, `OPEN 1,12,0,"$"`, gives `?DEVICE NOT PRESENT ERROR` on an empty bus, with the stock-style probing. An `INPUT#` from a channel to an absent device hangs (the KERNAL waits for a talker that is not there); that is also normal. Lesson for anyone probing the bus from BASIC: **use a name, or read from the channel**, never `OPEN n,dev,15` alone.

Electrical checks, all from BASIC or machine code with the KERNAL out of the way:
- With the 1541 off and the emulated devices disabled, asserting ATN (`POKE 56576,PEEK(56576) OR 8`) leaves DATA high: nothing on the cable or in the C64 Ultimate's port pulls it down.
- With the emulated drive and Software IEC enabled, DATA goes low as soon as ATN is asserted and stays low for the whole 2 ms sampled at about 9 us per sample (a 256-sample routine at `$C000`); releasing ATN releases it. That is the normal ATN acknowledge.
- Both the JiffyDOS and the stock KERNAL behave the same, so the KERNAL is not the issue.

**What this means for the physical-1541 stalls above: nothing is explained yet, and the earlier series needs redoing.** The 5-of-7 stall rate, and the "not the emulated drive or Software IEC" conclusion, were all measured with the **1581 attached to the bus** (powered, or switched off but attached). The user found that removing the 1581 changed behavior: before, loading from the 1541 was unreliable; after, a load from device 8 worked from BASIC. A switched-off device still attached to the bus can load the lines through its interface parts, and the FNX 1581 clone may need to be on if it is attached. So **the 1541 stall results are not trustworthy as a measure of the driver**, and the "most likely suspect" in the entry above (a bounded wait that is too short for a spinning-up drive) is still only a hypothesis. The 1581 is now off the bus entirely and stays off until there is 1581 work.

Next, in this order (each needs the 1541 powered on and the 1581 absent):
1. Boot Breadbin stage 2 from the 1541 repeatedly (the same loop as before) and count stalls. If they are gone, the earlier failures were the 1581 and this is closed.
2. If they remain: stock KERNAL (reboot after changing `Kernal ROM`), `LOAD` the 14 KB boot program from device 8 five times and read blocks with `U1`. That is the standard protocol from the ROM against this drive. If it is solid, the stall is in our driver's timing against a real drive; if it also fails, it is the drive, the cable, or the drive's own JiffyDOS ROM.
3. A stage-1 image on a second physical disk (a sector copy again) would give the direct A/B: same drive, same disk, only the bus code differs.

### 2026-10-31, state of play on the physical-1541 stall (hardware session), for whoever continues

Tools: `tools/hw/` (README there). Commits referred to: kernel experiments on the branch `iec-bit-waits` (not merged, not proven).

**Facts, measured**
- Only the physical 1541 on the bus (the emulated drive and Software IEC disabled, the 1581 removed), Breadbin stage 2 loaded by DMA with the root on device 8: the root mount stalls in most boots. Counting every clean-bus run so far the original kernel passed about 3 times in 14. The same drive, the same disk and the same file loaded with the stock KERNAL's receive code (`stockload.py`): **5 of 5 byte-identical** loads of 14,362 bytes, screen on.
- The stall state: kernel alive and in `bus_acptr`'s `@rdy` wait (unbounded, interrupts on), `$DD00 = $87` (the drive holds CLK low, DATA released), the drive's motor stopped and its LED steady on. `$90` bit 1 is only ever set by `bus_acptr`'s timeout exit, so an earlier call timed out and every later call then blocks in `@rdy`: **one timeout, then a hang**.
- The bit counter at the first timeout was 5 remaining (3 bits received) in one stall, 2 remaining in another: different positions, so not a fixed cut-off point.
- Kernel variants tried on the real drive, none shown to help: waiting 0.8 s per bit instead of 3 ms (2 stalls, 1 pass); a shorter blind window between seeing the clock rise and watching it fall (1 stall, 2 passes at the time of writing). Neither is a fix.

**What an Opus advisor said (reasoning from the 1541 DOS source, unverified here; a hypothesis list, not evidence)**
- After the 8th bit a stock talker waits forever for the listener to pull DATA (`isr04`; only ATN ends it). That is exactly our stall state, so the drive believes it sent 8 bits: **we miss CLK-high pulses**; the drive is not dropping out.
- Suspected cause: the CLK-high pulse is short (about 34 us; about 75 us in the drive's slow "UI+" mode) and the VIC's badlines (40 to 43 stolen cycles) or sprites can swallow it. A byte spans about two badlines.
- Cheap tests it proposed: (a) send `UI+` on the command channel to the physical drive before the boot (a C64 reset does not reset the drive); (b) `M-R` of `$0023` (the speed-mode flag) on the physical and the emulated drive; (c) screen off during the mount; (d) a straight-line capture of `$DD00` inside `bus_acptr` (480 samples of `lda PORT / sta cap+i`, 8 cycles each, with a CIA timer read before and after to see cycles stolen by the VIC) decoded offline for pulse widths; and recover from a timeout by asserting ATN (UNTALK), not by calling `bus_acptr` again.
- Tests (a), (b) and (d) are not done. (c) was started: round 1 with the screen blanked by DMA still stalled (one sample), and it is not yet confirmed that the blanking took effect.

**Not yet explained, and the questions that remain**
- Why the ROM's receive handles this drive and ours does not, with the same VIC and the same drive. The obvious differences are the ROM's debounced double read of `$DD00`, its sampling points, and how long it is blind between bits.
- Whether the JiffyDOS 5.0 drive ROM changes the drive's speed mode or pulse width compared to the emulated image (`M-R` the same ROM regions on both and diff them).
- Whether the 1581's earlier effect (attached, even switched off) points at weak pull-ups or load on the lines.

**Corrections to earlier entries and to other notes**
- The "phantom ATN responders" mentioned in `docs/wip.md` do not exist: that was `OPEN n,dev,15` with no filename, which puts nothing on the bus.
- Polling the screen during a disk transfer can itself corrupt the transfer (see the 2026-10-31 DMA entry); every stall above was reproduced with no DMA read for the first 20 s.

### 2026-10-31, later: the stall is not in our receive loop (hardware session). Supersedes the "state of play" entry above where they differ

Everything below: only the physical 1541 on the bus, kernel loaded by DMA with the root on device 8, 1581 removed, `tools/hw/` tools (the histogram and interrupts-off kernels are on the throwaway branches `iec-pulse-hist` and `iec-nocli`).

- **Stage 1 stalls too.** With the stock KERNAL as the host (standard protocol), stage 1 (the ROM's own `ACPTR` running inside Breadbin) ended in the same frozen state as stage 2 (`$DD00 = $87`; `$90 = 0` because the ROM's receive has no timeout): 1 stall and 1 pass in two tries, the same intermittent behaviour as stage 2. **The fault is not in `bus_acptr`.** Every change to our receive loop (0.8 s bit waits, a shorter blind window, interrupts off while waiting) was therefore aimed at the wrong place, and none of them helped.
- **The drive's pulses are fine.** A histogram of how long CLK stays high per bit (about 25 to 85 us, buckets 1 to 6 of 12 cycles) came out identical in the passing run and in five stalling runs, and matches VICE's stock 1541. Not "pulses too short".
- **Where the stall falls inside a byte:** in nine valid dumps the receive bit counter was 2, 3, 5, 4, 5, 4, 6 and so on remaining; never 0, 1, 7 or 8. We were always somewhere in the middle of a byte when the drive went quiet.
- **BASIC does not reproduce it.** On the stock KERNAL, 393 consecutive `U1` block reads of 256 bytes on a `#` channel (all on track 18, no head movement, command channel opened without a command) ran with no stall and no drive error; the same drive loads a 14 KB file five times byte-identical. So the drive, the cable, the media and the standard protocol are fine for that access pattern.
- **What differs about Breadbin, to check next:** the access pattern (the mount reads blocks spread over many tracks, so the head seeks; it opens the command channel with `I0`); the C64's state (VIC, CIA1 timer, `$01 = $35`, interrupts enabled between bytes, the REU probed just before the mount); and the cadence of attention sequences. A scan with random tracks and `I0` first is running to test the first two.
- **Corrections:** the "most likely cause" in the earlier state-of-play entry (a receive loop missing short CLK pulses) is not supported; neither are the VIC-badline and short-pulse stories. The blank-screen test was contaminated by its own DMA and proves nothing.

### 2026-10-31, a flaky test seen under VICE (cloud session), for whoever is chasing flakiness

Observed twice in about 20 runs of `tests.test_keyboard`: keys typed through real X events go missing in a burst. The full-suite failure (M0-5 build): typed `echo abc 0123`, screen showed `ehobc 0123` (the first `c`, the space and the `a` lost); the other six keyboard tests in the same VICE session passed. An earlier, unlogged smoke-test error on a cold start may be the same thing.

My working theory, for the VICE harness only: `xdotool key` presses and releases within a few milliseconds of wall time, and with VICE in warp mode both events can arrive in one batch before the emulated machine has scanned the keyboard, so the key never exists as far as the 60 Hz scan is concerned. The fix being tested is to `keydown`, wait about 60 ms, `keyup` (see `Vice.xkey`). If that holds over repeated runs it is a harness problem, not a keyboard-driver problem. If you are seeing flakiness on the hardware bench (where there is no key injection, so it cannot be this), that is a different cause: the usual suspects are screen-state races (waiting on text that is already on screen), the pause and resume of the machine in `keybuf`, and timing of the bus.

### 2026-10-31, the physical 1541's ROM before the OEM swap (hardware session)

The drive: a long-board 1541 (second revision, twist-lock), JiffyDOS 5.0 installed; the user holds an OEM `901229-05 (C)1983` (`1185`) DOS ROM for the swap and reports that only the DOS ROM (not the low-level driver ROM) is replaced. It answers `73,JIFFYDOS 5.0 1541`.

- `M-R` reads of three 256-byte windows with the **stock KERNAL as the host** (`tools/hw/romwin.py`; repeatable: the same hashes on a second read). Windows `$C000` / `$E000` / `$FF00` (sha1 prefix): physical drive `aec2a25f` / `dbd462e1` / `562faa37`; the Ultimate's `JiffyDOS_1541-II.bin` `aec2a25f` / `dbd462e1` / `5709caf0`; the Ultimate's stock `1541.rom` `aec2a25f` / `dbd462e1` / `5e6f95c2`.
- The first two windows are the same in all three, so they cannot tell stock from JiffyDOS. **`$FF00` can: it differs from stock in 183 of 256 bytes.** After the swap, that window's hash should become that of the stock ROM revision in the drive (the Ultimate's `1541.rom` may be a different revision from `901229-05`, so compare against that if it differs, and confirm the vectors at `$FFFA`).
- **The physical drive and the emulated image are different JiffyDOS builds.** They differ in two bytes of the window, both the low bytes of `JSR` targets: at `$FF31` the physical drive has `JSR $E977`, the image `JSR $E96D`; at `$FF5A` `JSR $FB83` against `JSR $FB64`. Same call sites, routines at shifted addresses, so the patch code sits elsewhere. Everything that has passed cleanly has run on the emulated image; every stall on the physical drive's build. Until the OEM ROM is tested, that is a variable we have not controlled.
- The drive's speed-mode byte `$0023` reads `00` (slow, C64-compatible pulses) on both. A full 16 KB `M-R` dump with the JiffyDOS KERNAL as host was unusable (a zero after most bytes, offset streams); do not repeat that. A full dump with the stock KERNAL takes about nine minutes.
- A side result: reading 16,384 bytes one `GET#` at a time (16,000 attention sequences, 561 s) on the physical drive did not wedge it, consistent with the 393 and 227 block reads earlier.

### 2026-10-31, the stall predates our work; what has been ruled out (hardware session)

All on the physical 1541 as device 8, nothing else on the bus (the 1581 removed, Drive A and Software IEC disabled), kernels loaded by DMA, the stock KERNAL as the host, the disk that was already in the drive. `experiments/io-stall-2026/bisect.sh` (the version that copies images) and `plainboot.py`.

**Regression bisect by loading older kernels against the same disk** (the disk format is the same for every commit: `mkimage.py` has not changed since the upstream baseline, and the disk ID is the constant `BB`). Five boots each, interleaved:

| Kernel | Passes in 5 |
|---|---|
| upstream baseline `aa58d27` (before any of our work) | 1 |
| M0-1 `a5ad5dd` (KERNAL shadowed, own vectors) | 0 |
| M0-3 `9fd51a0` (own keyboard and screen) | 3 |
| M0-4 stage 1 `07813bb` (own channel layer, ROM bus routines) | 1 |

5 passes in 20 boots overall, a quarter, with no kernel separable from the others at these sizes (M0-3's 3 of 5 is within chance of a 25% rate). **The stall is not something our changes introduced: the pre-fork upstream kernel has it.** A pass is a login prompt in 42 to 52 s; a stall is the screen frozen in the mount (at the `reu:` line or just after the banner), the drive holding CLK, motor stopped, LED steady.

**Ruled out, with the evidence** (cumulative, this and earlier entries):
- our receive code, the bit timing and the interrupt window inside it (stage 1, upstream and the ROM's own routines stall the same way);
- the drive's CLK pulse width (histogram identical on passing and stalling boots, and identical to VICE's stock 1541);
- the drive's ROM: swapped to an OEM `901229-05` (verified by hash of the `$FF00` window against the Ultimate's stock `1541.rom`; the physical drive had been running a different JiffyDOS 5.0 build from the Ultimate's image), then 2 passes in 6, the same rate;
- other devices on the bus, JiffyDOS vs stock host, turbo, the screen being on (untested properly), head seeks, the `I0` initialisation, a gap between transactions, interrupts held off through a block read (not yet run);
- the media: a timed read of all 683 sectors, one `U1` each, 0 drive errors, every block 4 to 8 jiffies, nothing slow;
- the access pattern and cadence: BASIC did 393 sequential and 227 random-track block reads, and a machine-code program calling the stock KERNAL's routines in the kernel's exact sequence did **512 block reads over a spread of tracks at full machine speed**, all with no stall and no drive error; the same drive loads a 14 KB file byte-identically 5 of 5.

**What is left, i.e. what differs between the runs that stall (every Breadbin kernel, including upstream) and those that don't (BASIC, the machine-code stress, LOAD):** the C64's own state under Breadbin (its interrupt handler and tick, the CIA and VIC setup, the REU probe, memory map), or something in the environment that only some host behaviours expose (the cable: long, a repurposed synth cable; the drive's power or RAM). In progress: the same machine-code stress with a deliberately slow IRQ handler (`BURN=4`, about 5 ms per tick) to see whether interrupt latency alone can wedge the drive. Next, with hands: a different cable (the 1581's), the 1541's second IEC socket, and a RAM test of the drive via `M-W`/`M-R`.

### 2026-10-31, the stalls are not tied to particular blocks, nor to command termination or interrupt latency (hardware session)

- **Which block each stall dies on** (the kernel's last `U1`, read from `cmdbuf` at the stall; original stage-2 kernel, 8 boots, 3 passes): track 3 sector 15; track 16 sector 1 (twice); track 11 sector 11. Always mid-byte (bits left 5, 4, 5, 6). Different blocks on different tracks, so no single bad sector.
- **Command termination is not it.** The kernel's `cmd_send` sends the `U1` text with no carriage return, so the command ends by EOI at `UNLISTEN`; BASIC's `PRINT#` and my first machine-code stress ended it with CR. The same stress with EOI only (`CR=0`): all 512 blocks, no stall.
- **Interrupt latency is not it.** The same stress with a deliberately slow IRQ handler (`BURN=4`, 5.2 ms burned on every 16.7 ms tick, about a third of the CPU): all 512 blocks, no stall.
- So, over 1,100 full block reads in the stock environment (BASIC and machine code, sequential, random and pseudo-random tracks, CR or EOI commands, normal or hostile IRQ) there is no stall, against about one per 25 to 40 block reads under any Breadbin kernel including the upstream baseline. Everything that can be varied in software and in the stock environment has been; the next variables are physical: a different IEC cable (the 1581's), the drive's second IEC socket, a shorter run, the drive's RAM and supply. `experiments/io-stall-2026/cabletest.sh LABEL [N]` runs N boots and appends `RESULT LABEL: k of N passed` to a results file, so each change gets one comparable line; the baseline is 5 passes in 20 (1 in 4 to 3 in 8 across series).

### 2026-10-31, the REU is not the cause; undocumented opcodes pass on the C64 Ultimate (hardware session)

- **REU disabled in the Ultimate's configuration** (`RAM Expansion Unit = Disabled`, the screen then shows `reu: none`), original stage-2 kernel, 8 boots on the physical 1541 with the stock KERNAL host and a clean bus: **1 pass in 8**, the same rate as with the REU on (3 in 8, 5 in 20 across series). The REU probe and the REU hardware are cleared.
- **Hammering one block:** 512 consecutive stock-environment reads of track 16 sector 1 (the `/bin` directory block that three of five recorded stalls died on): no stall. The block is just one of the most-read in a boot.
- **Illegal opcodes** (`experiments/illegal-ops` from the `reu-cache` branch, requested by the cache session): loaded with `runners:run_prg` on the C64 Ultimate, firmware 1.1.0: `ILLEGAL OPS: PASS`, 0 failures of 21 checks (LAX, SAX, DCP, ISC, SLO, RLA, SRE, RRA, ANC, ALR, ARR in binary mode, SBX, `$EB`, and the NOP forms). The kernel may use those on this machine. Not checked: the unstable ones (ANE, LXA, SHA, SHX, SHY, TAS, LAS), which the test leaves out on purpose, and any real 6510.

### 2026-11-01, more negatives on the physical-1541 stall, and a recommendation to park it (hardware session)

All on the physical 1541 as device 8, clean bus, stock KERNAL host, the original stage-2 kernel by DMA unless stated; baseline is about 1 pass in 4 (5 in 20 across series; individual series of 8 range from 1 to 3 passes).

| Change | Passes |
|---|---|
| the 1581's short IEC cable, plugged into the 1541's other IEC socket | 1 of 8 |
| upstream kernel with its IRQ vector pointed at the ROM's own handler (`$EA31`) | 2 of 8 |
| `Command Interface` disabled in the Ultimate (UCI registers off) | 1 of 8 |
| `RAM Expansion Unit` disabled (earlier entry) | 1 of 8 |

- **Drive RAM** (`tools/hw/drvram.s`): 25 passes of 8 patterns over the drive's free buffer RAM `$0300-$06FF` through `M-W`/`M-R` (about 200 KB written and read back, about 6,400 write commands): 0 mismatches.
- **State at a stall** (`envdump.py`): a stalled upstream kernel against a stock BASIC machine, every register that a read cannot disturb: the CPU port, the CIA data-direction and control registers, the VIC mode and enable registers and the SID are identical. What differs is cosmetic (character set, colours), the interrupt vectors, the KERNAL's IEC bookkeeping (consistent with "reading from device 8 in the bit loop") and the running timer counters. Upstream never touches the CIA1 timers.
- The upstream interrupt handler is the ROM's plus Breadbin's own work (cursor, sleeper scan, Ctrl-C check, scheduler tick); replacing it with the ROM's gave the same rate, and a deliberately slow handler (5 ms per tick) in the stock environment did not stall either.
- **Everything the stock environment can vary has now passed 1,600+ full block reads on this drive without a single stall:** BASIC and machine code, sequential, random and spread tracks, CR or EOI-only commands, a hostile IRQ handler, 512 reads of one block. Every Breadbin kernel, including the pre-fork upstream one, stalls at about 3 boots in 4.

**Recommendation: park the root-cause hunt.** It is a rathole by the usual test: more than 130 boots across about 30 conditions, each eliminating a hypothesis and none localising the cause, the problem appears with code we did not write, and the cost is mostly wall time on a machine that other work needs. What it costs the product is limited: the Recommended tier (UCI) and the Expanded tier (the REU cache) do not depend on repeated bus reads; Classic on a real 1541 does, and is the exposure. Reopen if any of these happens: (1) a second physical 1541 or another C64 shows the stall or does not (the cheapest high-value datum there is); (2) Classic reliability on real drives becomes a ship criterion; (3) the fast-loader work (M0-8) needs the bus understood; (4) the stall appears on the emulated drive or in a UCI-era design.

**One last piece of work worth doing before parking, because it turns the finding into product value whatever the cause:** in a stall the drive is waiting for us (CLK held low, in its talker loop, where per the 1541 DOS source only ATN ends the wait). Make the stage-2 driver time out at every bus wait, assert ATN (UNTALK) to release the drive, and retry the block. That converts a hang into a retry. It needs two things to be checked on hardware first: that ATN really releases a stalled drive, and that a stall never completes silently with wrong bytes (all recorded stalls ended in a timeout, and 1,600+ full-speed reads showed none; with the host DMA polling a corrupted transfer was seen on stage 1 and 2 alike, which is a different mechanism).

### 2026-11-01, UCI as measured (hardware session; answers WP1 and the seven items from the breadbin-next session)

C64 Ultimate, firmware 1.1.0, Command Interface enabled. Tool: `tools/hw/uci.s` + `uci.py` (a script interpreter on the C64 side polling the registers, timed with CIA2 timers A and B cascaded: 1 us resolution). The DOS target identifies as `ULTIMATE-II DOS V1.2`. Test file: 32,768 bytes in `/Temp` (a RAM disk), created through the interface itself.

| What | Measured |
|---|---|
| IDENTIFY | 2.4 ms |
| ECHO / GET PATH / GET TIME | 1.4 ms / 0.8 ms / 2.8 ms |
| OPEN (read) | 4.3 to 4.8 ms (10 samples) |
| FILE INFO | 4.7 to 5.1 ms |
| SEEK | 0.8 ms |
| CLOSE | 0.8 to 0.9 ms |
| CREATE file (open for write, create) | 54 ms |
| WRITE 32 KB in 64 requests of 512 bytes | 1.53 s, **21 KB/s** |
| **READ 32 KB** in requests of 256 / 512 / 4,096 / 32,768 bytes | **15.7 / 16.1 / 16.2 / 16.2 KB/s** (2.03 to 2.08 s) |
| **LOAD REU** of the 32 KB file (needs the file open first) | **6.2 ms, about 5 MB/s**; reply `$008000 BYTES LOADED TO ...` |

1. **Latency** is in the table. **Throughput** through the data register is about 62 us per byte, flat in the request size: the cost is the byte-wise register read (`LDA $DF1E` loop storing to memory), not the command. A request larger than 512 bytes completes as a chain of `Data More` chunks (one command, 32,768 bytes). Anything that wants more than about 16 KB/s should not read through `$DF1E`: **`LOAD REU` moves a file into the REU on the Ultimate's side at about 5 MB/s**, after which the REU-to-C64 DMA is the only C64 cost. The DMA bit of the control register (`$DF1C` bit 7) was not tried.
2. **Status strings and errors:** open of a missing file `FILE DOESN'T EXIST` (no number); read with no file open `85,NO FILE OPEN`; close with none open `84,NO FILE TO CLOSE`; write to a file opened read-only `ACCESS DENIED`; read past the end of file returns no data and an **empty status**; seeking to or beyond the end of file `00,OK`; `LOAD REU` with no file open `85,NO FILE OPEN`. `FILE STAT` with the absolute path that `OPEN` accepted returned `82,FILE NOT FOUND` (not understood; `FILE INFO` after an open works and returns 22 bytes: size, date, time, extension, attributes, name).
3. **Two files open at once:** a **second open on the same target succeeds** (`00,OK`, re-opens). **Both DOS targets (`$01` and `$02`) can have the same file open at the same time with independent positions**, and a command on one target does not disturb the file open on the other (a read on target 1 continued at byte 16 after a seek on target 2 to byte 100, and target 2 read from byte 100).
4. **Interrupt on completion: not usable as documented.** With the IRQ bit written, the identification register never read `$49` at the moment the data was ready, and after that command the interface did not return to idle: the next command timed out (100 s in my loop). Poll.
5. **Network target (`$03`) is present:** `ULTIMATE-II NETWORK INTERFACE` (34-byte identification, `00,OK`). The control target (`$04`) answers `CONTROL TARGET V1.1`. Not exercised further.
6. **Mounted image write-back: not measured yet** (needs the drive to write and then a look at the file on the Ultimate's side).
7. **Effect of the UCI registers on the 1541 path:** none seen. The physical-1541 stall rate is the same with the Command Interface disabled (1 of 8) as enabled (about 1 in 4).

### 2026-11-01, UCI as measured: CORRECTION to the throughput above, and more (hardware session)

**The 16 KB/s read figure in the entry above was my measuring loop, not the interface** (a `JSR` to a store routine with a wrap check per byte, about 60 cycles; the breadbin-next session spotted this). With a tight loop (`tools/hw/uci.s` ops 5 and 6) reading a 32 KB file:

| Read loop | Throughput |
|---|---|
| tight loop, `DATA_AV` tested on every byte (`LDA $DF1C / BPL / LDA $DF1E / STA page,Y / INY / BNE`, about 20 cycles) | **44.0 to 44.8 KB/s** (0.73 s), the same for 512-byte, 4,096-byte and 32,768-byte requests |
| tight loop, no status test, 512 bytes per chunk (about 14 cycles) | **61.6 to 63.3 KB/s** (0.52 s); the per-chunk handshake costs about 0.2 ms |

So the interface keeps up with the CPU and the figure to design with is about **44 KB/s with a safe loop, 62 KB/s blind**. The 21 KB/s write figure was measured with the same kind of loop (the command is built byte by byte through a routine) and is probably also loop-bound; not re-measured.

- **`LOAD REU`** (the file must be open for read): 32 KB 6.2 ms; **128 KB 13.7 ms (9.6 MB/s); 512 KB 44.4 ms (11.8 MB/s)**: a few ms of fixed cost plus about 12 to 13 MB/s. Reply text: `$080000 BYTES LOADED TO ...`.
- **Create (open for write, create always, flag `$0A`):** 54.8 to 55.7 ms for a new file, the same for an overwrite; close 1.1 ms. Flag `$0E` (write + create new + create always) answers `FILE EXISTS` for an existing file: use `$0A` to overwrite.
- **Paths:** `CHANGE DIR /Temp` works (7.8 ms); `GET PATH` returns `/Temp/`; `OPEN` accepts an absolute path. **`FILE STAT` (`$08`) answered `82,FILE NOT FOUND` for every name I gave it, absolute or relative, while `OPEN` and `FILE INFO` of the same file work**; use `OPEN` + `FILE INFO` (4.9 ms, 22 bytes: size, date, time, extension, attributes, name) to get a size.
- Not tried: the DMA bit (`$DF1C` bit 7), SAVE REU, writes at higher rates.

### 2026-11-01, ATN frees a stalled drive (hardware session)

`tools/hw/atnprobe.py`: boot the original stage-2 kernel by DMA on the physical 1541 (clean bus) until it stalls, then point the IRQ vector at a probe in free RAM (the hung kernel keeps taking timer interrupts), which calls the driver's own routines: `UNTALK` under ATN, then `TALK` device 8 secondary 2, then reads the drive's buffer byte by byte. Three stalls, three identical outcomes:

- **Before:** CLK held low by the drive, DATA released (`$DD00 = $87`), `ST = $02`.
- **After `UNTALK` under ATN:** CLK released (DATA reads low, the ATN acknowledge while the bus is in attention).
- **A fresh `TALK` is answered** (`ST = 0`), and the drive sends the **rest of its buffer ending with a proper EOI and no timeout**: 61, 192 and 146 bytes. If it continued from its pointer, as it appears to, it had already sent 195, 64 and 110 bytes of that 256-byte block before the stall: the stall point is spread over the block, not fixed.
- (Display bug in that run, fixed in the tool: the second stall was printed as "256, no EOI" because the probe's flag shared a byte with the first-bytes copy; the counts above are right.)

**So the drive is healthy and recoverable: ATN is all it needs.** A recovery in the driver is: on any receive timeout, send `UNTALK` (ATN), then re-issue the whole `U1` (a fresh block, not the remainder), `TALK`, and read again; the unbounded wait in `bus_acptr`'s `@rdy` becomes a bounded one so a hang can no longer occur. Not yet tried in the driver: how often the retry itself stalls (about 1 in 40 block reads by the earlier rate), and whether a stalled receive can ever complete *silently* with wrong bytes; every recorded stall ended in a timeout.

### 2026-11-01, UCI write throughput re-measured with a tight loop (hardware session)

The 21 KB/s write figure was loop-bound as well. With a tight loop (`uci.s` op 7: the header four bytes, then 512 bytes sent with `LDA page,Y / STA $DF1D / INY / BNE`, about 13 cycles per byte) writing 32 KB, 127 requests of 512 bytes and 125 more: **64.8 to 65.1 KB/s**. `FILE INFO` of the file afterwards reports exactly the bytes sent (129,024 = 252 x 512), so nothing was dropped. Create for write about 56 to 58 ms; close 1.2 ms. So polled **reads reach 44 KB/s (status checked per byte) to 62 KB/s (blind), writes 65 KB/s**; `LOAD REU` is 10 to 12 MB/s.


## Request from the cache session, 2026-10-31

1. (Answered: PASS 21 of 21, see above.) Run `experiments/illegal-ops` once on the C64 Ultimate (README has the build line and what a FAIL means). It decides whether the kernel may use the stable undocumented opcodes. Expected: `ILLEGAL OPS: PASS` (it does under VICE).
2. When the regression bisect is done: the cache A/B on `reu-cache` (`make CACHE=0` against `make CACHE=2`, cold REU each boot, five or more boots each), and one run of the `Cache` behaviours that need hardware: warm boot should show far fewer bus reads. The cache does not fix the root-mount stall; it can only hide it on REU machines.

### 2026-11-01, ATN recovery in the driver: 8 of 8 boots on the physical 1541 (hardware session)

`fix/iec-recover` (commit c2e13ca, on top of the cloud kernel): `bus_acptr`'s ready wait is bounded (about 2 s, three passes of a 256 x 256 loop with interrupts enabled; it sets ST bit 1 like the other timeouts), and `iec_read` (blk.s) stops at the first timeout, sends UNTALK under ATN (`iec_in_end`) and asks for the block again, up to three times in all. Cost +56 bytes of code (13,400 to 13,456); room below $CF00 after merging main is 180 bytes.

Series: the image written onto the physical disk (683 sectors verified; the copy took a little over 25 min, so `mcdup.py` now allows an hour), stock KERNAL host, DMA boot, clean bus, 8 boots: **8 of 8 reached the login prompt, 52 s each** (the unmodified kernel passed about 1 in 4 on the same drive and cable; 5 of 20 across series). Not measured: how often the retry fired in those boots (no counter; the 52 s is a pass without a visible 2 s wait, a boot with one stall plus recovery would show about 54 s), and a block checksum is not available, so a stall that completed with wrong bytes is not excluded by this series, only by the earlier observation that the stalled drive ends the buffer with EOI. Not run: VICE tests, JiffyDOS-ROM subset, the hardware list.

### 2026-11-01, cache A/B on the physical 1541 (hardware session)

Main at the merge of `fix/iec-recover`, built with `make CACHE=0` and `make CACHE=2` (cache on, every boot cold), DMA boot on the physical 1541, stock KERNAL host, clean bus, alternating, 5 boots each: **10 of 10 reached the login prompt, 52 s every time** (no difference between the modes to the second). Expected: a cold cache only adds REU writes next to a boot dominated by bus reads, and the retry path keeps the root mount working. Not measured: a warm boot (`CACHE=1`, second boot, matching build id on the disk), where the number of bus reads should drop; that needs the image written onto the physical disk with the same build, and the bus-read count is not exposed to a DMA boot. Not run: the `Cache` behaviours under VICE (the container suite covers those).

### 2026-11-01, UCI control bit 7 (DMA), as measured (hardware session)

The public documentation (core UCI architecture page) says only: bit 7 of `$DF1C` set when the command is pushed makes the Ultimate "enter DMA mode immediately", ending when the command is done; bit 6 (TRIGGER) does the same once `$FF00` is written. It does not say what DMA mode is for, and no DOS or control target command in the documentation moves data into C64 memory. Measured with `uci.py dmabit` (new op 8 SETPUSH in `uci.s` changes the byte pushed to `$DF1C`): the DOS target commands ECHO, IDENTIFY and FILE STAT pushed with `$81` instead of `$01` behave exactly as with `$01`: same responses and status, same latency (ECHO 912 vs 918 us, IDENTIFY 2.5 ms), no hang, the interface returns to idle and the next plain push works. So the bit is accepted and harmless on the DOS target and gives no faster or different data path; it is not a DMA read of the response queue. Conclusion for the UCI v1 design: leave bit 7 alone and use the polled byte path (read 44 to 62 KB/s, write 65 KB/s) or `LOAD REU` for bulk. Not measured: whether the C64 is actually halted during the command (the timing source in the test is the C64's own clock), and bit 6.

### 2026-11-01, JiffyDOS ROMs under VICE: Boot, Cache, Drives (hardware session)

Main at the merge of `fix/iec-recover` (plus the cache A/B notes), VICE 3.10 (macOS app, windowless recipe in `docs/testing.md`), the JiffyDOS C64 KERNAL and the JiffyDOS 1541-II DOS ROM as the Ultimate holds them (`-kernal`, `-dos1541`, `-dos1541II`, images kept out of the repository), `python3 -m unittest tests.test_system.Boot tests.test_system.Cache tests.test_system.Drives`: **39 tests, all OK, 1,868 s.** That covers the recovery change on the bus driver with the JiffyDOS drive timing. Not run: `Persistence`, `REU`, `Pool` classes, `test_keyboard`, `test_console` (the container suite ran the full set on stock ROMs: 55 green).

### 2026-11-01, UCI v1 assumptions checked on hardware (hardware session)

`uci.py gaps`, `gaps2`, `gaps3` (DOS target, firmware 1.1.0). The "unverified" list in `docs/design/next/uci-v1.md`:

- **(b) DIR attribute at offset 11 of FILE INFO: confirmed.** A FILE INFO / FILE STAT packet is: size (4 bytes LE), date/time (4), then 4 bytes of which the last (offset 11) is the attribute and the first three the extension (`BIN` + `$20` for a file: archive; `$00 $00 $10` for a directory: AM_DIR), then the name from offset 12. Seen: `00040000 615d0f1b 42494e20 676170312e62696e` (1,024-byte file `gap1.bin`) and `00000000 615df41a 00000010 67617064697232` (directory `gapdir2`).
- **(c) DELETE, RENAME and CREATE DIR take absolute names after a CHANGE DIR elsewhere: confirmed.** After `CD /Temp/gapsub` (GET PATH answered `/Temp/gapsub/`), `CREATE DIR /Temp/gapdir2`, `RENAME /Temp/gap1.bin` to `/Temp/gap3.bin`, `DELETE /Temp/gap3.bin`, `DELETE /Temp/gapdir2` and (after `CD /Temp`) `DELETE /Temp/gapsub` (a directory) all answered `00,OK` and acted on the absolute names. Each of these took about 57 to 70 ms.
- **(d) OPEN `$02` (write only, no create, no truncate) does not truncate: confirmed.** A 1,024-byte file opened with `$02`, closed, still reports 1,024 bytes by FILE INFO.
- **(a) DATA_ACC / 512-byte packets: no packet skipped, by count.** Reads of 32 KB in 256, 512, 4,096 and 32,768-byte requests all returned exactly 32,768 bytes with `00,OK` statuses (earlier entries). The content of every packet was not compared (the test discards it); a pattern-file `cat` is still the right check.
- **Surprise, FILE STAT (`$08`) by name answers `82,FILE NOT FOUND` for a file that was just written and closed**, in all four attempts (absolute and relative names, with the current directory at `/Temp/`, `/` and a subdirectory), while the same file opens normally (`$02` read) and FILE INFO of the open file answers correctly; FILE STAT worked for a directory and for the file after it was renamed. Cause not found. Consequence for UCI v1: do not rely on FILE STAT by name to probe a file that was just written; open it and use FILE INFO.
- Create for write (flag `$0A`, overwrite) 56 ms; CREATE DIR 57 to 60 ms; DELETE 59 to 61 ms; RENAME 70 ms; CHANGE DIR 11 to 15 ms; GET PATH 1.2 to 1.7 ms.

### 2026-11-01, image write-back timing (hardware session; `tools/hw/writeback.py`)

Setup: `build/breadbin.d64` put on `/Temp/wb.d64` by FTP, mounted read/write (`mode=readwrite`, by path) on drive A (bus 9), drive reset, then from BASIC `OPEN 15,9,15`, `OPEN 2,9,2,"#"`, a 15-byte marker printed into the buffer and `U2:2 0 1 1` (the drive answered `00, OK,00,00` by JiffyDOS `@`). The image file was then fetched by FTP every second and compared at track 1 sector 1. **The block did not appear in the file**: not within 45 s of the U2, not after closing channels 2 and 15, and not within 30 s after unmounting the image (`drives/a:remove`). So with this path (REST mount of a Temp file as read/write, FTP read-back) no write-back to the file was observed at any point, including the unmount. The cause is not established: the writes may stay in the emulated drive's memory image, the flush may need a menu action or a drive power cycle, or `/Temp` (the RAM disk) is handled differently; not tested: a file on the SD card, the `unlinked` mode's documented behaviour next to it, `drives/a:reset` after the write, a longer wait. For UCI v1 (image write-back) the safe reading is that nothing guarantees an emulated drive's changes reach the file; do not depend on it.


### 2026-11-01, UCI v1 in the real kernel, first run on the Ultimate (hardware session; `tools/hw/ucirun.sh`)

Main at the UCI v1 merge, `build/breadbin.d64` in the emulated drive A (bus 9, "DMA Load Mimics ID" set to 9 for the run and restored to 8), DMA boot, login as root, shell commands typed by DMA. **It works the first time**: `mkdir /u`, `mount uci /u` (listed as `uci on /u (uci)`), `ls /u` (`SD Flash Temp`), `ls /u/Temp` (about 50 entries, wrapped at the screen width, one name cut with `?`), `cat /u/Temp/hello.txt` (`hello from the host`). Read and write round trip: a 40,000-byte pattern file copied from the host with `cp` to the RAM disk stops at the c64fs file size limit (`cp: file too large`, 35,840 bytes kept), copied back with `cp /tmp/p /u/Temp/pat2.bin`: the 35,840 bytes on the Ultimate are **byte-identical to the first 35,840 bytes of the original** (`cmp`, checked on the host over FTP), so UCI reads and writes of 70 packets deliver the right content (this settles the content half of bench check (a)). `mkdir`, `cp` into the new directory, `rmdir` of the non-empty directory (`directory not empty`, the firmware's answer is mapped), `rm`, `rmdir` and a final `ls` (`no such file or directory`) all behaved as they should. Not run: `Temp\..` (the kernel refuses backslashes anyway), directory commands next to an open file, timing of `cp` from the shell, `wc -c` (the `wc` here takes no `-c`).

### 2026-11-01, recovery fix after the module loader merge (hardware session)

Main at `0a4dba1` (module loader, SYS_CACHE ops 4 to 6, KSTART `$9600`): image written to the physical 1541 (683 sectors verified), DMA boot, stock KERNAL host, clean bus: **5 of 5 boots reached login (32, 22, 22, 22, 22 s)**, so the retry fix holds with the new code size. Boots are faster than the 52 s measured on the earlier tree (not investigated which change did it; the physical drive here still carries the OEM DOS ROM). The `Boot` class under VICE with the JiffyDOS C64 and 1541-II ROMs on the same tree: 26 tests OK (896 s). Not run: hardware list on this tree (waits for the physical drive to be off or the JiffyDOS drive ROM to be back).

### 2026-11-02, the reassembled 1541 with the JiffyDOS ROM: no stall, with or without the retry (hardware session)

The user swapped the drive's DOS ROM from the OEM part back to the JiffyDOS chip (same chip as originally), reseated the RF shield, resealed the case, put back the original cable (the one exonerated earlier) and added a ferrite clamp at the drive end. Main at `67d0972`, image written to the physical disk (683 sectors verified), DMA boot, stock KERNAL host, clean bus, alternating a kernel with the retry fix and one with the two retry hunks reverted (`git revert` of c2e13ca on the same tree): **6 of 6 boots to login with the fix (32, 22, 22, 22, 22, 22 s) and 6 of 6 without it (22 s each)**. The unfixed kernel used to stall in about 3 of 4 boots on this drive. So with this drive ROM, cable and clamp the stall did not appear in 6 boots of the old code; which of the three changes (the cable swap, the clamp, the re-seating of the ROM and shield) removed it is not known, and with a 25% chance of passing per boot, 6 passes in a row is not much (about 18%) if the old rate still held. Not run: more boots, the combination changes one at a time.

### 2026-11-02, where the 25 minutes of a disk copy go (hardware session; `mcdup.py --variant`)

60 sectors of `mcdup` onto the physical 1541 (JiffyDOS drive ROM, stock KERNAL host, source image in the emulated drive A on bus 9): source read only (`--variant srconly`) 40 s, write without the read-back (`noverify`) 101 s, full copy with the read-back 141 s (polled every 5 s). Per sector: reading the source about 0.67 s, writing to the target about 1.0 s, the read-back verify about 0.67 s, so 2.3 s and 683 sectors take 27 minutes. The three transfers of 256 bytes at stock IEC speed (about 0.4 s each) and the commands and status reads are most of it; the drive's own write job is the rest. A per-phase timer inside the copier did not work: the jiffy clock stops while the serial routines hold interrupts off (it gave 0.8 s a sector where 2.3 s elapsed), CIA1 timer B chained to timer A gave nonsense, and the TOD clock stayed at zero. A drive-side routine that takes whole tracks over a faster protocol and writes them in one rotation would move the bound to the bus speed of whatever protocol is used.

### 2026-11-02, a nibbler (Keymaster dual-drive GCR nibbler) as the copier, in VICE (hardware session)

`keym.d.nibbler.prg` from the Ultimate's SD card runs under VICE 3.10 (true drive emulation, real time): the menu takes keys from the key buffer, `c` and Return start the copy of drive 8 to drive 9, it reports "copy complete" in 49 s. The destination is not a readable disk: with a raw-track (G64) destination, `c1541` finds none of the 683 sectors, the VICE drive says `file not found` on `LOAD"$",8`, and the same happens for a standard CBM DOS source disk (XCOPY), while a freshly formatted G64 reads back fine. The nibbled tracks do contain sync marks like a formatted disk. Not run: the same on the real drive (the user offered to swap media for an emulated-drive-to-1541 test where "did we get a directory" is the check), other nibblers, XCOPY.

### 2026-11-01, kernel module loader and exec, JiffyDOS ROMs and hardware (hardware session)

JiffyDOS C64 and 1541-II ROMs under VICE: Boot + Drives on the CBM-DOS-module tree 30 tests OK; Boot, Drives, Pool, Modules, Persistence on `d991b1a` (exec, `cbm.km`, `uci.km` together) **34 tests OK, 1,662 s**. On the real Ultimate (`ucirun.sh`, emulated drive A on bus 9): `ps` after login shows init, sh, ps; the shell keeps working after `exec /bin/ps` (a child, by design); `mount uci /u` loads the module (`mod ls`: 10 pages, `free` 6 to 9 K used), `ls /u` and `cat` work, `umount /u` frees it (`mod ls` empty, 6 K); with the Command Interface disabled (and restored afterwards) `mount uci /u` answers "no such device or no disk" and nothing is loaded. Not run: the hardware list (the physical drive collides with drive A on bus 8), `Cache` and `REU` classes with JiffyDOS.

### 2026-11-02, the Keymaster nibbler on the real drives: it works (hardware session; `tools/hw/nibsetup.sh`, `nibtest.py`)

Setup: stock KERNAL, Software IEC off, the emulated drive A at bus 8 with `XCOPY.D64` (read-only), the physical 1541 with a scratch disk, both off, then the nibbler's "change device #" dialog: it renumbers the drive that is switched on first to #9 (the physical 1541, powered on by hand when the prompt "turn on drive to be #9" appeared; the nibbler writes the new number into the drive), then "turn on drive to be #8" (drive A powered on through the REST API), then the copy from #8 to #9 (menu `c`, Return). Observed by the user at the machine: the heads moved at speed, the write activity was fast, the program reported "copy complete" with no error after about 2 to 3 minutes (the 49 s seen under VICE was therefore not the real figure). Checks afterwards: `LOAD"$",9` listed `"x - copy / fatum"  13 prg, 651 blocks free` from the physical drive, and `LOAD"*",9` of that file put exactly the 3,131 bytes of XCOPY's program into memory: **byte-identical to the file in the original image** (13 data blocks, plus the directory and BAM). Not a whole-disk compare (only those blocks were read back), and the disk copied was a standard CBM DOS disk, not our c64fs image, which would additionally prove that nothing depends on the BAM; the whole-disk read-back of the physical drive against the image (a reader, like `mcdup` in reverse) is the missing check. The device number the nibbler wrote lives in the drive's RAM, so a power cycle brings the physical drive back to 8. Config restored afterwards (JiffyDOS KERNAL, Software IEC on, drive A back at bus 9, with `XCOPY.D64` still mounted in it).

### 2026-11-02, the nibbler with no hands: renumber the hardware drive in software (hardware session; `tools/hw/nibcopy.py`)

The first nibbler run needed the user to power the physical drive off and on for the nibbler's "change device #" dialog. It is not needed: the 1541 keeps its device number in RAM, so with the emulated drive A switched off (`drives/a:off`) the physical drive (wired as 8) is renumbered by a memory write over the command channel, `M-W` to $0077 with the listen address $29 (device 9) and to $0078 with the talk address $49 (`open15,8,15,"m-w"+chr$(119)+chr$(0)+chr$(2)+chr$(41)+chr$(73)`), then drive A is given bus ID 8, the image and power, and the nibbler's default copy (8 to 9) is run. Afterwards `UI` sent to device 9 resets the drive, which reads its switches again and is back at 8; no power cycle. Two traps found on the way: **`runners:run_prg` and `runners:load_prg` both reset the machine, and the reset line takes the renumbered drive back to 8** (the nibbler then says "device not present - drive #9"), so the program is put into memory by DMA (`$0801`, the BASIC pointers at $2D, $2F, $31 and $AE set to the end) and started with `RUN` from the key buffer; and the screen test for "copy complete" must look at row 19 (the copying line is row 16, "press any key" row 22). Run under `tools/with-lock -r ultimate` on the stock KERNAL host with Software IEC off (`nibsetup.sh up IMAGE`, `down` afterwards).

Result with `BBI Copy V6.3 (TOOL).d64` (a different image from the first run) onto the scratch disk: copy complete (the user watched it), the physical drive back at 8 by software, `LOAD"$",8` lists `"bbi-copy6.3" prg 28, 636 blocks free`, and the 28-block program loaded from the physical drive is **byte-identical (6,912 bytes) to the file in the image**. Two runs now: the nibbler gives a working copy in 2 to 3 minutes, against 27 for `mcdup`. Still not run: a c64fs image through it with a whole-disk read-back compare.

Which resets take a software-renumbered 1541 back to device 8, measured with the drive at 9 and drive A off: `machine:reset` does **not** (still 9 afterwards, 8 absent); `machine:reboot` **does** (8 present, 9 absent after about 18 s); `UI` on the command channel does (about 8 s); `runners:run_prg` and `runners:load_prg` do (the failure above). So `nibsetup.sh down`, which reboots to restore the KERNAL and Software IEC, un-renumbers for free; the explicit `UI` in `nibcopy.py` is only needed when nothing reboots afterwards.

### 2026-11-02, our own c64fs image through the nibbler, onto the usual disk (hardware session)

`nibcopy.py` now takes a local image (it uploads it). Main at `71ac25f` (build of that tree, 174,848 bytes) onto the user's usual disk with the nibbler, hands-free: the physical drive back at 8 afterwards, `LOAD"$",8` lists `"breadbin" prg 59` with "0 blocks free" (the image has no CBM BAM, so DOS counts nothing free), and **3 of 3 boots of Breadbin from that disk reached login (32, 22, 22 s)**. That settles the c64fs half of the open caveat: the nibbler copies an image that is not a CBM DOS disk correctly enough to boot and run from. Not run: a sector-by-sector compare of the whole disk against the image (the boot reads only what the boot needs; a full compare needs a reader like `mcdup` in reverse).

### 2026-11-02, hardware owner takeover: what had to be found out (Agent A)

Learned by trying on the machine, recorded so the next reader does not repeat it.

- **Drive bus ID is a configuration item, not a drive call.** `GET /v1/configs/drive%20a*/*bus*` returns `Drive A Settings / Drive Bus ID` with `current`, `min` 8, `max` 11, `default` 8 (it read 9 on the takeover). Set it with `PUT /v1/configs/drive%20a*/*bus*?value=N` (the example in the API documentation, `api/api_calls.rst` around line 238, in the 1541u-documentation repository). `tools/ultimate.py` has no method for it yet; use `call("PUT", ...)` with `params={"value": N}`.
- **The Boot class needs the boot disk on device 8.** `Boot` types `LOAD"*",8,1` at the BASIC prompt, so a kernel loaded from drive A on bus 9 with the physical 1541 off answers `?device not present error`. The fix used for the run: drive A to bus 8 for the duration (the physical drive is off, so there is no collision), restore to 9 afterwards with a `trap` on exit. The notes' "Normal config" (drive A on 9) is right for the `ucirun.sh` path (DMA load mimics ID) and wrong for the `Boot` path.
- **Test names in the task list were not the real ones.** The short numbers used in the work package are not the unittest names. In `tests/test_system.py` the `Boot` class has `test_02_echo`, `test_07_directories`, `test_10_mv_cp` and `test_13_ctrl_c_blocked_reader`; `test_13_pipe`, `test_07_ctrl_c` and `test_10_shell` do not exist. Run by full name (`tests.test_system.Boot.test_02_echo`).
- **Shell cwd gotcha.** The tests and `make` need the tree they test. Build and test a commit in its own worktree (`git worktree add --detach <scratch>/tip main`), not in the shared checkout, which another session may switch.

### 2026-11-02, informal timings from the takeover runs (unofficial, from unittest and job logs; not a benchmark)

Wall-clock as reported by `unittest` for the whole run, so setup (boot, mount, login wait) is included. Tip `cac322d` built in a detached worktree; Ultimate on firmware 1.1.0; drive A on bus 8 for the runs, physical 1541 off.

- `Boot`, 4 tests (`test_02_echo`, `test_07_directories`, `test_10_mv_cp`, `test_13_ctrl_c_blocked_reader`): **160.7 s**, all OK. That is about 40 s a test, and `Boot` boots once per class, so this is mostly one boot plus four short shell sessions.
- `Console`, 6 tests: **137.5 s**, all OK. About 23 s a test.
- A failed attempt (wrong drive bus, `LOAD"*",8,1` to an absent device): **94.7 s** to a `wait_shell` timeout. A wrong setup costs about a minute and a half before it shows; check the bus first.
- Earlier, from the notes: physical 1541 boots to login 22 to 52 s (stock KERNAL, 22 s in the normal case, 32 s the first boot after a write); the physical image write (`mcdup`) about 25 to 27 min; the nibbler copy 2 to 3 min.

### 2026-11-02, tip `cac322d` on the physical 1541 (hardware owner, Agent A; first run of the new owner's session)

Ultimate firmware 1.1.0; physical 1541 powered on by hand (device 8), its disk the usual media (the user confirmed it may be overwritten). Scripts were scratch-only (not in the repository): `image_physical.sh` (stock KERNAL, Software IEC off, then `tools/hw/nibcopy.py`, then `nibsetup.sh down` on exit) and `physboot.sh` (the same configuration, then `plainboot.py build/breadbin.prg`, then restore on exit). Both under `tools/with-lock -r ultimate`.

- **Imaging:** `nibcopy.py build/breadbin.d64` with the nibbler from the Ultimate's scratch: "copy complete" after **50 s**; the physical drive renumbered to 9 in software and back to 8 (its `UI` reset); `LOAD"$",8` lists `"breadbin" prg 59`, `0 blocks free`. Not checked: a sector-by-sector compare of the disk against the image.
- **Boot from the physical 1541:** `plainboot.py`, stock KERNAL, Software IEC off, root on device 8: **login after 32 s**, one boot. One boot proves little; the series is still to run.
- **Restore:** drive A bus 9 and JiffyDOS KERNAL confirmed afterwards.
- **Not run:** the hardware test list beyond the Boot and Console runs (below), the physical smoke test of the coalesced branches beyond this login, and any boot series.

Same session, under VICE-free hardware runs with drive A on bus 8 (physical off), restored to 9 after each: `Boot` 4 tests (`test_02_echo`, `test_07_directories`, `test_10_mv_cp`, `test_13_ctrl_c_blocked_reader`) **all OK, 160.7 s**; `Console` 6 tests **all OK, 137.5 s**. Tip built in a detached worktree from `main`.

### 2026-11-02, tip `cac322d` on the physical 1541: five-boot series (hardware owner, Agent A)

Same configuration as the single boot above (stock KERNAL, Software IEC off, root on device 8, `plainboot.py build/breadbin.prg`, `physseries.sh` scratch script), one configuration setup for all five: **5 of 5 reached login, 22 s each**. The 22 s is the common time in the notes (no visible retry wait); the one-boot 32 s run above was the first boot after the write. Config restored afterwards (JiffyDOS KERNAL, Software IEC on, drive A bus 9 confirmed).

Not run: the boot-time comparison against the pre-fork tree on the same drive, the coalesced-branch smoke beyond login (the `Exec`, `Modules`, `Drives` and `Persistence` classes on the Ultimate), and a sector compare of the disk.

### 2026-11-02, a wrong-target run (lesson, Agent A)

Ran `tests.test_system.Exec`, `Modules` and `Persistence` against the Ultimate (`BREADBIN_TARGET=ultimate`): **all 7 errored** with `could not connect to VICE monitor`, in about 140 s, and touched nothing on the machine (drive A set to bus 8 and restored to 9 as usual). Those classes build their target with `Vice(IMAGE)`, so they are VICE-only; the Ultimate backend covers the `Boot`, keyboard and console classes that are built with `make_target`. Check a class's target (`grep -n "Vice(\|make_target" tests/test_system.py`) before a hardware run. The same classes are the VICE-side check for the coalesced branches (exec, modules, persistence), still to run under VICE with stock ROMs.

### 2026-11-02, tip `cac322d` under VICE 3.10 (bundled app, windowless `-console`, stock ROMs): Exec, Modules, Persistence (Agent A)

`tests.test_system.Exec`, `Modules` and `Persistence` (the classes that the Ultimate run could not take): **7 of 7 OK, 342 s**\* , in a scratch HOME with the bundle's `share/vice` (recipe in `docs/testing.md`, "Windowless VICE on macOS"), under `tools/with-lock` (the `vice` lock was held by another session for a while first). The output has Python `ResourceWarning`s from tempfile cleanup in the harness, not from the system under test. Not run: `Drives`, `Cache`, `REU`, `Pool`, the JiffyDOS-ROM set, `test_keyboard`.

### 2026-11-02, tip `cac322d` under VICE 3.10, stock ROMs: Cache, REU, Pool (Agent A)

`tests.test_system.Cache`, `REU` and `Pool` (VICE-only classes, as the Exec/Modules/Persistence entry above): **11 of 11 OK, 735 s**, windowless `-console`, scratch HOME, `tools/with-lock` (queued behind the gate-2 `vice` lock, then run). Not run: `Drives`, the JiffyDOS-ROM set, `test_keyboard`, the full suite.
### 2026-11-02, milestone gates on main 9693358 (emulation only, no hardware)

Gate 1, full suite with stock ROMs: `tools/ci/run.sh test` (container, warp, under `tools/with-lock`). Host tests `make test-host`: 94 run, OK, 35 skipped (py65 not installed). VICE: 63 run, OK, 2917.2 s, `EXIT=0`. Started 09:33:15, ended 10:22:08. The run's 63 tests are as the container reports them; keyboard and console classes were not checked separately.

Gate 2, JiffyDOS subset: `tools/with-lock -- python3 -m unittest tests.test_system.Cache tests.test_system.REU tests.test_system.Boot tests.test_system.Drives tests.test_system.Pool -v` with `BREADBIN_VICE_ARGS` set to the JiffyDOS C64 KERNAL and 1541-II ROM images (macOS VICE 3.10, windowless, warp). 43 run, OK, 2221.2 s, `EXIT=0`. Started 10:54:46, ended 11:37:18.

Not counted: two earlier gate 2 attempts. The first (10:22) errored 17 tests because the results worktree had no `build/` directory (setup, not a kernel result); `make` fixed it. The second (10:24) was killed by a 30-minute background limit at `Drives.test_breadbin_disk` with no verdict; 27 tests passed and none failed before the kill.

Both runs on main tip 9693358. Results only; nothing built or changed in the tree.
`tests.test_system.Cache`, `REU` and `Pool` (VICE-only classes, as the Exec/Modules/Persistence entry above): **11 of 11 OK, 735 s**\* , windowless `-console`, scratch HOME, `tools/with-lock` (queued behind the gate-2 `vice` lock, then run). Not run: `Drives`, the JiffyDOS-ROM set, `test_keyboard`, the full suite.

\* Unexclusive: host VICE under a plain `vice` slot, with other VICE runs possible during it. The wall-clock figure is a run duration, not a measured benchmark; the load underneath was described as light but not measured, so the error bar is unknown. Pass/fail results are not affected by the choice of run.

Load snapshot for the footnote above (host, 2026-11-02, from `uptime`, one sample, not during the runs): 8 CPUs, load averages 3.08 / 3.52 / 3.32, seven user sessions. So the machine was about 40% busy across everyone, not idle; the VICE runs were not measured against that load. The error bar is that load, unmeasured per run.

### 2026-11-02, new runner: JiffyDOS-ROM drive set in the container, VICE 3.x (Agent A)

Tip `939a83f` (main), `tools/ci/run.sh test-only` with `BREADBIN_CI_JIFFY` (JiffyDOS C64 KERNAL and 1541-II ROM from the CI cache, not in the repo), under `tools/with-lock` (VICE slot). `Boot.test_02_echo` and `Drives` (6 tests including `test_cbm_disk`, `test_breadbin_disk`, `test_format`): **6 of 6 OK, 550 s**. Not run: `Boot` (rest), `Cache`, `Pool` with JiffyDOS, `test_keyboard`, the full suite, the physical 1541.

### 2026-11-02, new runner: physical 1541 power-cycled (fresh device 8), five-boot series of main 939a83f (Agent A)

Drive power-cycled by the user (device 8 fresh). Stock KERNAL, Software IEC off, `plainboot.py build/breadbin.prg`, one configuration setup for five boots, restored on exit (JiffyDOS KERNAL, Software IEC on). **5 of 5 reached login, 22 s each.** Not run: a whole-disk compare, boot time against the old tree, the Ultimate-side `Drives` class (it is VICE-only: `Vice(...)` in `tests/test_system.py`, already run under JiffyDOS in the container, 6 of 6).

### 2026-11-02, owner-open write: main 939a83f's image onto the physical 1541 (Agent A)

Nibbler copy (`nibcopy.py` with the Keymaster PRG fetched from the Ultimate's SD card over FTP, read-only): "copy complete" after **50 s**; the physical drive renumbered to 9 and back to 8 in software; `LOAD"$",8` lists `"breadbin" prg 59`, `0 blocks free`. One boot of that disk afterwards (`plainboot.py`, stock KERNAL, Software IEC off): **login after 22 s**. Configuration restored by trap (JiffyDOS KERNAL, Software IEC on). Not run: the whole-disk compare (the read-only reader is the next item).

### 2026-11-02, UCI directory commands and READ DIR, measured (Agent A; `tools/hw/uci.py dirs` and `readdir`, Ultimate firmware 1.1.0, Command Interface on)

Answers Q2, Q4 and Q5 of `docs/design/next/uci-v1.md` section 9. All ran under `tools/with-lock -r ultimate`; the groups create and remove only `/Temp/bdir` and `/Temp/bdir/sub` on the Ultimate's RAM disk.

- **Q2, absolute and relative names after CHANGE DIR.** `CHANGE DIR /Temp/bdir` and `CHANGE DIR /Temp` answer `00,OK`; GET PATH then answers `/Temp/bdir/` and `/Temp/`. **FILE STAT by a relative name answers `82,FILE NOT FOUND` in both cases, for a directory that exists (`sub`) and for one that exists after CHANGE DIR (`bdir`).** FILE STAT by absolute name works (`/Temp/bdir/sub`: `00,OK`, 15 bytes, DIR attribute `$10`). So relative FILE STAT is not usable after CHANGE DIR; the module's comment "FILE STAT does not work" is correct, and the design's Q2 reading (relative STAT after an absolute CHANGE DIR) is answered no.
- **Q4, error cases.** `MKDIR` of an existing directory: `FILE EXISTS` (4 ms). `DELETE` of a non-empty directory: **`ACCESS DENIED`** (not `DIRECTORY NOT EMPTY`; the module's rmdir maps its own error text, so this is the DELETE command's answer, not the rmdir path's). `DELETE` of an empty subdirectory and of a directory then empty: `00,OK` (about 53 ms each, the same cost as MKDIR). FILE STAT of a removed directory: `82,FILE NOT FOUND`.
- **Q5, READ DIR and OPEN DIR.** Surprise against the design's "one packet per entry": **OPEN DIR ignores its path argument and lists the current directory** (`OPEN DIR /Temp` with the current directory at `/` returned the root: `SD`, `Flash`, `Temp`; `OPEN DIR /Temp/bdir` with the current directory at `/Temp` returned the `/Temp` listing). **READ DIR returns the whole listing of the current directory in one packet** (14 bytes for the root's three entries, each `attribute $10` plus the name; 85 bytes for `/Temp`), and **every READ DIR returns the same packet** (four calls in a row, and again after a reopen): READ DIR does not advance. The module is written for that: it CHANGE DIRs to the directory, OPEN DIRs with no name, then re-lists on every call and skips the entries an earlier call delivered (`src/mod/uci.s`, `uci_readdir`). So `ls` is consistent with the measurement; the design note's "one packet per entry" is not. Not measured: ABORT in the middle of a listing; a listing longer than one packet.
- Timing: OPEN DIR 2 to 5 ms; READ DIR 2.2 to 8 ms per packet (about 11 KB/s at 85 bytes, a per-command cost, not a bandwidth).

Not run: the module's own `ls` on the Ultimate after these (the bench does not run the module), a directory listing longer than one packet, `DELETE` on a directory that is open.

### 2026-11-02, UCI LOAD REU at the end of a 2 MB REU, Q7 (Agent A; `tools/hw/uci.py write reuend`)

- `LOAD REU` of 32 KB at `$1F8000` (ends exactly at 2 MB): `00,OK`, 32,768 bytes, 6.3 ms.
- `LOAD REU` of 256 bytes at `$1FFF00` (ends at 2 MB): `00,OK`, 256 bytes, 3.6 ms.
- `LOAD REU` of 512 bytes at `$1FFF00` (**runs 256 bytes past 2 MB**): **`00,OK`, 512 bytes reported loaded**, 3.5 ms. No error. The firmware neither refuses the overrun nor reports a short count. Whether the 256 bytes past the end wrap to `$000000` or are dropped is **not measured** (a read-back of the REU's first bytes would settle it).
- Measurement trap, now fixed in the group: a second LOAD on the same open file reads at end of file and loads 0 bytes. Each load in the group reopens the file.

Consequence for a fast path: the caller must bound `REU address + length` itself. Do not rely on the firmware to refuse an overrun.

### 2026-11-02, disksum: first run of the read-only whole-disk compare STALLED before the first sector (Agent A)

Setup: `experiments/io-stall-2026/disksum/disksum.py build/breadbin.d64` on the physical 1541 (device 8, fresh power cycle earlier, image written 2026-11-02): stock KERNAL, Software IEC off, reader loaded at `$C000` and started with `SYS 49152`. Under `tools/with-lock -r ultimate`. Polls (1-byte reads every 30 s): `sectors 0/683`, state `00`, for 150 s; the watch stopped the run at 180 s (no change in the count for 150 s), state reported as stalled, and the configuration was restored by the trap (JiffyDOS KERNAL, Software IEC on). `ERRCH` stayed zero, so **no status byte from the drive came back** for the first `U1:2 0 01 00`, or the reader never got past the command. Not known: whether the code started (not read back), where it stopped. Not retried, per the stop rule.

Host-only tests of the checksum definition, the d64 layout and the comparer: 8 of 8 OK (`python3 -m unittest experiments/io-stall-2026/disksum/test_disksum.py`). The 6502 code is 414 bytes, assembled with ca65, never run before this.

Next, before any second run: read back `$C000` and `$F7/$F8` after a stall (diagnose without retrying), and try one `U1` by hand from BASIC on the same drive, which separates a reader bug from a drive that does not answer channel 15.

### 2026-11-02, disksum reader: four stalls, what was ruled out, what was not (Agent A; read this before repeating)

Reader `experiments/io-stall-2026/disksum/disksum.s` (builds 414 to 467 bytes), run with `disksum.py` on the physical 1541 (device 8), stock KERNAL, Software IEC off. Every run stopped the same way: `state 00`, sector count 0/683, no status byte from the drive, stopped by the 180 s watch, configuration restored.

Stalls: (1) reader 3a04045, polled every 30 s; (2) reader 3a04045, control mode (one read at 180 s); (3) reader 96beb75 (state moved out of zero page), dump at 180 s; (4) reader 597cc3c (no leading zero in the track and sector), watch at 180 s.

Ruled out, with evidence:
- **Code corruption:** the code at `$C000` read back identical to the assembled bytes in all four dumps.
- **Zero-page corruption as the stall cause:** the stock KERNAL serial path writes `$F1`-`$FE` (the table pointer at `$F2/$F3` moved from `$5000` to `$1800` in run 3). Moving the state to RAM (96beb75) fixed that, and the stall stayed.
- **Leading zeros in the command:** the hand test of `U1:2 0 01 00` hung once (the next memory read timed out). The reader's `U1:2 0 1 0` (597cc3c) stalled the same way, so zeros are not the cause.
- **CR at the end of the command:** a hand U1 with no CR returned `00, OK`.
- **Polling during the run:** the control run with one read at 180 s stalled the same way.
- **A wedged drive:** a UI reset (`73 JIFFYDOS 5.0 1541`), then a directory load (`"breadbin" 59 blocks`) and a hand U1 (`u1 status 0 ok 0 0`) all worked on the same physical drive.
- **The bus-9 theory:** the reader opens device 8 in both places.
- **The configuration:** the reader ran under stock KERNAL with Software IEC off (the JiffyDOS readbacks are from after the restore).

Not ruled out: the call order of the reader against BASIC's `PRINT#15`/`INPUT#15` (the reader does `CHKOUT`, `CHROUT` per character, `CLRCHN`, `CHKIN 15`, `CHRIN`; the hand test does the same through BASIC), and any BASIC-set state that a raw KERNAL sequence doesn't set.

Next time: check the hand path first (UI, then a directory load, then a hand U1 with a status read in a program), and read `$C000`, the zero page and the device state before a reader run, not after.

### 2026-11-02, correction to the UCI directory entry above (Agent A, follow-up)

The entry above says "READ DIR returns the whole listing of the current directory in one packet". That is wrong as stated. The bench's `resp` count is the total of **every Data More chunk of one command** (`tools/hw/uci.s`, `finish` loops on `$30` and `rlen` accumulates across chunks). The 14 and 85 bytes are therefore whole responses, built from several chunks; the chunk boundaries were not recorded.

What stands:
- **OPEN DIR ignores its path argument** and lists the current directory (`OPEN DIR /Temp` with the current directory at `/` returned the root). The module changes directory first, so this does not affect it.
- **Each READ DIR call returns the whole listing again** from the first entry (four calls and one reopen gave identical bytes). That matches the module's design: `src/mod/uci.s` `uci_readdir` re-lists on every call and skips the entries an earlier call delivered.
- The design note's "one packet per entry" is **not contradicted** by these measurements. It is still unmeasured, because the chunk boundaries were not logged.

Open for a follow-up: log each chunk's length in `uci.s` for `READ DIR`, to confirm one entry per chunk and to see the end-of-listing status.

### 2026-11-02, READ DIR chunk boundaries (Agent A; `uci.py rdchunks`, bench `uci.s` per-chunk log)

Read only, Ultimate firmware 1.1.0: `CHANGE DIR /Temp`, `OPEN DIR` (no name, the current directory), `READ DIR` once.

- **Total response 208 bytes in 22 chunks.** Chunks 0 to 19 end with status `$30` (Data More); chunk 21 ends with `$20` (Data Last), the end of the listing.
- Lengths: chunk 0 is 13 bytes, chunks 1 to 19 are 9 bytes, chunk 20 is 13, chunk 21 is 11. The lengths vary with the name, which fits one directory entry per chunk. Not checked against the bytes: that each chunk holds exactly one entry, and what the names are.
- A second `READ DIR` on the same open directory returns the same listing again (the earlier finding), so the end of the listing is marked by the Data Last status of the last chunk, not by an empty read.
- The earlier "one packet" wording is withdrawn (see the correction above).

### 2026-11-02, READ DIR: one entry per chunk, confirmed (Agent A; `uci.py rdsink`, bench op 9 keeps every chunk in the sink)

Read only, `/Temp` on the Ultimate (RAM disk): `CHANGE DIR /Temp`, `OPEN DIR` (no name), `READ DIR` once.

- **23 chunks, 217 bytes**; chunks 0 to 21 end with `$30` (Data More), chunk 22 ends with `$20` (Data Last).
- **Each chunk is one entry:** one attribute byte (`$20`, a file) followed by the name, with no terminator. Chunk length is 1 plus the name length (13 for `breadbin.d64`, 9 for `temp0004`).
- **The names equal an independent FTP listing of `/Temp`, in the same order:** `breadbin.d64`, `prog.prg`, `temp0004`, `temp0011`, `temp0013` to `temp0022`, `test.d64`, `test_con.d64`, `uci32k.bin`. Bench entries and FTP entries: 23 and 23, identical (checked by script).
- So the module's design ("one entry per packet, re-list on every call, skip the entries already delivered") matches the bytes on the wire. The earlier "one packet" note is replaced by this one.

Not measured: a directory with a name longer than 12 characters; a listing that spans more than the 16 KB of the sink (the sink wraps).

### 2026-11-02, READ DIR with a name longer than 12 characters (Agent A; `uci.py rdlong`, read only)

`CHANGE DIR /SD`, `OPEN DIR`, `READ DIR` once. 13 chunks, 103 bytes, the last ends with `$20` (Data Last). Each chunk is an attribute byte and the name: **`The Very Second` (15 characters) comes back in full** (chunk 10, attribute `$10` for a directory, 16 bytes). The other names are whole as well (`collections`, 11 characters, and the rest). No truncation to 12 was seen. The name was found read only over FTP, and nothing was created. Not measured: a 16-character name (the DOS limit), which the card does not hold.

### 2026-11-02, UCI ABORT in the middle of a READ DIR (Agent A; `uci.py abortmid`, read only)

Bench op 12 sets how many chunks to read before the bench writes ABORT (`$04` to `$DF1C`): `finish` writes it when the count is reached, and the command ends there.

- `READ DIR` of `/Temp` with ABORT after chunk 1: **one chunk (13 bytes) arrived, then the bench wrote ABORT**. The command ended after the first chunk, so ABORT stops the listing mid-way.
- **The status after the abort is not measured:** the bench returns from `finish` before it reads a status. The `TIMEOUT` mark in the table is the bench's abort marker (result 2), not a timeout.
- **Recovery:** `OPEN DIR` and `READ DIR` on the same directory after the abort work: 26 chunks, 244 bytes, `00,OK`, Data Last at the end. (The listing had 26 entries this time, against 23 in the earlier runs; not investigated.)
- Earlier runs of this group stopped after one operation because of a layout bug in the new op 12 (it read its value from the length byte and did not advance the script pointer). Fixed in the bench.

Not measured: the drive's or UCI's status after an ABORT, and an ABORT on an open file (not asked).

### 2026-11-02, Q4: RENAME onto an existing name (Agent A; `uci.py renameonto`, a scratch directory on the Ultimate's RAM disk, cleaned up)

`/Temp/bqscratch`: created a.txt and b.txt (8 bytes each), `RENAME a.txt` onto `b.txt`, read b.txt, deleted everything, removed the directory (verified over FTP: gone).

- **RENAME onto an existing name answers `FILE EXISTS`.** It does not overwrite.
- **The source survives:** `DELETE a.txt` afterwards answers `00,OK`.
- **The target survives:** b.txt reads back `BBBBBB`.
- Caveat: the READ asked for 8 bytes and returned 6, and `FILE STAT` answered `82,FILE NOT FOUND` for both files (already known to fail on just-written files), so neither the 8-byte content nor the STAT result is trusted. The short read may be the bench's write length, not the firmware; not checked.
- Not measured: disk full (skipped on the owner's instruction).

### 2026-11-02, Q6: write-back of a drive-written image, drive B on bus 10 (Agent A; `tools/hw/writeback_b.py`)

Scratch copy of `build/breadbin.d64` at `/Temp/bqwb/wb.d64`. Drive B: bus set to 10 while disabled, enabled, mounted read/write, machine reset. From BASIC on device 10: `open2,10,2,"#"`, a 15-byte probe ("WRITEBACK-PROBE") into the buffer, `u2:2 0 1 1`.

- **`U2` status `00, OK`** (drive B answered).
- **The probe did not reach the file** within 45 s after the U2, and it was not in the file after the unmount.
- Config restored by the finally block: drive B disabled, bus 9; the readback equals the baseline taken before the run (Kernal JiffyDOS, Software IEC enabled, drive A on bus 9 with `/Temp/breadbin.d64` untouched).
- Scratch file and directory removed (checked over FTP).

This repeats the earlier drive-A result (no write-back observed). The write-back question stays open: the file did not change during or after the unmount, so the emulator's write path to the image is not reached by a block write. Not tried: a drive reset after the U2, a longer wait, the SD card as the image's home.

### 2026-11-02, Q6 variants: a 5-minute wait, and a drive reset after the U2 (Agent A; `writeback_b.py`, one at a time, same scratch setup)

- **5-minute wait after the U2** (`u2:2 0 1 1` status `00, OK`): the probe block was **not** in the image file at 300 s, and not after the unmount.
- **Drive B reset after the U2, before the unmount** (status `00, OK`): the block was **not** in the file after the reset, and not after the unmount.
- Config restored after each run; the readback equals the baseline. Scratch file and directory removed.

Under these conditions (a block write by U2 from BASIC, drive B, a 512-byte image copy on the RAM disk), the drive-written block did not reach the image file, in any of the three variants: 45 s, 300 s, or a drive reset. Q6 is closed as: no write-back of drive-modified images under these conditions. Not tried: an SD-card image (skipped by the facilitator), a different write (a full track, a directory entry), or a different host path.

### 2026-11-03, R8: the hardware list on main 9ccef95 (Agent A)

Build: `make` in a detached worktree at 9ccef95; `build/breadbin.d64` sha256 `743fd1ac9103fb8b`; `make size`: code and data end `$CD96`, **room below `$CF00` 361 bytes** (was 354 at 939a83f: the kernel changed since the last hardware run; BSS and CODEHI end `$FFEB`, room 14).

1. **Physical 1541, the build written onto the disk:** nibbler copy (`nibcopy`), finished in 50 s; `LOAD"$",8` lists `"breadbin"` at 58 blocks. Config restored by trap.
2. **Physical 1541 boot (list item 3, the physical drive as device 8):** `plainboot`, stock KERNAL, Software IEC off: **login after 32 s, one boot**.
3. **Ultimate, `BREADBIN_TARGET=ultimate`, drive A on bus 8 with the physical drive renumbered to 9 in software (no hands):** `Boot.test_02_echo`, `test_13_ctrl_c_blocked_reader`, `test_07_directories`, `test_10_mv_cp`: **4 of 4 OK**; `tests.test_console` (6 tests): **6 of 6 OK**. 274 s. Drive A restored to bus 9, the physical drive back to 8 by reboot (read back: `LOAD"$",8` lists the 58-block disk), drive A's original image remounted read-only (`/Temp/breadbin.d64`); the console tests had left `/Temp/test_con.d64` mounted.
4. **Not run:** `format` (the physical disk is not expendable on this list); the item 3 step "`mount 9 /mnt` of the other drive" (no second drive image); `tests.test_keyboard` on the Ultimate (not in the list for this run); the JiffyDOS-ROM set on hardware; more than one physical boot (one boot proves little; a series is the test if this is gating).
5. **Changed story:** the kernel room changed (354 to 361 bytes below `$CF00`). Not checked against its commit message; the Ultimate tests above cover the boot path only.

Stalls: none. Test harness note: the Ultimate test run needs `tests/` as the working directory, because a `tests` package in the Python site-packages shadows the repo's `tests` directory when run from the repo root.

### 2026-11-03, R13: five-boot series on the physical 1541, tip aadea2f (Agent A)

Build: the kernel and sources at aadea2f are identical to 9ccef95 (sha256 `743fd1ac9103fb8b`, `make size` room below `$CF00` 361). Count and stopping rule were set before boot 1: five boots, each must reach login within plainboot's 170 s; pass 5 of 5; the series stops at the first boot that does not, with no retry. Script: `r13series.sh` (scratch; the same shape as the earlier `physseries.sh`), stock KERNAL, Software IEC off, one configuration setup, restored by trap, read back afterwards (JiffyDOS KERNAL, Software IEC on).

- **Boot 1: login after 32 s. Boot 2: 22 s. Boot 3: 22 s. Boot 4: 22 s. Boot 5: 22 s.** Result: **5 of 5 reached login**; no stall, no retry.
- The root-mount stall mitigation (13 of 13 before the kernel changed, per CLAUDE.md) holds on this build: 5 of 5 here plus the R8 boot (one boot, 32 s).

**Not run (R13 list):** `format` (the list says expendable media only; the Ultimate's emulated drive with a scratch image is the right target, not the physical disk, and needs a second drive configured: not done this turn); the other-drive mount `mount 9 /mnt` (needs a second drive image); `tests.test_keyboard` on the Ultimate (not run this turn). Also not run: the JiffyDOS-ROM set on hardware.

### 2026-11-04, R13b: a prg/root build mismatch gives "exec format error" on mount (Agent A)

Ultimate firmware 1.1.0, JiffyDOS KERNAL. Every run used one drive A (bus 9) image at a time; `/Temp/breadbin.d64` was restored read-only after each run; scratch uploads were deleted and verified gone; the `ultimate` lock was held for each run only.

- **Run 1 (all-zero d64 on drive A):** `mount 9 /mnt` gave "mount: /mnt: no such device or no disk". An all-zero image has no BAM, so this shows nothing about mount. Not a test of the format path.
- **Run 2 (c1541-formatted blank on drive A, prg sha256 `e8932954…`, kernel hash `$6D7E`):** `mount 9 /mnt` gave "mount: /mnt: exec format error". The root disk `/Temp/breadbin.d64` carries `/lib/km/cbm` with hash `$7162`, so the prg and the root modules came from different builds. Which disk was root in this run was not checked (root follows the boot drive `$BA`).
- **Run 3 (matched pair, prg sha256 `07f911f8…` from main `6afb2cb`, the same build's image uploaded as a new name; root forced to drive 9 with `load"*",9,1`; `$00BA` read back as 9):** login as root worked. `mount` listed "drive 9 on / (c64fs)" and "reu on /tmp (c64fs)". `mount 9 /mnt` gave "mount: /mnt: device busy", because drive 9 is the root device. No "exec format error".
- **Reading:** a prg built from a different kernel than the root disk's modules gives "exec format error" on mount (the module hash check in `src/kernel/exec.s`, reached through `sys_mount`, `cbm_ensure` and `mod_load`). Run 3 supports this but does not prove the mismatch was the only cause, since the root disk changed between runs. The earlier root was not established.
- **Not run:** the raw magic read-back at d64 offset 96256 (needs a blank disk on a device other than root); the other-drive mount of a formatted blank (needs a second drive); `format`; `tests.test_keyboard` (H2: no key injection on firmware 1.1.0, so this test cannot run on the Ultimate).
- **Not changed:** the physical 1541 and bus 8 were not touched; no bus number was changed.

**Rule for next time:** check the prg and root hashes before booting (`/lib/km/cbm` bytes 15-16 against `build/khash.inc`, or the hash of the module built beside the prg). A root on the same device as the target gives "device busy" on `mount`, so the other-drive test needs a second device.

### 2026-11-04, R13d: format and magic read-back on drive B (bus 10): FAIL at the magic check (Agent A)

Ultimate firmware 1.1.0, JiffyDOS. Root on drive A (bus 9) with the matched pair (prg sha256 `07f911f8…`, kernel hash `$7162` in both the prg and `/lib/km/cbm`), booted with `load"*",9,1`, `$00BA` read back as 9. Drive B was enabled on bus 10 with a c1541-formatted scratch image (new name, FTP-uploaded, fetched back at 174848 bytes). Bus 10 had no other device. Drive B was disabled again, drive A restored read-only to `/Temp/breadbin.d64`, both uploads deleted and verified gone, lock released after the run.

- **As found:** A enabled, bus 9, JiffyDOS 1541-II ROM, `/Temp/breadbin.d64`. B disabled, bus 9, 1541 ROM, no image.
- **`mount`:** "drive 9 on / (c64fs)", "reu on /tmp (c64fs)"; no drive 10 line.
- **`mount 10 /mnt`:** printed nothing; straight back to the prompt. Neither the "no such device" line nor a cbm dos line.
- **`format 10`:** prompt "erase everything on drive 10? (y/n)", answered y, 240 s wait, prompt back.
- **Magic check:** bytes 96256..96260 of the image fetched after the run: `00 00 00 00 00` (not "C64FS"). The whole file had 171 non-zero bytes. A second fetch after B was removed gave the same zeros at that offset.
- **Not run:** a second `mount 10 /mnt`, `ls /mnt`, `umount /mnt`, the other-drive c64fs mount.
- **Not diagnosed.** Whether the Ultimate mounted the image on drive B at all (the agent set the config but did not record a mount call for B), and why `mount 10` is silent, are open. The next run must check drive B's mounted image in the drive table before `format`, and read the shell's answer to `mount 10` before going further.

R13b is still open: the other-drive mount and the magic read-back are not proven. `format` and `test_keyboard` (H2) are not run.

### 2026-11-04, R13d correction (Agent A)

Retracts one reading in the R13d entry above. "`mount 10 /mnt` printed nothing; neither the 'no such device' line nor a cbm dos line" was wrong: `mount` prints nothing on success (`src/bin/mount.s:42-61`, `src/kernel/cbm.s:204-205`), so the silent line means drive 10 mounted. The run then called `format 10` with drive 10 mounted. `format` refuses a mounted drive with EBUSY and prints (`src/bin/format.s:269-273`, `src/kernel/cbm.s:238-246`), so the "prompt back after 240 s" in that run may have been that refusal, not a format. The last printed line of the format was not recorded, so this is not proven. The all-zero magic is consistent with a refused format. Also: `format 10 cbm` writes no magic (`src/bin/format.s:150-152`); the R13d run used the default `c64fs`.

Rule for the next run: do not run `mount 10` before `format 10`; check drive B's mounted image in the drive table; record the last printed line of the format verbatim.

### 2026-11-04, R13e: format and magic read-back on drive B (bus 10), other-drive mount: PASS (Agent A)

Ultimate firmware 1.1.0, JiffyDOS. Root on drive A (bus 9) with the matched pair (prg sha256 `07f911f8…`, kernel hash `$7162` in the prg and in `/lib/km/cbm`), booted with `load"*",9,1`, `$00BA` read back as 9. Drive B enabled on bus 10 with a c1541-formatted blank (new name, uploaded, fetched back at 174848 bytes, equal). Drive B mounted readwrite on that image. Restored after the run: drive B disabled on bus 9 with no image, drive A on `/Temp/breadbin.d64` read-only, bus 9; both uploads deleted and verified gone; lock released.

- **Format:** `format 10 c64fs`, answered y. Last printed lines: "formatting, this takes a while..." then "done". The prompt came back.
- **Magic:** bytes 96256..96260 of the image are `C64FS` (hex `4336344653`).
- **Other-drive mount:** `mount 10 /mnt` printed nothing (success). `mount` then listed "drive 10 on /mnt (c64fs)". `ls /mnt` printed nothing (empty, as a fresh format). `umount /mnt` printed nothing.
- **Corrects R13d:** the earlier run's format ran with drive 10 already mounted, so it was refused (see the R13d correction entry). This run did not mount drive 10 before format.
- **Not run:** `tests.test_keyboard` on the Ultimate (H2: no key injection on firmware 1.1.0). `format` against a mounted-and-busy drive was not tested on purpose.

R13b's listed items (magic read-back, other-drive mount) are done. Shared-machine notes: the format and mount ran on the Ultimate, not the physical 1541.
### 2026-11-02, correction: the 12 of 12 arithmetic, and what the second reader found (hardware session; read by a second session)

**Error in the entry "the reassembled 1541 with the JiffyDOS ROM".** It says six passes in a row would be "about 18%" likely if the old rate still held. The old pass rate was about 25% (3 stalls in 4 boots), so six passes in a row has probability 0.25^6 = 0.02%, not 18% (0.75^6 is the chance of six *stalls*). The evidence that something changed is therefore strong, for the unfixed kernel as well as for the fixed one (6 of 6 each). What is weak is the attribution: three things changed at once (the ROM chip reseated back to JiffyDOS together with the RF shield, the original cable, the ferrite clamp), so no single factor is named. Open experiment, from the second reader: from the good state undo one factor at a time, 8 boots per arm on the unfixed kernel, the stopping rule fixed in advance: (i) clamp off; (ii) OEM ROM back in; (iii) the other cable back. A returning stall names the factor. Record the time of each boot as well: the login time dropped from 52 s to 22 s between the early series and the tree at 0a4dba1, which was measured with the OEM ROM still fitted, so the drop comes from the kernel or boot path and has not been explained; the pass criterion (login within the time limit) was not affected.

Other points from the same read, not yet acted on: (1) the stock-ROM stress runs (393, 227 and 512 reads, the 14 KB load) may have been started after a reset where the Breadbin runs were DMA-loaded into an undisturbed drive state; how each stock run was started should be recorded, and the stress program DMA-loaded into the same state. (2) The converse test was not run: the stock stress program with Breadbin's interrupt handler installed would separate handler from environment more directly than the swap that was done. (3) Five boots per kernel in the bisect cannot tell 25% from 0 to 50%; "the pre-fork kernel stalls too" is supported, not shown. (4) Silent wrong bytes: a timeout in `bus_acptr` always sets ST bit 1 and `iec_read1` stops and retries, so a *detected* stall cannot return bad data; what remains is a data bit sampled wrongly with no timeout (`bus_acptr` reads DATA once after CLK is released, with no second read), and the end of the block: `iec_read1` reads 256 bytes and tests only ST bit 1, not bit 6 (EOI) on the last byte. Logging bit 6 on byte 256 over a boot series is cheap and would show whether requiring it is safe. Nothing in the driver changed for these.


### 2026-11-06, `mount uci /u` on the real Ultimate: PASS (hardware lane)

Ultimate firmware 1.1.0, JiffyDOS KERNAL. Image: main 2a27321 build (sha256 `bf504d94…`), mounted on the Ultimate's drive A (bus 9, unlinked), booted by hand with `load"*",9,1` and `run`. Ran under `tools/with-lock -r ultimate`, one run at a time; the physical 1541 (bus 8) was not used.

- `mount` before: `drive 9 on / (c64fs)`, `reu on /tmp (c64fs)`.
- `mkdir /u`, then `mount uci /u`: no error. `mount` now lists `uci on /u (uci)`.
- `ls /u`: `SD  Flash  Temp`.
- `umount /u`: no error; `mount` back to the two lines above.

Found on the way: `mount uci /u` without the mount point fails with `mount: /u: mount point does not exist`. The test backend's own boot (`load"*",8,1`) reads drive 8, which on this bench is the physical 1541; with the physical drive on bus 8 and drive A on bus 9 that boot stalled at `run` (no shell in 240 s). Booting from drive A on bus 9 avoids it.

Not run: `tests.test_system` on the Ultimate for the UCI classes; the physical-disk checksum read-back.

### 2026-11-06, physical-disk checksum read-back: STALLED, closed by the owner as-is (hardware lane)

`experiments/io-stall-2026/disksum/disksum.py build/breadbin.d64` (image main 4ec614f, sha256 `bf504d94…`, the image written earlier), physical 1541 on bus 8, under `tools/with-lock -r ultimate`. The reader stopped at sector 0 of 683 with no progress for 180 s; the tool reported `STALLED`, restored the config (JiffyDOS KERNAL, Software IEC on) and exited 1. No sector was compared, so there is no checksum verdict. Not retried.

The owner accepted the write as-is and closed the item: the write exited 0 and the disk lists the PRG, so the disk is not known to be broken. The stall is the known physical root-stall path (see the entries on the root-mount stall above).

### 2026-11-07, physical boot after a full power cycle: no clean run, KNOWN ISSUE (owner-accepted, follow-up backlogged)

Image: main 8cc3e57 build, sha256 `e5eba79c…`, on the scratch disk in drive 8 (bus 8, solo). Config unchanged across the attempts: Ultimate Software IEC off, drive A on bus 9 with no image, JiffyDOS KERNAL active.

Attempts, all after a full machine power cycle unless noted:
- Stock-KERNAL boot, one attempt: stuck at `LOADING`, motor on, activity light solid. Config restored automatically.
- Scratch-disk boot, one attempt: stuck at `LOADING`, same look. Config restored.
- Owner's manual boot: login prompt reached (owner's hands; after a full power cycle).
- Agent boot, same config, no reset beyond the script's: `kernel panic: cannot mount root filesystem` after the kernel banner (the mitigation's retry budget was exhausted).
- Agent boot after the next full power cycle: `LOAD ERROR` shown briefly, then a cleared screen. A new failure mode. Script stopped by the agent (rc 143).

Result: no clean run from the agent's side. The owner's manual boot reached login. Mitigation (bounded `bus_acptr` wait, three `iec_read` tries with UNTALK) is not reliable enough to call solid: the retry budget can be exhausted, and a new `LOAD ERROR` mode has appeared.

Owner decision: accept this state and proceed with a follow-up story for the boot path, backlogged. Not bisected. Not chased further in this session.

## Emulated 1581 (Ultimate drive B, 1581 ROM) and D81 writes

Setup: drive A as device 8 (the physical 1541 renumbered to 9, off the bus), drive B enabled as a 1581 at device 11 (Software IEC disabled), `/lib/km/d81` loaded, a D81 volume from `tools/mkimage.py d81`.

- **Mount the image `readwrite`, not `unlinked`.** With `unlinked` the emulated 1581 stops answering (DATA held low, `$DD00` = `$4F`) at the first command that follows a write once the head has to move to another track, forever; powering drive B off and on frees the bus. Seen from Breadbin as a hang in `io_tx` waiting on the TALK byte of the status read after `U2` (`echo hi > /mnt/x`, `cp`). It is the drive, not the bus code: BASIC reproduces it with no Breadbin running (`U2:2 0 10 17`, then `U1:2 0 1 5`, CR-terminated commands; the same pair on one track does not hang; with `readwrite` it does not hang). Delays before the U2 or the status, EOI or no EOI on the data and the command, and a CR on the command all made no difference to the `unlinked` hang. Do not read this as the `unlinked` mode being safe for 1541 images: it was not tried there.
- With `readwrite` the unmodified kernel writes, reads back and remounts byte-exact: `cp /etc/help /mnt/help` (414 bytes, 25 s), `cat` equals the source before and after `umount`/`mount`, `ls` shows the files.
- The Ultimate 1581 accepts the d81 module's U1/U2 traffic as is (EOI-terminated commands); no kernel change was needed.

## Physical 1541 RAM map with the kernel's `#` channel (2026-11-18)

`tools/hw/drvdump.sh` (read-only, `M-R`, stock-KERNAL host): snapshots of drive RAM `$0000-$07FF` idle, after `OPEN 2,8,2,"#"`, and after `U1:2 0 18 0`, plus the ROM `$C000-$FFFF` (vectors NMI `$FF01`, reset `$EAA0`, IRQ `$FE67`; it carries the stock "BLOCKS FREE." text, no readable "JIFFY" string).

- Buffers `$0300-$06FF` are all zero before use. The `#` channel (secondary 2, channel 0: `$022D` = `$40`, `$A7` = 3) gets **buffer 3, `$0600`**; `U1` fills that page. Opening it also makes the DOS read the BAM into buffer 4 (`$0700`). Buffers 0-2 (`$0300-$05FF`, 768 bytes) were unallocated.
- So the free, reservable drive RAM is buffers 0-2 with `#0`..`#2`, less whatever the drive-side loader takes (`docs/design/fast-io.md`): 256-768 bytes, reached only by `M-W`/`M-R` (a transfer costs the same as a block, saving only the seek). Not worth building without a concrete candidate.

### 2026-11-18, `size/research` at 85b5f17 and ef69485, `main` at 8688a63 (cloud session)

Setup as read from `/v1/drives` after the fact: Drive A = device **9** (emulated 1541, JiffyDOS 1541-II ROM, the test image), Software IEC = 11, JiffyDOS KERNAL; the physical 1541 at 8; the physical 1581 was on the bus as device 10 for the first runs (per the owner).

- First runs, steps 1 and 2: every boot failed before Breadbin ran. The machine's `LOAD"*",8,1` printed `SEARCHING FOR *`, `LOADING`, `?LOAD  ERROR`, with the end pointer still at `$0801`. This happened 3 of 3 times on 85b5f17 and 1 of 1 on `main` 8688a63.
- **Cause: the harness, not the bus.** `BREADBIN_ULTIMATE_BUS` was not set, so `ultimatetest` loaded from device 8. That is the physical 1541 and its floppy, not drive A. These runs first blamed the 1581, wrongly.
  - With the 1581 removed and the machine power-cycled, the same unset variable gave a different failure: a short load ending at `$440C`, the same each time (another file, from the 1541's floppy).
  - The 1581 is therefore not shown to affect booting from drive A. It was never tested with the right bus.
- `size/research` at ef69485, `BREADBIN_ULTIMATE_BUS=9`, 1581 off the bus:
  - Step 1: boots; the end pointer is `$4471` as expected.
  - Step 2: Boot `test_02_echo`, `test_13_ctrl_c_blocked_reader`, `test_07_directories`, `test_10_mv_cp` and `tests.test_console` all pass (11 tests, 319 s).
  - Not run: steps 3 to 5 (step 3 needs the physical 1541 at 8 with the Breadbin image).
- Lesson: read `/v1/drives` before a run, and set `BREADBIN_ULTIMATE_BUS` to drive A's `bus_id`.
- `size/research` merged with `main`, at 241cf0b (main's eject work with MAXPROC 8; `enter` sets `in_kernel` with `inc`). Same setup, 1581 off the bus:
  - **Step 1, first boot: `kernel panic: cannot start /bin/init`.** The load was whole (end pointer as expected); the screen showed the banner, `memory: 155 pages free`, `reu: 128 x 64k` and the panic, and stayed there.
  - The panic does not print the error, so this boot cannot say whether it was a read error, ENOMEM or ENOENT.
  - **Not seen again.** Every later boot of 241cf0b reached login: the 2 boots of step 2, 5 boots interleaved with ef69485 (A A A B A B A, all OK), then 15 interleaved with `main` 0c060a4 (A M A M ..., 30 of 30 OK). That is 22 of 23 for 241cf0b and 15 of 15 for `main`.
  - One failure cannot tell the branch from the background. It stays open; if it recurs, a panic that prints the error code is the next step.
  - Step 2: 11 tests OK, 342 s.
  - The build was put on the owner's disposable floppy with the nibbler (`tools/hw/nibcopy.py`; the directory shows `breadbin`; config restored by `nibsetup.sh down`).
  - Steps 3-5 with `BREADBIN_ULTIMATE_BUS=8` (boot from the physical 1541): boot to login in 51 s, then `echo` and `mount 9 /mnt` (drive A, `ls /mnt/bin`). `format 9 c64fs scratch` ran on drive A (an unlinked copy; `format` refuses 8), then `mkdir`, `cp` and `cat` read back from the new volume.
  - S1 checks: `pwd` after `cd /bin`, and after `cd /etc` with two `sleep &` children alive; `ls ../bin/sleep` from `/etc`; `ps` shows `init`, `sh`, two `sleep` and `ps` by name before and after the format. 9 of 9 OK.

### 2026-11-18, chess and tetris (size pass) at 3485885 plus the two new Boot tests (cloud session)

Setup: C64 Ultimate firmware 1.1.0, drive A = device 9 (JiffyDOS 1541-II ROM), JiffyDOS KERNAL; `BREADBIN_TARGET=ultimate BREADBIN_ULTIMATE_BUS=9`, under the `ultimate` lock. `python3 -m unittest -v tests.test_system.Boot.test_30_chess tests.test_system.Boot.test_31_tetris`: 2 tests OK, 95 s.

- Chess: `e2e4` is accepted, the AI answers `a` with Na6, and the screen is the one the py65 simulator prints (`tools/test_games_sim.py`); `s` saves `/tmp/chess.sav` and it is listed; `q` returns to the shell.
- Tetris: the well and `SCORE: 0` appear; a hard drop (space) stacks a piece; `q` ends the game. Instrumented run: the jiffy clock at `$A0-$A2` ran at 60.1 Hz in the shell (301 jiffies in 5.0 s), and with no keys the pieces fall and stack at the expected pace (cells 5, 19, 25, 29, 40) to GAME OVER after about 55 s.
- Lesson for tests of timed programs: a gated screen read can take 1 to 10 s on hardware, and the game plays on meanwhile, so it may be over when the read returns. Send `q` only to a game still running (`test_31_tetris` does). A failing test must also quit the game (`_leave_game`), or the next test's keys go to it.
- Config: the harness left drive A on `/Temp/test.d64`; remounted `/Temp/breadbin.d64` afterwards (no trap in the harness; `/v1/drives` before and after).
- Not run: the full hardware list, JiffyDOS-ROM VICE runs, `tools/ci/run.sh test-smoke`.

### 2026-11-18: the physical-1541 stall is closed (owner)

Everything above about the root-mount stall, the 1581 series, `bus_acptr` and the throwaway `iec-*` branches is history. The cause was the harness's DMA reads halting the CPU mid-IEC-byte; see `docs/design/io-attack-log.md` ("2026-11-18: closed"). The hardware rule that follows: never read memory over REST while the bus is moving, and use the gate.

## con80 (80-column console module) on the Ultimate, 2026-11-20

Image built with `/etc/con80` (`experiments/con80/hw_boot.py`, `hw_type.py`), drive A on bus 9, eyes-on by the owner. Commit 0dc27bd plus the screen-off change.

- **Boot:** login at 80 columns with a blinking cursor; column 0 legible with a black border and background; no colour or matrix artefacts seen.
- **Mode switch:** before the change, an inverse `@` flickered for about 300-500 ms while `c80_init` built the matrix and cleared the bitmap with the VIC still in text mode. With `$D011` set to `$0B` (screen off) around `c80_init` the transition is a clean blank; confirmed by eye.
- **Scroll (`ls /bin`, full screen):** about 2 s at 1 MHz (visibly slower than 40 columns, the cost of the 4-byte font unpack; acceptable, comparable to period soft-80 software); at 48 MHz (`U64 Specific Settings` / `CPU Speed`, Turbo Registers mode) the owner calls it excellent, milliseconds.
- Config note: the `CPU Speed` values are space-padded (`" 1"`, `"48"`, `"64"`); an unpadded `1` is refused, so a restore trap that uses it silently leaves the speed up.
- Not yet run on hardware: editor, Ctrl-C, unload/reload (needs a boot-time load; a running shell blocks the claim).

### 2026-11-19, `/lib/km/d81` against the physical 1581 (JiffyDOS 6.0 1581, bus 10) (cloud session)

Setup: `main` at 5311612; C64 Ultimate firmware 1.1.0, drive A = device 9 (emulated 1541, JiffyDOS 1541-II ROM) holding the unlinked test boot image, JiffyDOS KERNAL; the physical 1581 at 10 with the owner's sacrificial disk, powered on (the owner's note: a plugged-in 1581 must be switched on or the bus hangs; likely termination; with every physical device on, no quirk seen that was not our own harness mistake). Physical 1541 not on the bus run. Under `tools/with-lock -r ultimate`, `BREADBIN_ULTIMATE_BUS=9`, `tests/d81_hw.py` (new; `--format` for stage 2).

- Stage 1 (read-only on the bus): `mod load /lib/km/d81` loads (`slot 0 (d81): page 162, pages 1`). `mount 10 /mnt` answers `no such device or no disk` both before and after the module, on that disk (no c64fs on it).
- Stage 2 (`--format`): `format 10 c64fs vol` finished (`done`); `mount 10 /mnt` OK; `mkdir /mnt/d`, `cp /etc/help /mnt/d/help`; `wc` 13 75 414 (same as the source); `hexdump` head and tail equal to the source's; `umount`, `mount` again, and the same again: all equal. **9 of 9 checks, 1 run.** This is the first run of the d81 module against a real 1581 and its real DOS (the 2026-11 emulated-1581 run above used the Ultimate's 1581 ROM).
- Not measured: time of the format or the copy, speed, more than one run, a second disk, the JiffyDOS fast path (whether the probe engaged on the 1581 is not recorded), the physical 1541 on the bus at the same time. `format` erased whatever was on that disk.
- After the run drive A holds `/Temp/breadbin.d64` (it was empty before the run; the harness leaves it like this).

## 2026-11-24: fast.km held sector after a disk swap (VICE, not hardware)

Not a hardware finding: the runs are in the container under VICE. Recorded here because the gap is a hardware-facing one (a user swapping floppies in a real 1541).

- Run: `tools/ci/run.sh test-only T="tests.test_fast_swap.FastClose"` on fix/fast-held-swap and on cbd0d88 (each from its own tree's `run.sh`). Both PASS after the revert: a close clears the drive's state and the next read re-installs the drive code. The earlier FAIL and the watchpoint result came from the `ft_inval` version and are superseded. The re-install was already the mechanism on cbd0d88.
- Run: a sweep of block counts 10 to 13 over four candidate starts each, on cbd0d88: umount, swap, mount, list (and swap with no umount). In every layout `z` was listed, so no stale root directory was served. The stale-hit reproduction is NOT produced. The track of the held sector matched the file's track in the runs, but the sector was not identified (`d_k2` held 0x05, which is not a GCR code of any sector), so no layout is shown to hold the root directory's sector.
- Remaining gap, not fixed: a swap with no umount. No close hook fires, so the held sector survives into the next request. The fix is limited to umount.
- Same-ID gap: a disk-ID check (`$0209` at capture, `d_cap`) catches a different disk only when the IDs differ. Most CBM disks share an ID, so a same-ID swap is still missed. Comparing the track 18 ID pair needs a 6-byte header read in `d_cap` (today 5), which changes every capture.
- Serve-time check, not done: validating a hold on every hit needs a header read on the hit, up to a revolution (about 200 ms at 300 rpm). That would cost more than a mode-2 hit saves, so it is not added without measurement.
- Commits: 59ef85f, fe0e102, 07f705e, then the revert of the `ft_inval` flag after the hater review (see its message).

## 2026-11-25: fast.km per-block timing on the Ultimate (fw 1.2.1), JiffyDOS drive A withdrawn

Reported by the firmware session (another Claude session, Ultimate under the `ultimate` lock). Recorded here as the state of the evidence, not as a lane fact.

- **Stock 1541 ROM on drive A, `fast`:** a block cycle (LISTEN ATN-fall to the next) has a steady median of 114 ms, 113 to 115 ms over 22 cycles. Within one cycle, six to seven long `$DD00` bursts (14 to 17 ms each) carry the data, with 1.7 ms gaps; the command and tail take about 9 ms. Consistent with one block per LISTEN.
- **JiffyDOS 1541-II ROM on drive A, `fast`: no per-block figure is established.** The first reading ("about 3 times slower per block", median 347 ms) is **withdrawn**. The offline classification shows each LISTEN-to-LISTEN span has 9 to 45 long bursts, not the 6 to 8 a block needs, so the spans are not one block each. Whether they are fallbacks, multi-block requests or something else is not known. The counters (`ft_ng`, `ft_nf`, drive state) have not been read: the read timed out during a `$DD00` DMA read, and the module's load page was not on screen. Per the closed IEC-stall investigation, counter reads belong between runs with the bus idle.
- **What the trace does show:** on the JiffyDOS ROM the host makes more, shorter `$DD00` accesses per byte (about 42 µs against 66 µs), and bursts average about 16 ms against stock's 14 to 17 ms. Not a per-block result.
- **Config used:** `Drive A Settings / ROM for 1541 mode`, currently `JiffyDOS_1541-II.bin`; stock is `1541.rom`. Changing it resets the drive under a running OS, so Breadbin is rebooted afterwards. The config was restored to the JiffyDOS baseline after the run, and the debug stream was set back to 6510 Only.
- **Hazard noted:** a memory read that times out on `$DD00` during a run is the DMA hazard, not a bus fault to work around. Do not read memory while a transfer is in flight.

**Open:** the counters between runs (ft_nf: fallbacks on the JiffyDOS run, the question that decides whether the slow spans are fallbacks); the drive-side program counter during a burst (whether the JiffyDOS ROM's attention handler runs inside the fast blob's sends); and the VICE result (JiffyDOS drive faster under `fast`) against the hardware result, which is unresolved.

### 2026-11-28, debug stream: lossless; the "every 55th packet" loss was our receiver (fast2 session)

Fw 1.2.1, FPGA 126, core 1.50; `.blocks/hw-stream-probe.py` (`--gaplog`, `--cadence fffe`).

- **What we saw first:** one sequence number missing after every 54 packets, and IRQ intervals ($FFFE reads, 16,420 to 16,425 words) 216 short across each gap. That was read as the emitter dropping the end of each frame, and recorded so here earlier the same day. **Wrong.**
- **The cause:** packets are not all 1,444 bytes. In the 6510 modes the last packet of each PAL frame carries 216 words (an 868-byte datagram; 54 x 360 + 216 = 19,656 = 312 x 63), and `6510 & 1541` sends 353- and 354-word packets too. Our receivers (`tools/debugstream.py`, the probe) dropped every datagram shorter than 1,444 bytes. The "missing" sequence number was the frame's short packet, discarded by us.
- **Fixed and measured:** taking each datagram as (length - 4) / 4 words, 60 s of `6510 w/IEC` at READY gave 165,529 packets, 0 gaps, 985,950 words a second (the PAL cycle rate), and all 3,602 IRQ intervals clean (16,420 to 16,424). 10 s each of `6510 & 1541` (55,188 packets) and `1541 Only` (27,786) also gave 0 gaps.
- **A wrong inference to note:** the receiving NIC's `multicast` counter read below the number of datagrams the socket received, so it is not a datagram count; it cannot place a loss.
- **Consistent with** the 2026-11-24 session's 0 gaps over about 9 M words, whose receiver did not filter on length.
- **The rule:** a receiver takes every datagram, whatever its length; any sequence gap is lost data. `tools/debugstream.py` restarts its quiet window on any gap (`GAP_OK = 0`).

### 2026-11-28, physical 1541: the bump stop is two tracks below the DOS's track 1 (fast2 session)

Physical JiffyDOS 1541 as device 8 (stock bus, 1581 muted), `srv4` under `experiments/gcr/hw4.py`; drive A and VICE for comparison.

- **What failed:** after `srv4`'s recalibration (82 half-steps out against the stop, then the phase of track 1 forced), track 1 read blocks of all zeros with a good checksum, and track 19 found no header of its own. Before the recalibration the same track 1 read the pattern.
- **Where the head was:** `hw4 --raw --seq T@H` seeks the drive's count T and reports the headers it finds. After the recalibration, `3@1` read the patterned track 1 with 0 bad blocks, `21@19` read track 19 clean and `19@17` found track 17's headers: the head sat 4 half-steps (2 tracks) below where the DOS's track 1 is. At the drive's believed tracks 1 and 2 the media carries old headers that say track 1 and 2, with all-zero data: formatting below the DOS's track 1 that the DOS never visits.
- **The drive and the disk are fine.** The DOS slow path (`hw4 --dosread`: `U1` of sectors 0 and n-1 on every track 1 to 35, then the 1/0 block against the pattern) read 71 blocks, all error `00`, 1/0 equal to the pattern, in 29.8 s. No reformat needed.
- **Drive A and VICE** stop exactly at track 1: the same recalibration lands right there.
- **The rule for any code that steps the head:** the mechanical stop is not track 1 on every 1541. Only a header read away from the stop says where the head is. `srv4` now reports the last header's track in its `$FF` record, and the host aims a recalibration at track 9 or higher and learns its offset from a header there (`docs/design/fast2.md`, path step 4, "The stop is not track 1"). With that: physical `--seq 2,19,1r,1,2,19,25,31,1r,19` and `2,17,19,1r,2,17,1,35,1r,2,18`, 0 failures, every recalibration learns an offset of -2; drive A, offset 0, 0 failures.
- **How far it can be (owner, 2026-11-30):** a physical stop can sit as far back as track -2, three tracks below track 1. Aiming at track 9 keeps every such drive in zone 1 (the head lands on 6 at worst), which is why `srv5`'s QUIT parks there: the DOS's reset sets zone 1's density and learns its track from the first header it reads.

### 2026-11-30, physical 1541: the GCR byte latch must be read in the sync, and no byte skipped between reads (fast2 session)

A raw track map (`experiments/gcr/probe5.s`, `hw4.py --probe`) read correctly under VICE but wrong on the physical JiffyDOS 1541.

- **The first byte after a sync.** Without a read of `$1C01` while still in the sync, before `clv`, o0 came back one byte late.
- **Skipped bytes.** With o1 left unread between the reads of o0 and o2, o2 was stale.

With both fixed, 19 of 19 sectors on track 19 mapped with their headers' sector numbers, and every zone mapped. Drive A and VICE showed neither effect. Code that only counts byte-readies (`srv5`'s header-gap count) is not affected. Results: `docs/design/fast2.md`, "R4 measured".

### 2026-12-02, FNX-1591 (JiffyDOS 6.0 1581 ROM, bus 10): Krill's 1581 entry points are stock (fast2 session)

ROM `$8000-$FFFF` read over IEC by `M-R` (`hw4.py --mr 8000-FFFF`, 8 x 128 bytes a script; about 30 s; the dump stays local, never in the repo) and compared with the stock 1581 ROM (318045-02). 1,183 bytes differ, in 12 regions: `$9244` (4), `$A6D1` (20, the ID string: "(C) 1989 JIFFYDOS 6.0 1581"), `$ABC8` (60), `$AC75` (3), `$AC88` (14), `$AF8C` (1), `$C160` (3), `$C5AF` (4), `$D580` (9), `$E000` (1,094), `$FEFF` (1), `$FF97` (4). Every address Krill's loader 1.94 relies on is unchanged: the job vectors at `$FF00`, `STROBE_CONTROLLER` `$FF54`, `RESET_TIMERB` `$CB9F`, the '8' at `$A6E9` that `install.s` detects a 1581 by, and the CMD probes at `$FEA4`/`$FEF0`, so detection takes the 1581 path. Krill's `drivecode1581.s` should run on this drive unchanged; not yet run.

### 2026-12-02, srv81 on the FNX-1591 and on drive B as a 1581 (fast2 session)

`hw4 --srv 81 --put-only`, System Mode NTSC-50: 0 failures and 20.4 ms a block on the FNX-1591 (bus 10, external bus, the physical 1541 attached but powered off: no effect on the bus) and on the Ultimate's drive B as a 1581 (stock ROM, internal bus, a blank D81 and a random one). Tracks 1, 39, 40, 41 and 80, both sides; the DOS answers afterwards. Details in `docs/design/fast2.md`, "srv81 measured".

### 2026-12-02, firmware 1.1.0: request bodies dropped after a System Mode toggle (fast2 session)

After a System Mode change the Ultimate kept answering, but bulk transfers into it failed until a power cycle: every POST upload answered "Cannot open file" (drive A d64s included), and an FTP `STOR` reset the connection and left an empty file. PUTs and FTP deletes still worked. After a `STOR` the FTP server's replies drift by one: use one connection per operation. The `/Temp` RAM disk was full ("DISK IS FULL" on a create). Workaround in `hw4`: `--b-blank` makes the D81 on the firmware's side (`PUT /v1/files/<path>:create_d81`), mounts it by path and deletes it after; it refuses a name that exists. A power cycle cleared the fault.

### 2026-12-02, the FNX-1591's disk and drive B's DOS write (fast2 session)

The disk in the FNX-1591 ("VOL", ID `BB`, format `3D`) lists an empty directory and 0 blocks free: its BAM entries are all zero, so the DOS refuses a write with 67 (`hw4 --jload --jtest`, which scratched nothing it had not written). It was most likely so before these runs: srv81 never writes, and no DOS write reached the disk before the first listing. Not validated or formatted: that is the owner's call. On drive B as a 1581 (a blank D81 the firmware made, after a power cycle, bus Internal), the DOS's write of a 79-block test file (`--jtest 78`, KERNAL `CHROUT` through the rig's script) did not finish in 600 s; the open, a directory `LOAD` and 40 `U1` reads before it were fine. Cause not found.

### 2026-12-02, a 1581 loses what is in its track cache at a reset (fast2 session)

The owner gave us every medium on the hardware side. `N0:FAST2,BB` on the FNX-1591 (bus 10) answered 00 after 96.8 s, yet the next run (each `hw4` run starts with a reset: the DOS's 73) read track 40 all zero: `LOAD "$"` failed (KERNAL code 14; the error channel 74), `V0` answered 73 (DOS MISMATCH). The 1581 keeps the header and BAM it writes in its track cache, marked dirty (`$87` bit 7), and writes them back only when the head leaves the track; a reset drops them. The same `N0` followed by `U1` reads of tracks 1 and 2 (`op_flush` in `hw4`, now after every DOS write it makes) left a readable disk. The disk's earlier all-zero BAM (entry above) is most likely the same loss. Anything that writes a 1581 through its DOS and may reset it (QUIT, a C64 reset, the kernel module) must make the drive leave the track first or run its `TRKWRT` job; srv81 does the latter at session start (fast2.md).

JiffyDOS on the FNX, KERNAL `LOAD` of a 79-block file (timed by CIA2's timers counting cycles; JiffyDOS holds IRQs off, so the jiffy clock stops): 38.8 to 42.8 ms a block, 5.8 to 6.4 KB/s, open and directory search included (fast2.md, srv81).

### 2026-12-08, the resident LOAD hook on the physical 1541: gate passed (hardware session)

C64 Ultimate (firmware 1.2.1), JiffyDOS KERNAL and drive ROM, 1 MHz, PAL timing as the kit read it, drive 8 alone on the bus (`tools/hw/busscan.py`), `tools/hw/loadkit.py run --soak 20`, a 177-block file, screen blanked by the hook.

- `loader/int` 1051c8a: 28 of 28 steps. About 5,220 to 5,350 B/s. Every LOAD uploaded the drive code again, because the kit read the error channel after each one.
- `loader/int` ece0a64 (the same disk image; the kit now skips that read before half the LOADs): 28 of 28, 11 of them on the resident drive side. Fresh 8.60 s (5,225 B/s), repeat 8.25 s (5,450 B/s). The ROM's LOAD of the same file: 18.8 s.
- VICE with the JiffyDOS ROMs runs the same kit about 10 % faster (7.85 s fresh, 7.50 s repeat). Cause not investigated.
- With a second drive answering on the bus, 28 of 28 loads were correct through the KERNAL fallback (about 2,400 B/s).

### 2026-12-08, DTB 1.1 on the physical 1541 with the LOAD hook (hardware session)

Same machine and drive as the entry above (JiffyDOS KERNAL and drive ROM, drive 8 alone). `tools/hw/dtbhw.py` (`loader/int` f0c7292): DTB 1.1 unmodified at its defaults, hook and DTB placed by DMA, the disk formatted by the C64 first, one F3 SAVE and one F5 LOAD per session. SAVE is the ROM's in every run.

| System Mode | LOAD | SAVE (ROM) |
|---|---|---|
| NTSC-50, hook (two sessions) | 8.5 s, 5,289 B/s, 13x | 48.5 s, 927 B/s |
| PAL, hook | 8.5 s, 5,289 B/s, 13x | 48.5 s, 927 B/s |
| NTSC-50, no hook (JiffyDOS) | 11.9 s, 3,778 B/s, 9x | 48.5 s, 927 B/s |

After each LOAD the bytes at `$2000-$9FFF` and `$C000-$CF9B` matched DTB's fill, which had been wiped first (`$A000-$BFFF` is not readable by DMA with BASIC in). The data file was laid out by the JiffyDOS drive's SAVE, so these are not yet comparable with a stock-ROM drive's score.

### 2026-12-09, stock DOS ROM in the physical 1541 (stock and JiffyDOS C64 KERNAL)

The drive's JiffyDOS DOS ROM was swapped back to the stock one (`73 cbm dos v2.6 1541`).

- DTB 1.1, stock KERNAL and stock drive (`tools/hw/dtbhw.py --kernal stock`): hook LOAD 9.0 s, 4,995 B/s (12x), NTSC and PAL, bytes correct; no hook 112.5 s, 400 B/s (DTB's 1x, so the harness agrees with DTB); ROM SAVE about 371 B/s.
- DTB 1.1, JiffyDOS KERNAL and stock drive, freshly formatted disk: hook LOAD 9.1 s, 4,940 B/s; SAVE 340 B/s.
- Load kit, JiffyDOS KERNAL and stock drive (`loadkit.py run --soak 20`, 28 steps): PASS, 0 failed steps. Fast LOAD 8.2-8.8 s (5,100-5,450 B/s) cold, warm and after a ROM LOAD (113 s, 397 B/s); the missing-file step falls back cleanly (reason 6, error 62).
- One unexplained hang: the first run of that kit on this drive hung on step 1 (cold hook LOAD never finished in 1,395 s), and a later attempt failed to install (the ROM's own LOAD of H gave file not found). The disk had been written with the Keymaster nibbler and track 19 repaired with `mcdup.sh`; it had not been read back with the ROM LOAD before the run. After rewriting the same image the same way and checking both files with `stockload.py` (H, and X which takes about 112 s), the short run (8 of 8) and the full run (28 of 28) passed. The emulator run of the same ROM mix passed throughout. Treat it as a bad copy until it repeats; if it does, the thing to learn is why the hook did not fall back.
- `stockload.py` now takes a first-read wait (for stock-speed loads of big files) and no longer compares `$A000-$BFFF`, which reads back as ROM.

### 2026-12-12, renumbering the 1581 clone in software (fast2 session; `tools/hw/renum81.py`)

The 1581 clone (device 10, `73,(C) 1989 JIFFYDOS 6.0 1581`) and the 1541 (8) both on the bus. `OPEN15,10,15` then `PRINT#15,"U0>"+CHR$(12)` moves the 1581: 10 stops answering and 12 answers. The 1541 goes to 9 by the `M-W` of `$0077/$0078` (`$29/$49`) from 2026-11-02. Both swaps worked in one run (8 and 9 answering). The numbers do **not** survive the Ultimate's machine reset or reboot (the restore at the end of a run): the next scan found 8 and 10 again. So a run renumbers after its last reset, from BASIC through the key buffer, not before the hook is loaded by `run_prg`. Do not send `UI` on a renumbered drive: the program hung there (a `UI` resets a 1581 and probably renumbers it back).

### 2026-12-11, where a hooked LOAD's setup goes (fast2 session)

`tools/hw/loadtime.py` (JiffyDOS KERNAL, stock drive, loader/int at 30ae4ef, debug stream, lock held, 0 lost packets). From the keys to the first data block is about 970 ms, the same for any file, and it is the whole of setup: SRCHNG, then `kboot` (M-R, four 32-byte M-Ws of boot.s's 126 bytes, M-E, by the KERNAL's serial calls: 291 ms, 4,381 edges, 23 ATN edges); `pboot`, the stage-one stream by CLK/DATA with no ATN (132 ms, about 320 bytes at 52 us a bit); `hfst`, srv5's fast stage in seven ATN-clocked chunks (about 275 ms with the gaps); the session check `pss` (about 70 ms); then 146 ms to the first block (the drive's seek to 18 and the directory read), and a second directory-track read 210 ms later (block 0 alone). The two long bursts in a DTB timeline (1,700 ms for 291 ms, 2,000 ms for 132 ms) are `kboot` and `pboot`; the bursts after them are the upload, not DTB. Raw: `build/lt_setup_e67b266.json`.

### 2026-12-11, the burst LOAD on the physical 1541 (fast2 session)

Stock DOS ROM, JiffyDOS KERNAL, NTSC-50, drive 8 alone, drive A off. DTB 1.1 (`tools/hw/dtbhw.py`, seven runs): LOAD 8,028 to 8,174 B/s (5.5 to 5.6 s), SAVE 3,079 B/s, 0 bad bytes; the build before it 6,158 B/s. `tools/hw/saverep.py --seed 2` (d7d67d2's loader): four files of 149 blocks saved over the whole disk and loaded back in 5,023, 5,135, 5,332 and 5,766 ms (7,534 to 6,564 B/s, outer tracks to inner), no byte wrong. At b2a20f5, DTB once each: 8,174 B/s (JiffyDOS KERNAL, NTSC-50), 8,028 (PAL), 8,325 (stock KERNAL, NTSC-50). One earlier run stopped after two files on a REST timeout, not the loader. The design: "The burst" in `docs/design/fast2.md`.

### 2026-12-10, the hook's fast SAVE on the physical 1541 (save session)

Same machine and stock DOS ROM, drive 8 alone, drive A off. DTB 1.1 (`tools/hw/dtbhw.py`, six runs, the disk formatted before each, LOAD's bytes compared after): SAVE 3,038 to 3,122 B/s (14.4 to 14.8 s; the ROM's on this drive: 340 B/s with the JiffyDOS KERNAL), LOAD of the same file 5,167 to 5,289 B/s. `tools/hw/saverep.py` twice: four files of 149 blocks each, saved over the whole disk and loaded back, no byte wrong. From the debug stream (`tools/hw/savetime.py`): 56.5 ms a block, 111 to 115 ms where the track changes, OPEN about 1.55 s and CLOSE 1.76 s (the DOS's). The branch and the figures' history: `docs/design/fast2-save-plan.md`. One "66, illegal track or sector" on the first run, after a format; not seen since `dtbhw` checks the format.

### 2026-12-08, the Keymaster nibbler wrote an unreadable track 19 (hardware session)

A loader test image copied with the nibbler (`tools/hw/write-physical.sh`) gave DOS `23, read error` on track 19, on two different disks. Rewriting that one track with `tools/hw/mcdup.sh` (`--base` an image whose track 19 differs) verified all 19 sectors, and the load from it then passed. Cause not investigated. Parked by the owner (backlog in `docs/wip.md`).
