# IO attack: log (append-only)

Rules: dated entries, newest last. A wrong conclusion is retracted in a later entry, never edited away. Every hardware entry carries the commit, the configuration, the trial rows, the denominator and one line per hypothesis. Brief: `io-attack-brief.md`; evidence: `io-evidence.md` (E-n.m); protocol: `io-trial-protocol.md`.

## 2026-11-07: lead's ranking before any run (main e16f3b4)

Nothing run on hardware. The ranking was written before any experiment result was in.

### Two failure classes, not one

The records mix two signatures and I treat them as separate until a trial joins them:

- **Class S (the original stall):** the drive is idle. Motor off, LED steady, CLK held low after 2-6 bits of a byte, free on ATN, resumes from its pointer (E-1.2 #8-12, E-1.3 #33). Since day one, also on the upstream kernel and with the ROM's own ACPTR inside Breadbin, never in 1,600+ block reads under stock KERNAL code started some other way (E-1.3 #20-22). The retry mitigation absorbs it.
- **Class R (new on 2026-11-07):** the drive is busy. `LOADING` hangs with the motor on and the LED solid, and a `LOAD ERROR`, both in the machine's own KERNAL LOAD, before our code runs (E-2.4 a, b, e). The same day both disks "failed" (owner). A busy, spinning drive that never answers looks like a drive that cannot read a sector, not like class S. The root-mount panic (E-2.4 d) could be either class: with no counter we cannot tell retries used up on class S from a read-error status on the U1.

### Ranking

| Rank | Hyp | Class | Why this rank | First test | Expected (my bet) |
|---|---|---|---|---|---|
| 1 | H2 + H1 (media / head / drive wear) | R | Class R matches a drive that cannot read; both disks failed the same day; a week of continuous reads with uncleaned heads; the rate rose over time (owner) | Control disk (H4), cold, then the Breadbin disk's boot file loaded by the KERNAL alone, interleaved (protocol, session 1) | Breadbin disk fails a KERNAL-only load as well; the control disk passes; points at media/heads, not code |
| 2 | H8 (the mitigation hides a rising rate) | S | Cheap, software only, and it turns every later run into data | IOSTAT counters (branch `io/instrument`) | VICE: 0 retries. Hardware: retries > 0 per boot, possibly several |
| 3 | H9 (new): start state | S | The `disksum` reader stalled at sector 0 with stock KERNAL calls (E-2.7) although stock KERNAL code is the "never stalls" control; how the stock stress runs were started is unrecorded (E-6.1 #5). If DMA starts and resets leave the drive or the bus in a different state from a power-on boot, that difference is what Breadbin runs and the control runs did not share | Research: does the Ultimate's reset pulse the IEC RESET line? Then the same stock stress program started by DMA vs by LOAD from BASIC | Unknown; this is the hypothesis I most want to kill or keep |
| 4 | H10 (new): drive frame error | S | The signature (mid-byte, CLK held, ATN frees, resume) looks like a talker that saw DATA low during a bit and parked until ATN. If so, the question becomes who pulls DATA (us, the Ultimate's IEC hardware, a slow line) | VICE: glitch DATA mid-byte and compare the drive's response with the signature; 1541 ROM behavior from public disassemblies | VICE reproduces it; that names the mechanism, not the culprit |
| 5 | H4 (stage a is not ours) | R | Inference from the words on screen (E-2.5); cheap to settle | Same as rank 1 | Control disk passes, so the machine and drive are fine on good media |
| 6 | H7 (power) | R, S | Plausible for an old drive on continuous duty; needs a meter | Rails at the drive under load, cold vs warm | Unknown |
| 7 | H6 (bus loading / config) | S | Tested repeatedly at N 4-8 with no effect (E-1.3 #13, #25-27); weak evidence, never strong | Only after ranks 1-5 | No effect |
| 8 | H3 (build regression) | root-mount only | Class R happens before our kernel runs, so a regression could only explain the root-mount panic, and the bus code is unchanged since 3d81693 (E-5) | Old image (aadea2f) after media is settled | No regression |
| 9 | H5 (layout timing) | root-mount only | The upstream kernel and the ROM's ACPTR stalled too, and class R is outside our code; at most it modulates class S's rate | Static cycle count of every timed path in three builds (running) | No period change, or one cycle far inside the margins: killed |

### What would change the plan

- The control disk fails cold at 2 or more of 12: hardware (drive, machine or bus) is implicated before media; next are head cleaning, a meter and a second drive, ahead of any code work.
- The KERNAL-only load of the Breadbin disk is clean but our root mount fails: class S or a regression in our code. The counters say which.
- Everything is clean cold (0 of 48): H1 is the only one left that predicts that; the next session runs the same set again after hours of warm-up.

### In flight (software, no hardware)

- `io/instrument`: counters for reads, retries, failures and blocks without EOI on byte 256, plus the last stall's track, sector, byte, try and ST. Behind `IOSTAT` (default on); `IOSTAT=0` must be byte-identical to main.
- H5: static cycle tables for aadea2f, 8cc3e57 and HEAD.
- H10: VICE DATA-glitch repro (branch `io/h10-frame-vice`, never to be merged).
- Research: the 1541 talker's frame-error path, EOI on byte 256, read-error behavior in LOAD, and the Ultimate's IEC reset.

## 2026-11-07: H5 killed (static analysis, no run)

Builds aadea2f (last good hardware series), 8cc3e57 (failed 2026-11-07), 55fd668, c64fe3a and HEAD were built in scratch worktrees. Cycles were counted from ca65 listings at final addresses. `iec.s` is byte-identical from aadea2f to HEAD. The `blk.s` changes are in `blk_init` only (a9c1c96, 279558c; checked with `git log`).

- No inner poll loop or bit path has a branch that crosses a page differently between builds. `dly` never crosses a page. Timed reads are all `bit PORT`, so the indexed-read page penalty does not apply.
- Differences are confined to ready-wait exits and timeout paths (±1 cycle), plus +1 cycle per byte on the `iec_read1` loop branch in the new builds. By the analyst's hand sum, the per-byte handshake is 126 cycles in both. Either way, a 1-cycle (1 µs) change sits against windows of 20 µs and more.
- Talker timing is the same in every build: set-up 84 µs, valid 94 µs, between bytes about 114 µs, EOI hold 84 µs. The listener samples DATA in the same `bit` read that sees CLK high, 0 to 11 cycles after the edge.
- The machine KERNAL's LOAD of the boot file uses none of this code.

H5: **killed**. Layout did not change bus timing between the good and the bad series. Not modelled: VIC DMA stalls and NMI, which are the same in every build.

## 2026-11-07: the 1541 talker, read in source (research, no run)

Source: the commented Commodore DOS 1541 source (mist64/cbmsrc, `DOS_1541_05`: sertalk, block, jobssf, idlesf). This is a reading of the source, not a run. Full report in the session scratchpad. Only behavior is cited here, not code.

- **The drive does not abandon a byte while holding CLK low.** Its only mid-byte abort is a frame error: DATA is seen low at the start of a bit. That path *releases* every line and goes idle. My H10 as written (frame error then park with CLK low) **does not match the signature.** Retracted in that form.
- **Bits go out on the drive's own fixed timing, with no per-bit handshake.** After the eighth bit the talker holds CLK low and waits, with no time limit, for the listener's frame acknowledge (DATA pulled low). It tests only ATN while it waits.
- **So the stall signature is: the drive sent all 8 bits, and our receiver counted only 2 to 6 of them.** The receiver then waits for a CLK rise that never comes, while the drive waits for an acknowledge that never comes. UNTALK frees it. The pointer only advances after the acknowledge, so a fresh TALK resends the interrupted byte. Bytes 195 + 61 = 256 in the ATN probe fit that.
- **Prediction (by reading, not run):** the resent byte is mangled (shifted, ones in the top bits). Our retry reissues `U1`, which reloads the sector, so the mitigation does not pass corrupt data.
- **EOI comes with the 256th byte of a `U1` buffer.** So the IOSTAT `io_neoi` count should be 0 on a healthy read.
- **A read error during LOAD is not an endless hang.** The drive makes about 30 attempts, with head offsets and a bump, then reports error 2x, roughly 6 to 15 s with the motor on (time UNVERIFIED). The LED toggles on each retry. A `LOADING` hang that never ends therefore needs more than one bad sector, or something else.
- **The Ultimate's FPGA logic never drives IEC RESET (firmware source read).** Whether the board wires the C64 reset to IEC pin 6 is unknown. Do not assume that a REST reset resets the physical drive.

### New lead hypothesis for class S: H11, the C64 CPU is halted for 2 to 6 bit times

Missing 2 to 6 consecutive CLK pulses, and never exactly 1, cannot be badlines. A badline steals about 40 cycles, and the drive holds each bit at least about 25 µs. It needs the 6510 stopped for roughly 150 to 500 µs in the middle of a byte. Interrupts are off in the bit loop. Our NMI handler is a bare `rti`. What remains is DMA: the Ultimate's REST memory access, REU transfers, or the firmware's own use of the bus. That would explain:

- the stall with both our receive code and the ROM's;
- no stall in stock-KERNAL stress runs, if those ran without host polling;
- the pulse histogram looking normal, because it only histograms pulses that were *seen*.

The pulse-histogram conclusion of 2026-10-31 ("not short pulses") stands. What it cannot rule out is pulses that were never seen.

**Kill test (no drive needed, no disk wear):** a C64 probe program with interrupts off reads a free-running CIA timer in a tight loop and records the longest gap and a histogram of gaps. Run it on the Ultimate:

1. idle;
2. while the host issues REST memory reads at the rates the harnesses use;
3. during REU transfers.

Expected if H11 holds: gaps above 100 µs appear, tied to one of these. Expected if dead: the maximum gap is badline-sized (under about 70 µs) in every condition. Then H11 is killed and class S needs another mechanism.

## 2026-11-07: VICE confirms the drive's side of the stall (branch io/h10-frame-vice, e85124e, 8 VICE boots, stock ROMs)

The experiment-only build `make H10=1` pulls DATA low partway through the 5th block read of the boot, at byte 100, after bit 3. The injection runs in the receive path, so while it runs the C64 is not watching CLK.

| Glitch | Bits the C64 counted | CLK at timeout | Drive CPU | Retry |
|---|---|---|---|---|
| none (control) | – (33 reads, 0 retries) | – | – | – |
| 20 µs | 7 | held low ($DD00 $87) | ack-wait loop $E987-$E9C8 (polls DATA and ATN) | not tried |
| 100 µs | 7 | held low ($87) | same loop | recovered in 1 retry, login |
| 1 ms, at bit 3 | 3 | released ($C7) | not sampled (drive abandoned the byte) | disabled: panic |
| 100 µs, at bit 0 | 0 | released ($C7) | normal DOS code | not tried |

Reading:

- **Short glitches.** When the C64 is busy for about one bit time, it misses one CLK pulse. The drive finishes all 8 bits and parks in the after-the-last-bit acknowledge wait, with CLK held low. That is exactly the hardware signature's drive state, now seen directly in the drive monitor rather than inferred from source. The retry recovers it.
- **Long glitches, or one at the start of a byte.** This is a frame error: the drive releases CLK. It is a different signature, and the hardware never showed it.
- **What this means for hardware.** The hardware's "2 to 6 bits counted" means the C64 missed 2 to 6 pulses while the drive went on clocking. The C64 receiver was either not polling, or not seeing CLK, for several bit times.
- **What it does not show.** Whether ATN frees the drive in VICE, and whether a TALK resends from the pointer, were not tested. Neither was the mangled-byte prediction.

Effect on the hypotheses:

- **H10 (an outside glitch on DATA) is downgraded.** A DATA glitch alone does not make the C64 miss pulses. In this run the C64 missed a bit only because the injection kept it busy.
- **Class S becomes "the receiver misses CLK pulses".** Two candidates remain:
  - **H11:** the CPU is halted (DMA).
  - **H12 (new):** CLK pulses do not reach the C64's CIA. They could be filtered or delayed in the C64 Ultimate's bus logic (`Serial Bus Mode` routing), or lost to the line.

The halt probe separates the two: CPU gaps over 150 cycles in step with the stalls means H11; no gaps means H12.

## 2026-11-10: lead restart; H11 promoted to the lead hypothesis for both classes (reading, no run)

The previous lead session ended with work in flight. State taken over: `io/instrument` 8c7a2c0 (IOSTAT, hater review never returned), `io/haltprobe` (probe uncommitted, unproven), `io/trial-harness` 293ed52 (`--poll-mode none`), `io/h10-frame-vice` (experiment only). The owner's session-1 answers are still open. Restarted: the haltprobe proof in VICE, the IOSTAT hater review with a forced retry (H10 flag on top of IOSTAT), and a retrospective audit of what every recorded hardware series' harness read over DMA during disk transfers.

Why H11 moves up. Three facts already in the evidence point the same way:

- DMA halts the C64 CPU and a 1000-byte read during a transfer has corrupted loads on the emulated drive (E-4.1 #7, E-2.3); the class S signature needs the receiver to miss 2-6 CLK pulses while the drive goes on clocking (2026-11-07 VICE entry). A CPU halt of roughly 150-500 µs mid-byte does exactly that; nothing in our code can.
- The asymmetry "stalls under any Breadbin boot, including with the ROM's own ACPTR, never in 1,600+ stock-KERNAL block reads" (E-1.3 #20, #22) is a difference in how the runs were driven, not in the receive code. Breadbin boots ran under harnesses that read the screen; how the stock runs were driven is what the audit is checking.
- On 2026-11-07 the only attempt with no harness at all, the owner's manual boot, is the only one that reached login (E-2.4 c). The three stage-a failures happened in the machine's KERNAL LOAD (JiffyDOS host, a cycle-timed protocol) while an agent's harness was driving.

If H11 holds, both classes are one cause, the drive and media are not implicated, and the release claim changes: the failure is in our test tooling on the Ultimate, and a user booting by hand never sees it. It is not yet shown: one manual pass is not a rate, and H1/H2 still predict 2026-11-07 as well. What would kill it: the halt probe shows no halt over about 100 cycles for the read sizes the harnesses use; or the audit finds failing series with provably no DMA during the transfer; or the protocol's poll arm (below) fails no more often than the no-poll arm.

Planned protocol amendment, for the owner before session 1: a causal arm. D (DMA boot, root mount by our driver) run in pairs, `--poll-mode none` against a fixed screen read of 1000 bytes every 2 s during the mount, alternating, IOSTAT counters on every row. Predicted under H11: retries or stalls in the poll arm, zero retries in the no-poll arm. The drive is read either way, so the arm costs reads, not writes.

## 2026-11-10: H11 retrospective audit (records only, no run); H11 narrowed

A read-only audit took each recorded hardware series and asked what the harness read over DMA during the disk transfer at that date (scripts at their commits, HN entries). Summary table in the session; the rows that matter:

- **Fits:** 2026-11-06 "stalled at run" ran through the Ultimate test backend, which reads the 1000-byte screen every 0.5 s through LOAD and the mount (`tools/ultimatetest.py`@e7f4613). On the emulated drive: 2 of 14 failures with bench polling, corruption within 3-5 loads under continuous 1000-byte polling, 0 of 7 quiet (HN@14ba949). The 22 s boots of 2026-11-01..03 (about 40, all clean) had no DMA during any transfer: the first read at 20 s already saw login.
- **Contradicts:** the `disksum` control run of 2026-11-02 (one read at 180 s, after the typing) still stalled at sector 0, with no DMA during its transfer. That is reader code, not a boot, and its signature ("no status byte" for the first U1) is not class S's, but it shows the physical drive and bus can wedge without DMA. Also, the Boot and Console runs of 2026-11-02/03 on the emulated drive were 10 of 10 clean under 0.5 s polling.
- **Unknown, and the weak point:** the pre-mitigation class S stalls (about 3 in 4) ran under `plainboot`/`dmaboot`, which read nothing for the first 20 s, then 1000 bytes every 10 s. The stall onset was never timestamped. The stalls sat at the start of the mount (screen ends at the `reu:` line) after about 25-40 block reads, which at the mount's rate may be inside the read-free window. If it was, H11 cannot explain class S.
- **Unknown:** which script drove 2026-11-07 a, b, d and e (`plainboot` cannot show `LOADING`; it loads by DMA). Asked of the owner.

Effect: H11 is **alive for class R and the 2026-11-06 run, doubtful for class S**, and not the single cause the earlier entry today proposed. That entry's "both classes are one cause" is withdrawn as stated. The halt probe still decides whether the 0.5 s screen reads can halt the CPU long enough; the poll arm still decides it causally. New, cheap: every future stall dump records the kernel's uptime (jiffy clock) at the stall, so onset relative to the first DMA is known.

## 2026-11-10: halt probe proven in VICE (io/haltprobe 4e999fe; host test 4 OK, VICE 5 OK; no hardware)

Blanked: 0 stolen cycles in 342,016 loops. Screen on: max 58 stolen (badline). Injected REU halts of 150/256/600/1200 bytes: every transfer in its bucket (max stolen 129/250/594/1194). Limits: about 10% bucket accuracy; a halt inside the probe's slow path or housekeeping is missed; gaps of 65,536 cycles or more alias; VICE's REU is not the Ultimate's DMA. Protocol amendment 1 adds the block-0 reading and the causal poll arm (block 2b).

## 2026-11-10: IOSTAT fixed and reviewed (io/instrument 2a63d2b; VICE only)

First hostile review of 8c7a2c0 blocked on the stall record: `io_lidx` reset at every try (a good retry wiped it) and `io_lwn`/`io_lst` captured after UNTALK. Fixed in 2a63d2b. Forced retry in a scratch merge with `H10=1` (VICE, stock ROMs): nread 33, nretry 1, nfail 0, lidx $64 (the injected byte 100), ltrk 9, lsct 1, ltry 1, lst $02, lwn 1, matching the injection's own bit count. The `io_neoi` increment had to be dropped from that scratch build to fit, so neoi is unproven under a forced retry. Room above BSS 26 bytes (208 on main), below $CF00 445 (unchanged). IOSTAT=0 is byte-identical to main (prg, d64, lbl). make test-host OK, test-smoke 4 OK, test_29 OK. Second review: PASS, low findings only (comment on `lwn` semantics: 0 = ready wait expired, 1-8 = bits left in the bit loop; on the pre-data path `lst`/`lwn` are leftovers and `lidx` $FF marks them unreliable). Full VICE suite on 2a63d2b running (exclusive).

H8: the instrument exists; it is undecided until hardware rows carry counters.

## 2026-11-10: owner's answers; new H13 (configuration after the Ultimate's config reset)

Owner, from memory (soft evidence, dated):
- Cooldown: several days, all hardware (drive, C64 Ultimate, everything). Session 1 is therefore the cold baseline the brief asks for.
- The drive cannot be power-cycled remotely; `machine:reboot` resets the bus, which resets the drive. Trials start from a reboot; the owner power-cycles by hand when asked.
- Media: plenty, blank sacrificial disks too; no observable difference between disks in any use. The 11-07 disks showed no visible failure. A known-good control disk is provided at bring-up.
- 11-07, scripted boots: `LOADING` then a hang (never seen before); `?LOAD ERROR` and an immediate clear to `READY.` (looks like RUN/STOP-RESTORE); a root-mount panic. **Every manual test succeeded**, without cooldown, with soft resets and power cycles. Mid-cooldown, a known-good game booted and ran twice with expected speed, and the Breadbin image in the drive at the time.
- **The rise in failures and the new failure mode coincided with a full configuration reset of the Ultimate and a manual reconfiguration.** The owner aimed for the same configuration; the result is the desired state either way.
- IOSTAT stays on by default; it can come out once stable.

Reading. Two variables changed on or before 11-07 and only one failure condition is known: scripted runs failed, hand runs did not, after a config reset. That points at the harness (H11) or at the configuration (new H13), not at the drive or media (H1, H2), though one manual series is not a rate and H1 is tested by session 1's cold start anyway.

**H13: an IEC- or DMA-relevant Ultimate setting differs from before the reset**, and that setting matters only under the harness's access pattern or only for class R. No full dump exists from before the reset; only scattered items are recorded (Kernal ROM, Software IEC, drive A bus ID, turbo, REU, DMA Load Mimics ID; `Serial Bus Mode` and `Burst Mode Patch` never). Falsifier: a full read-only dump at bring-up (`cfgdump.py`, in progress on `io/trial-harness`), every item that differs from the firmware default listed and each IEC/DMA/timing one judged; if the owner has a saved configuration file from before the reset, diff against it. H13 is killed for an item only by a trial that varies that item; a plausible item becomes an arm in session 2, not session 1.

Note on `?LOAD ERROR` then an immediate clear to `READY.`: the KERNAL does not clear the screen on a load error. A clear to `READY.` is what an NMI (RESTORE) or the BASIC warm start after a BRK does, or a host action (reset with a fast boot, or a key-buffer write). Ask of the 11-07 transcript, if found: what the script did right after it detected the error.

## 2026-11-10: a pre-reset configuration exists (owner)

The owner saved the configuration to the Ultimate's flash before the reset and expects to find that file. The reason for the reset is not remembered; possibly an Ultimate-specific feature had become flaky where it had not been before. Not recorded at the time, and the agents of that period cannot be asked.

Effect: H13 can be tested by a diff rather than by inference: `cfgdump.py fromcfg` (in progress) converts the saved file with the same redaction, then `cfgdump.py diff` against the bring-up dump. The raw file contains network settings: it stays out of the repository and out of any message; only the redacted JSON and the diff are used. A second note for H1: if an Ultimate feature was already getting flaky before the reset, the Ultimate itself (not only the drive) is a candidate for "tired hardware"; the halt probe and the control disk are the first readings of it.

## 2026-11-10: WiFi as a candidate H13 item (owner)

The REST interface in use is Ethernet. During the reset the owner brought up both Ethernet and the WiFi interface; whether WiFi was enabled before the reset is not known (it was configured). A radio that is newly on is a change in the Ultimate's load (power draw, firmware servicing, RF near the bus), so it is a candidate H13 item and, through the supply, an H7 one. Not changed in session 1; recorded at bring-up; an arm in session 2 if the pre-reset file shows it was off. The reason for the reset is unrecorded; the owner will review the earlier agent transcript.

## 2026-11-10: session 1, bring-up and block 0 (io/session1 87d3615; hardware)

Cold start: everything powered off for several days; first power-on 06:33 at 73.2 °F room temperature; owner power-cycled again after browsing the menus; physical drive OFF for block 0. Pre-reset config file: not found on the Ultimate's Flash or SD (search continues off-system; the owner saves each change to flash, so flash most likely holds the post-reset state).

Configuration (cfgdump, read-only; `results/session1/cfg-start.json`; unchanged after block 0). Differs from firmware default: Command Interface on; Kernal JiffyDOS; REU on, **16 MB** (the records say 2 MB, banner `reu: 32 x 64k`: a confirmed post-reset change); drive A bus 9, JiffyDOS 1541-II ROM; SID socket items; LED select; **System Mode NTSC-50** (default PAL; never recorded before); **Turbo Control: C64U Turbo Registers** (records: "turbo off"; with registers enabled `/bin/turbo` can change the speed through $D031). At default: Serial Bus Mode All Connected, Burst Mode Patch Off, Badline Timing Enabled, CPU Speed 1, Fast Reset Disabled, Software IEC drive Disabled, Bus Operation Mode Quiet. WiFi settings were redacted whole (owner: WiFi off).

Block 0, halt probe (`results/session1/block0-haltprobe.txt`), 60 s per arm, drive off:

| Arm | Requests | Stolen >= 66 cycles | Largest gap (raw cycles) |
|---|---|---|---|
| idle | 0 | 0 | 114 (badline) |
| 1 byte every 1 s | 60 | 0 | 114 |
| 1 byte every 0.1 s | 601 | 4 (3 in 66-100, 1 in 401-800) | 734 |
| 1000 bytes every 2 s | 30 | 20 (15 in 801-1600, 5 over 1600) | 2000 |
| REU 256 bytes | 2699 transfers | 2699 in 201-400 (expected) | 349 |

Reading against the pre-registered rule (amendment 1): reads steal 150 cycles or more, so **H11 stays alive**, and it is now measured, not inferred. A 1000-byte REST read halts the C64 for about 1-2 ms almost every time; that is several bit times, enough to make the receiver miss pulses or to cause a frame error. A 1-byte read is usually invisible, but 1 in about 600 stole about 680 cycles. Consequences: every harness that read the screen during a transfer (the Ultimate test backend's 0.5 s screen polling, `plainboot`/`dmaboot` after 20 s) was injecting multi-bit CPU halts; even 1-byte polling is not safe, only rarer. Block 2b's poll arm is expected to fail. This does not explain failures with no DMA during the transfer (the disksum control); class S before mitigation remains open.

## 2026-11-10: owner on System Mode and on what may change

NTSC-50 is not a recent change: it is the only mode in which this PAL configuration displays on the owner's NTSC Y/C monitor (1702), so it has been the mode all along and simply was not recorded. It runs PAL timing (50 Hz, PAL cycle counts) with NTSC colour encoding. Demoted as an H13 candidate: not a change between good and bad periods. Turbo Registers, REU 16 MB and WiFi stay candidates.

Owner's standing permission (2026-11-10): the whole Ultimate configuration, machine state, disk contents and media may be changed for this hunt. Only the Ultimate's internal filesystems are closed to destruction without prior notice (they can be copied off first). Physical-disk writes still get announced before each one.

Dry run (C, control disk "ULTIMA III GOLD", ID MV, `load"*",8`): pass, 29,547 bytes (117 blocks), crc32 d91148a7 as the reference; the owner watched and saw a normal load well inside 120 s and the resets as expected. Deviation from amendment 2: the dry run was C, not K, because the control disk was in; K's typing is watched at the first trial of block 2.

## 2026-11-10: session 1, block 1 (control, cold; hardware)

C x 12, 07:18-07:43, drive powered on 07:09 (9-34 min warm), control disk "ULTIMA III GOLD" (ID MV), `load"*",8` by the JiffyDOS KERNAL, no DMA during a trial (poll mode none). **12 of 12 pass**, every one 29,547 bytes, crc32 d91148a7 (`results/session1/block1.tsv`).

Against the pre-registered table: C did not fail 2 or more of 12, so the cold drive, machine and bus read non-Breadbin media cleanly at this N. Power as stated: a true rate of 25% gives 0 of 12 with 3% probability, the 2026-11-07 rate cannot give it; a rate of 10% or less is not excluded. H1 (cold): no failure seen. H4: the machine's own loader on known-good media is clean. Others: no reading yet.

## 2026-11-10: session 1, block 2 (Breadbin disk; hardware)

K, B, D x 10, 07:46-09:05, drive on 37-115 min, disk "bb-last-agent" (the last disk written in an agent session; K proves it is the 8cc3e57 image: the boot file is byte-identical every time). No DMA during a trial (poll mode none). **30 of 30 pass**: K 10/10 (15,017 bytes identical), B 10/10 (login), D 10/10 (login; IOSTAT kernel `iostat-cache0`, 33 block reads per boot, **0 retries, 0 failures, 0 blocks without EOI**: 330 block reads, 0 retries). `results/session1/block2.tsv`.

Harness note: `io_last` is printed for B although the 8cc3e57 kernel has no IOSTAT labels (value meaningless), and for D it is the BSS start value when no stall occurred; read it only when io_nretry or io_nfail > 0. To fix in session.py before session 2.

Against the pre-registered table: C clean, K clean, B and D clean, and the counters show no retries: "cold hardware is healthy" row. With no DMA during transfers, nothing failed in 42 trials over the first two hours of drive warm-up, and the mitigation never fired in 330 block reads. Per hypothesis: H1 no failure in the first 2 h warm (session 2 runs warm); H2 this disk reads cleanly today (the 11-07 "failed" disk claim is not reproduced); H3 not tested (no old image); H4 settled for today (machine loader clean on both media); H8 the mitigation is not hiding a rate at this N (0/330); H11 untouched by this block (no DMA) and consistent: every failure on record that had DMA during a transfer is absent when there is none. Block 2b (DMA during D) follows.

## 2026-11-10: session 1, block 2b (DMA during the root mount; hardware)

8 pairs D, P, 09:06-09:35, drive on 117-144 min, same disk and kernel as block 2. P = D plus a 1000-byte REST read every 2 s from 3 s (amendment 1). `results/session1/block2b.tsv`.

| Arm | Boots | Pass | Block reads | Retries | Failures | Boots with a retry |
|---|---|---|---|---|---|---|
| D (no DMA) | 8 | 8 | 264 | 0 | 0 | 0 |
| P (1000 B / 2 s) | 8 | 8 | 264 | **60** (5-9 per boot) | 0 | **8** |

With block 2's D trials: no DMA, 0 retries in 594 block reads over 18 boots; DMA, 60 in 264 over 8 boots, every boot. Fisher exact on boots with a retry, 8/8 vs 0/18: p < 1e-6. The arms alternated, so warm-up time cannot explain it. **H11 is causal for the retry event on this hardware**: a REST read that halts the CPU for 1-2 ms during a block transfer makes the read fail and the mitigation redo it. The mitigation absorbed all 60 (0 failures), which is why P passed. The amendment-1 prediction ("P is expected to fail") was wrong in outcome and right in mechanism: the visible failure is gone because the retry exists, not because the halt is harmless.

What this does to the record: every pre-mitigation harness that read the screen during the root mount (Ultimate test backend 0.5 s polling, plainboot/dmaboot after 20 s) was injecting this. It is the leading explanation for the historical "3 boots in 4" and for 11-06. It does **not** yet explain failures with no DMA (the disksum control stalled at sector 0; the 11-07 class R failures in the KERNAL loader). Open.

Lost data: the last-stall record of the P trials was not captured (session.py read two bytes of the iec.s routine `io_last` instead of `io_ltrk..io_lwn`; fixed in 08142d8). So whether the DMA retries carry the class S signature (bits counted 2-6, CLK held) is not shown on hardware yet; the VICE experiment (branch io/h11-vice) asks it, and session 2 can repeat P with the fixed record.

## 2026-11-10: session 1, block 3 (control, warm) and session summary

C x 6, 09:40-09:52, drive on 150-161 min: **6 of 6 pass**, 29,547 bytes, crc32 d91148a7 (same as block 1). Configuration identical at start and end of the session (`cfgdump diff`: 0 items changed).

Session 1 in all: 66 trials, 0 failures without DMA (C 18, K 10, B 10, D 18 with 594 block reads and 0 retries); with DMA during the root mount (P, 1000 B / 2 s) 8 of 8 boots needed retries (60 in 264 reads), all absorbed. Verdicts after session 1: **H11 alive and causal for retries**; H1 no effect in the first 2.7 h powered (not killed: no long warm run yet); H2 not reproduced (the "failed" 11-07 disk reads cleanly); H4 settled for today; H8 0 retries without DMA in 594 reads; H3, H6, H7, H13 untested; H9/H10 subsumed for now by H11 as the mechanism of the stall. Next: session 2 (pre-registered in the protocol): does the old backend's 0.5 s screen polling reproduce the 11-07 failures?

## 2026-11-10: H11 in VICE (branch io/h11-vice, never merged; results/h11-vice.txt there)

A CIA2 NMI (ignores the SEI that bus_acptr holds during the bit loop) starts an N-byte REU fetch, halting the CPU for N cycles plus the handler's own 24-350, every ~1M or ~5M cycles, while the kernel boots and `cksum`s the six largest programs twice (418 block reads per boot). Stock ROMs, PAL, true-drive 1541.

- Control (no NMI) and an acknowledge-only NMI (~24 cycles): 0 retries in 3,344 reads each.
- Threshold: ~75 cycles of halt gives 30 retries per 836 reads, ~150 about 250, from ~225 cycles up it saturates at ~320-330 (about one retry per NMI that lands inside the transfer). The measured 1-2 ms REST halts are 5-10x above the threshold; the rare ~680-cycle halt seen with 1-byte reads is above it too.
- Signature: every recorded stall has ST $02, `io_lwn` 1-8, `lidx` 0-255, `$DD00` = $87 (CLK held low by the talker, DATA released), freed by UNTALK; next try good. **This is the class S signature**, produced on demand by a CPU halt alone.
- Beyond the retry: 2 files with silent wrong bytes (right length, wrong checksum) in 16 boots with long halts and the full handler (none with the lean handler or short halts; too few to say which). 9 of 92 boots with halts hung or panicked, 6 of them in `bus_tksa`'s unbounded wait for the talker to pull CLK after TALK, a wait the mitigation does not bound. None in controls.

Reading: H11 now has a mechanism (VICE) and a causal effect on hardware (session 1 block 2b). Two product defects found that matter whatever the hardware does: (1) `bus_tksa` can wait forever; (2) a halt can corrupt data silently, at least in VICE. Caveats: the NMI handler runs code (real DMA does not), PAL timing, stock ROMs, small N per arm.

## 2026-11-10: session 2, block 1 (K vs J; hardware)

Pre-registered (protocol, "Session 2"): J fails at least 3 of 8, K 0 of 8. Result after 4 pairs (J reached its 4-failure limit and stopped; K continues in later blocks only as D):

| Trial | Arm | Outcome | Detail |
|---|---|---|---|
| 1, 3, 5, 7 | K | pass | 15,017 bytes identical |
| 2 | J | **mismatch** | READY. after 13.4 s, 3,760 bytes differ, first at +11124 |
| 4 | J | **mismatch** | 13,286 bytes differ, first at +1249 |
| 6 | J | **mismatch** | 1 byte differs, at +11137 |
| 8 | J | **mismatch** | 2 bytes differ, first at +6663 |

The machine's own loader (JiffyDOS KERNAL, JiffyDOS drive ROM) under a 1000-byte REST read every 0.5 s finishes the load and prints READY. with corrupted bytes: silent corruption, 4 of 4. No DMA: 4 of 4 clean (14 of 14 in sessions 1-2). The prediction held in rate and was wrong in kind (expected hangs and LOAD ERROR; got silent corruption). JiffyDOS's transfer has no per-bit handshake, so a 1-2 ms CPU halt shifts or drops bits without detection.

Reading for 11-07: every agent boot that day used the backend's 0.5 s full-screen `wait_for` from the typed `load` onward; a corrupted boot file then runs as the kernel. That accounts for the LOADING hangs, the LOAD ERROR then cleared screen, and the root-mount panic, without any hardware fault (inference: the 11-07 boots' memory was never compared). The owner's unpolled manual boot that day passed. **H11 explains class R** (stage a) on this hardware at this N.

## 2026-11-10: disksum stalls were a reader bug (branch io/disksum-vice, merged here)

The no-DMA disksum stalls on hardware ("no status byte for the first U1") are withdrawn as drive evidence. `disksum.s` passed the logical file number to `CHKOUT`/`CHKIN` in A; both take it in X. With junk in X the calls fail, the U1 text goes to the screen and the first `CHRIN` waits on the keyboard. Under VICE (stock KERNAL, true-drive 1541): as written, 3 of 3 runs stall at sector 0 with `$99`=0 and `$9A`=3; with `ldx` at the three sites, 6 of 6 runs read 683 of 683 sectors, every checksum matching (`results/disksum-vice.txt`, `tests/disksum_vice.py`). Not shown: that the hardware runs failed the same way (a different junk X could hit an open channel). The fixed reader on hardware, with no DMA during the read, is a later-session item. Not run: JiffyDOS ROMs, a disk with error sectors, the host-side CAP/STALL logic.

**Session 2 block 1, final (10:15):** K 8 of 8 pass, every byte equal; J 4 of 4 mismatch, then skipped at its limit (4 skips). Prediction (J ≥ 3 of 8, K 0 of 8) met. Configuration at block end equals block start (0 items differ). Final rows and both config dumps are in `results/session2/`.

## 2026-11-10: session 2, block 2 (D vs Q; hardware) — the class S signature caused on demand

| Arm | Boots | Outcome | IOSTAT |
|---|---|---|---|
| D (no polling) | 8 | 8 pass | 33 reads, 0 retries, every boot |
| Q (1000 B every 0.5 s) | 4, then stopped at its limit | 4 root-mount panics in 5-12 s (1 `cannot mount root filesystem`, 3 `cannot start /bin/init`) | 1-6 reads, 2-6 retries, 1-2 fails |

Last-stall record of the four Q panics: `ltry=03` (retries used up), `lst=02` (timeout), `lidx` = $85, $7d, $69, $93 (inside the data), `lwn` = 5, 6, 2, 5 (bits still to come). Tracks 19 and 3.

Against the pre-registration: Q "at least 1 of 8 root-mount panics" and "retries far above P": met (4 of 4; P's retry rate was 60 per 264 reads, Q's is roughly 1 per read). D 0 retries: met. Block 3's question (does the stall record show lidx in the data and lwn 1-8) is already answered here: yes, every time, which is the class S signature of 2026-11-07, produced by REST screen reads alone, on the hardware, with nothing else changed. Configuration at the end equals the start (0 items differ).

Reading: H11 explains both 11-07 classes. Class R (KERNAL load) is silent corruption under polling (block 1), class S (our driver) is a mid-byte CLK timeout that exhausts the retries under polling (block 2). Blocks 3 and 4 continue as planned (block 4, 1-byte polling, decides what harnesses may do).

## 2026-11-10: session 2, block 3 (D vs P; hardware)

D 6 of 6 pass, 33 reads, 0 retries each. P (1000 B every 2 s) 6 of 6 pass with 5-8 retries per boot (session 1 block 2b: 5-9), every one recovered on the first retry (`ltry=01`). Records: `lst=02`, `lidx` $1c-$6a (inside the data), `lwn` 2-6, tracks 10 and 16. Prediction (P retries again; lidx in the data; lwn 1-8 or 0) met; the record matches Q's except that the retries were not used up. Light polling is not safe, only survivable: every P boot hit the failure, the retry absorbed it. Configuration at the end equals the start.

Owner's framing (recorded here because it is the right model): a REST DMA read behaves like a badline at an unpredictable time and of unbounded length. Serial receive code survives badlines because they are short (40-43 cycles) and, for timed loaders, predictable from the raster; a DMA halt is neither, and in VICE stalls begin around 75-225 halted cycles. On the cartridge port, /DMA drives the 6510's RDY and AEC as BA does for the VIC, so "an out-of-order badline" may be literally how it is built; on the Ultimate 64's FPGA, unknown (a question for Gideon).

**Backlog (owner, 2026-11-10):** after the attack concludes and the patch release ships, package the readmem/IEC finding for upstream (GideonZ/1541ultimate) as an issue with a stand-alone repro (session 2 arm J needs no Breadbin). Not a PR: FPGA work we cannot guide or review. Session 3 adds a stock-KERNAL J arm to make the repro general.

## 2026-11-10: VICE silent corruption is real, and it is our retry (io/h11-vice 2ccf90c)

The lean NMI handler also corrupts silently (3 files in 57 lean boots; 0 in 22 full boots this time, 2 in 16 earlier), so the handler is not the cause. A review of the handler found no clobber; it only costs time. Every silent event is a **whole stale block**: the requested block holds the previous block from its offset 1 (for one event, byte 255 is that block's byte 1 again, so the drive's buffer pointer wrapped). The kernel's per-read ring shows the pattern: the first try of the block timed out, and **the retry returned status "00" and 256 bytes of the old buffer**. `iec_read1` checks only the status and the count, so it cannot tell. About 3 in 8,400 retries in the lean arms. A fourth event (full handler) was a read of t/s 35/23, past the end of the disk: probably a pointer block that was stale in the same way.

Consequence: the retry that mitigated the physical-1541 stall can return wrong data with no error, under any condition that makes the first try time out. On hardware without DMA retries are rare (session 1: 0 in 594 reads; session 2 D: 0), so exposure there is low but not zero. The drive-side reason (why the retry's U1 did not replace the buffer, or why the retry read an old buffer) is not known yet; candidates are a truncated U1 (a halt in `iec_out_byte` read as EOI) and a stale status. Next: a drive-CPU trace in VICE of one stale retry, then a kernel fix that makes a retry unable to return a stale block. That fix gates the patch release.

## 2026-11-10: session 2, block 4 (D vs O; hardware) and session summary

D 8 of 8 and O (1 byte of $D6 every 0.1 s) 8 of 8 pass, **0 retries in 264 reads each**. Prediction (O 0-3 retries) met: 1-byte REST reads at 10 per second did not disturb a single block read. Configuration at the end equals session 1's start (0 items differ); the machine is idle and the lock is free.

Session 2 summary: every prediction met. The size of the DMA read decides the harm, not its presence: 1 byte every 0.1 s, nothing; 1000 bytes every 2 s, a retry in every boot; 1000 bytes every 0.5 s, root-mount panics (our driver, class S) and silent corruption (the machine's JiffyDOS load, class R). The old test backend's `wait_for` (1000 bytes every 0.5 s through every boot) produced both 11-07 classes. For harnesses: 1-byte probes are usable during IO at this rate (8 boots; not proven safe at other sizes or rates), screen reads are not. Open for the release: the stale-block retry (VICE; drive-side trace running), the `bus_tksa` bound, and the harness change.

## 2026-11-10: bus_tksa bounded (fix/tksa-bound 018b020; not landed)

`bus_tksa` now gives up after about 2 s (3 x 64K polls, still under SEI) with ST bit 1; `iec_in_begin` treats bit 1 as failure; `bus_tksa` and `iec_ch_open` swapped places so `bus_acptr` stays at $C26F with the same branch page crossings. +29 bytes (445 -> 416 below $CF00). Forced-timeout build in VICE: 18 timeouts, 18 retries, all checksums right; at a higher rate a clean EIO and panic, not a wedged bus. Tests: test-host (one load-sensitive shard test timed out under VICE load, passes alone), test-smoke, Boot/Drives/Persistence/REU/Cache 46 OK. Not run: JiffyDOS, hardware.

Halt injection, 44 boots each: before, 1 hang in `bus_tksa` and 0 mismatches; after, 0 hangs in `bus_tksa` and 5 silent mismatches. A control build (old wait, new layout) also had mismatches. Lead's reading, untested: a hang that becomes a retry is a new chance for the stale-block retry (entry above), so the bound raises the silent-corruption rate until the retry is fixed. **The bound does not land before the stale-retry fix**; both go in together, then the full suite on a frozen tip.

## 2026-11-10: stale block root-caused: cmd_send ignored a lost command byte (io/stale-retry 13dd349)

Drive RAM captured in VICE at a stale event: the U1's last byte (sent with EOI by `bus_unlsn`) never got through, ST bit 0 set. The drive holds "U1:2 0 12 " with no EOI, so it never runs it; its error channel still says "00" from the previous command, and channel 2 still holds the previous block (exhausted, so it wraps to offset 1). `cmd_send` ignored ST and returned success. Not retry-specific: any lost command byte does it; the halts that cause timeouts also cause lost bytes. It hits writes too (a lost byte in a U2 or B-P would have been a silent lost write). Deterministic repro without halt injection: `tests.stale_fault` (sets ST at the `bus_unlsn` breakpoint): before, wrong checksum; after, right. Fix: `cmd_send` returns an error when ST is nonzero after the send; +4 bytes. A failed send now costs two tries (the retry appends to the half command and gets a syntax error), so two lost bytes in one read fail loudly, never a wrong block. Not proven: why the byte is lost (likely the halt hides the drive's EOI acknowledge).

Release branch `fix/io-release` = main + `bus_tksa` bound + this fix: make size 412 bytes below $CF00 (from 445), CODEHI 26; test-host 488 OK; test-smoke OK in container. Next: the 44-boot halt arm on both fixes together (silent events should be 0), hater review, the full suite on the frozen tip, JiffyDOS subset, a hardware run.

## 2026-11-10: hater review of fix/io-release: BLOCK (triage)

The reviewer disassembled the stock 1541 DOS and confirmed that a half command never runs, but it stays in the drive and the next command is appended to it. Findings, all accepted, none rebutted:
1. **Timing layout (high).** The +4 bytes in `cmd_send` moved iec.s; a branch in `bus_acptr`'s per-bit loop now crosses a page (+1 cycle per bit), untested. Fix: restore the layout, plus link-time asserts on the timed branches.
2. **Appended half commands (high, already on main).** If the lost byte leaves no ':', the append can form a valid harmful command: "U2"+"U1:..." writes the failed write's buffer over another block with status 00; "B-P"+"U1:..." serves buffer 2 as the block; "U"+"U1" is U5, which jumps into drive RAM. A lone CR flush would execute the half command (rejected). To evaluate: an over-long line that the DOS rejects without parsing, or a check of the buffer header on every read.
3. **Write data phase ignores ST (high, already on main).** A lost data byte means U2 writes a part-stale block, status 00, and the cache keeps it; cbm_write truncates user files silently.
4. **Evidence (high).** The halt arm has not been run on the final tree, stale_fault is not landed as a regression test, the milestone runs are missing, and the cherry-picked message has wrong size figures.
5. **Retry budget (medium).** A lost command byte costs two of three tries.
6. **Lows:** a timeout is reported as ENODEV; no UNTALK on the non-retry status paths; the bound plus turbo is untested; SEI for about 2 s on a timeout (not a regression).

All go to a fix agent on fix/io-release. The release waits for that, the rerun arm, then the milestone runs. Main's exposure without DMA is low (0 retries in about 1,500 hardware block reads), but findings 2 and 3 are silent-corruption paths on main today.

## 2026-11-10 evening: session 3 (hardware, unattended, 16:2x-17:55)

Plan `plans/session3.plan`, pre-registered in `docs/design/io-trial-protocol.md` ("Session 3") before any trial; harness 9914ed7 after three hater rounds; same kit, disk and drive (warm since 07:09, no power cycle) as session 2. Results in `experiments/io-stall-2026/results/session3/`. The config read back as at the start (Kernal ROM JiffyDOS-C64.bin) after every block.

| Block | Arm | Treatment | Result | Prediction |
|---|---|---|---|---|
| 1 | D | our boot, no polling | 8/8 pass | |
| 1 | Z | D + pause, 1000-byte read, resume every 0.5 s | 4/4 root-mount panic, stopped | met (>= Q's rate) |
| 2 | T | stock KERNAL load, no polling | 8/8 pass, bytes identical | met |
| 2 | S | stock KERNAL load + 1000 B every 0.5 s | 4/4 LOADING hang, stopped | met (>= 1); "fewer than J" refuted: as bad as J |
| 3 | D | as block 1 | 8/8 pass | |
| 3 | G | D + bus-idle gate before each 1000-byte read | 8/8 pass; 42 polls skipped while the boot used the bus, gate opened at the shell (every trial ended at 32.7 s) | met |
| 4 | K | JiffyDOS load, no polling | 8/8 pass, bytes identical | |
| 4 | H | JiffyDOS load + the same gate | 4/4 fail, stopped: 3 ?LOAD ERROR, 1 silent 2-byte mismatch at +5461 | refuted (<= 1 predicted) |

Reading:
- **Pause is not a landing.** `machine:pause` makes the halt longer, not safer. The owner's question is answered: no.
- **The harm is not JiffyDOS-specific.** The stock KERNAL hangs (it loses a bit, then waits for an edge that never comes); JiffyDOS corrupts or errors. Every polled arm against the machine's own load failed 4 of 4. This strengthens the backlogged upstream report: no Breadbin needed, stock ROM.
- **The `$DD00` gate protects our boot but not the machine's load.** Gated reads opened only once per H trial, about 6 s into the load (the JiffyDOS load leaves bus-idle gaps of at least 0.2 s), and that single read broke it. The idle values seen: `$C7` idle; `$87`/`$07` drive talking (CLK low); `$4F` our ATN with DATA held; `$47` DATA held; `$27`/`$1F`/`$3F` our outputs driven.
- **Harness consequence:** `fix/harness-idle` now waits for the machine's load with 1-byte reads only, plus a post-load read-back of the loaded file (in review). The 1-byte rate during the machine's load is not yet measured on hardware: that is the next arm.

## 2026-11-10 night: session 4 (hardware, unattended, 20:46-21:12)

Plan `plans/session4.plan` (`1 KL 8`), pre-registered with its decision rule in `docs/design/io-trial-protocol.md` ("Session 4") before any trial; harness afeede5; same kit, disk and drive as sessions 2 and 3 (warm since 07:09, no power cycle). Results in `experiments/io-stall-2026/results/session4/block1.tsv`. The config read back as at the start (Kernal ROM JiffyDOS-C64.bin) and again after the restore.

| Arm | Treatment | Result |
|---|---|---|
| K | the machine's JiffyDOS load of the 15,017-byte file, no reads | 8/8 pass, bytes identical |
| L | K + a 1-byte readmem of `$D6` every 0.1 s | 4/4 fail, stopped: 3 silent mismatches (5 bytes from +788, 4 from +4598, 3 from +776; the load reported success), then 1 ?LOAD ERROR |

Reading:
- **Even one byte of DMA every 0.1 s corrupts the machine's JiffyDOS load**, mostly silently. JiffyDOS clocks fixed-timing bit pairs after one handshake per byte, so a halt in the middle of a byte loses bits. Breadbin's own driver handshakes every bit and took 264 such reads cleanly (session 2, arm O). The controls were clean, so the block stands.
- **Decision rule triggered** (L had at least 1 failure in 8): the harness makes no DMA at all while the machine's load may run. `fix/harness-idle` 4684f83 waits a fixed quiet period after typing the load command, then makes one ready check, then reads back the loaded file. A hater review blocked it (the gate's read was delayed 0.1 s after the idle samples; an overrun polled into the load); the fixes are in progress.
- **Upstream report:** the repro is now a stock machine's own load and a single-byte REST read, no Breadbin needed (backlogged until after the release).

## 2026-11-11: the Ultimate test backend landed (main f7dc3c6); release branch frozen

`fix/harness-idle` landed after five hater rounds (squashed as 5fb7812). The backend makes no request during the machine's own load, then checks once and reads the loaded file back. After that it reads the screen and writes keys only after three 1-byte `$DD00` samples look idle, and it writes the key buffer without `machine:pause`.

Hardware Boot class (30 tests each, unattended, through the `ultimate` lock, config read back):

| Run | Tree | Result |
|---|---|---|
| hv5-1 | 1b273dc | stopped: machine stuck, bus released (`$C7`) after a gated 1000-byte read between two busy verdicts; that the read caused it is inferred, not proven |
| hv5-2 | 1b273dc | 30/30 |
| hv7-1, hv7-2 | 4032d95 | 30/30 each |
| hv8 | cdeee89 | 29/30: `test_28` (basic) printed nothing; no gate log |

Reading:
- **The gate leaves a race.** A transfer that starts after the gate's last sample is not seen. The gated read follows the idle verdict at once, and splitting it into shorter pieces made things worse (b563d13, reverted). The backend now reports a gated read whose idle verdict came within 1.0 s of a busy sample and was followed within 1.0 s by another busy one as a `gate race`, and a key write in that position as a `key-write candidate`.
- **Race counts.** Replaying the gate logs under the final rule: hv5-1 4, hv5-2 7, hv6-1 6, hv7-1 6, hv7-2 5. These include key-write candidates, and the replay does not split them out. Every log but hv5-1 passed with races present, so a race is a risk, not a failure.
- **Not seen, as listed in the code and `docs/testing.md`:** a transfer starting after a long quiet stretch, one that starts and ends between two verdicts, and a DMA that ends a transfer at once. The 1-byte probes also continue through Breadbin's own transfers: they were harmless to its reads (session 2, arm O), but nobody has measured them during its writes.
- **Open lead (hv8 `test_28`).** It is not attributed to the harness branch and has no gate log. The candidates:
  - the paced `$DD00` probes during a write by the C64 as talker (main has no write retry or counter);
  - basic dying silently;
  - a bad cache read.
  Next: rerun it on the release kernel, which has write retries and the `io_nw*` counters, with write-checking runs (cat back, exit status on mismatch) and the gate log on.

`fix/io-release` round 3 (G–N, tip ba6f7e4):
- Boot flush retries, with a fallback to `i0`.
- All four drives are marked.
- A realistic IecRestart.
- Separate write counters.
- Only a complete 2x status ends the tries.
- LC_ALL in the crossing check.
- The JiffyDOS ROMs are shown in the VICE argv.

The VICE write halt arm on 46f5957, one commit before the 2x-only refinement: 24 boots, 0 failures.

One pre-existing hazard is documented, not fixed: a cut command that still parses ("U1:2 0 19 ") is accepted silently.

Main has been merged into the branch (236a044; the test_29 conflict was resolved to keep both sides). The full suite is running exclusively on that tip, and hater round 4 is in progress.

## 2026-11-18: closed (owner)

The physical-1541 stall is closed. Cause: the test harness. Every REST memory read halts the 6510 (a DMA). The sender (the drive) cannot know the C64 paused, so a halt inside an IEC byte loses clock edges and the transfer overruns into a hang. VICE and the Ultimate's emulated drives are not halted by a DMA call, so they never showed it.

Evidence, all above: the causal arm (block 2b: DMA 60 retries in 264 block reads, 8 of 8 boots; no DMA 0 in 594, 18 boots; Fisher p < 1e-6); the measured 1-2 ms halt per 1000-byte read; session 5 with the gate on an idle bus (0 failures in W 300, B 300, R 50 on a physical JiffyDOS 1541; `io-trial-protocol.md`). The bounded waits, retries and the IO release stay as defence, not as the fix.

Superseded by this entry: the "mitigated, not root-caused" wording (CLAUDE.md, roadmap, why-this-fork, feature-priority, wip) and the "H11 doubtful for class S" and "does not yet explain failures with no DMA" lines above, which were written before the causal arm and the session-5 gate. The older entries stay as history.

Not part of this closure: a "2x" status read from the Ultimate's emulated drive A that ends the tries without a retry (`io-trial-protocol.md`, "Session 5, fresh media"). It is a separate follow-up, not the old stall. New IO failures are new evidence against a passed gate; check the harness's `gate_races` first.
