# Transition plan: loader safe-done, split, backport, to the 0.2 IO gate

Status: the single plan for the transition (opened 2026-12-13). One owner thread keeps it; it supersedes the ordering parts of `plan-0.2.md` (sections 1 and 5.3) where they differ, and leaves that doc's design content (8.1 to 8.8) standing. Base: local `main` at ef8949d, `loader/int` 14 ahead (a0a76ea), `fmt/fast-format` 17 ahead and 23 behind (f82345a).

Inputs: the owner's arrow of time (2026-12-13): finish in-flight work, split, wrap the loader in its own repo, backport `fast` to 0.2, then a 0.3 replan. Studies: `plan-0.2.md` (branch `claude/project-thread-ux5ova`), `repo-split.md` (round 2, uncommitted in the split thread's tree), `1571-sizing.md` (uncommitted in the 1571 thread's tree), `fast2-1581-plan.md` (main).

Out of remit: the 0.2 release path after the IO gate (notes, tag, push), unless it turns out to be needed.

## 1. Phases

| phase | what | owner | ends when |
|---|---|---|---|
| P1 | Finish in-flight loader work to **safe done** | fast2 thread (1581, silencers), 1571 thread (1571 silencer, VICE) | the cut criteria (section 2) hold, or the timebox runs out |
| P2 | **Split**: extract the loader repo, tidy breadbox main | split thread | the split go/no-go (section 3) passes and the extraction is tagged |
| P3 | Loader wrap-up in its own repo (packaging, README, source release, everything P1 left) | loader repo, asynchronous | not tracked here after the hand-off |
| P4 | **Long poles** on the breadbox side (section 4) | a long-poles thread, starting now, VICE only | the gate table (LP0) can be filled with the new path |
| P5 | **Backport** of the `fast` package from a loader tag, the OS IO package | backport thread, after P2 | the **0.2 IO gate** (section 5) is decided |
| P6 | breadbin-next / 0.3 kickoff with a replan | owner | after 0.2 |

P1 and P4 run in parallel. P4 touches only breadbox OS code and VICE, so it does not take the bench or the hook's bytes from P1.

## 2. The cut point: loader "safe done"

The owner's frame: safe done, not done-done. Stable on the 1541, converging on the 1581, SAVE largely untouched. "Safe" is the property the cut tip must have on any bus a user can build; "fast" is only required where it is already met.

The cut tip holds all of:

1. **Never wrong.** Zero bad bytes in every LOAD and SAVE the hook performs or hands off, on every drive type it can meet: 1541, 1581 (FNX-1591), 157x, and anything else (ROM fallback). Evidence: the VICE Hook family green on the cut tip (stock, JiffyDOS, older 1541 DOS ROMs, NTSC), and DTB plus a whole-disk `saverep` on the physical 1541.
2. **Never slower than the ROM.** A fallback costs at most its detection time (the bus probe's 0.1 s, the guard's M-R). Today's 1581 fault breaks this: the hook runs, ends with rst 8 and reloads through the ROM (13.7 s against the ROM's 7.7 s). At the cut, the 1581 path is either fixed or **switched off by the guard** (rst 12, the ROM's LOAD, which is JiffyDOS's 5,838 B/s on the owner's bench).
3. **1541 fast path as landed.** DTB LOAD at least 8,000 B/s and SAVE at least 3,000 B/s on the physical 1541, 0 bad bytes, on the cut tip.
4. **1581 LOAD on only if converged:** at least the ROM's speed (5,838 B/s on the FNX) over 5 consecutive hardware DTB runs with 0 bad bytes and no fallback. The 6,600 floor is the loader repo's target, not the cut's. **1581 SAVE** stays the ROM's unless it reaches 2,000 B/s without a trainwreck; it is the first thing to drop.
5. **Mixed bus honest.** With a second device on the bus the hook either silences it and stays fast, or falls back to the ROM per item 2. Silencing that is proven (VICE `SilMix` and one hardware run on the owner's bench pair) goes in; silencing that is not stays out and becomes the loader repo's **ship blocker** (the owner: loader ship means a second device does not moot it). Order per plan-0.2 D2: the FNX (sil81) first, a second 1541 (sil.s) second, a 157x (sil.s plus the `'7'` probe, VICE only) third.
6. **Gate run on the cut tip:** `make test-host`, the Hook family and Ld* in VICE, the full sharded suite (subagent runner) since the kernel's `fast2.km` and tests ride along, and a hater review on the hook diff since ef8949d with the evidence list. JiffyDOS drive ROM and NTSC clock on hardware (plan-0.2 D4) if the bench allows in the timebox; otherwise written as "not run" into the loader repo's backlog.
7. **Everything landed.** `loader/int` merged to local main; `fmt/fast-format` either merged (its gaps triaged as in plan-0.2 4.3) or carried as a branch into the loader repo; no loader work uncommitted in any tree. Lane branches `loader/a-chain` to `loader/hw-kit` are already merged (0 ahead).

**Timebox:** proposed 2026-12-20 (one week). At the timebox the cut happens with whatever meets items 1, 2, 3 and 7; items 4 and 5 fall back to "off" and their work moves to the loader backlog. Nothing unfinished keeps moving the line.

**Loader backlog at the cut** (seeded, the loader repo owns it after P2): 1581 LOAD floor 6,600; 1581 SAVE; silencers not proven; the screen-on build (option B); the packaging and README story (plan-0.2 8.4, 8.7); the owner DTB acceptance; JiffyDOS drive ROM and NTSC on hardware if not run; the format utility's open gaps; 1571 T1/T2 (deferred, `1571-sizing.md`).

## 3. Split go/no-go

The procedure is `repo-split.md` section 4 (extract, backport, tidy, gate, squash-publish). This thread holds the go.

Go when all hold:

1. The cut (section 2) is declared.
2. No uncommitted or in-flight loader work in any worktree (check `git worktree list` and each tree's status; ask, never clean up).
3. The path list is current. Additions since the study: `experiments/fmt/`, `docs/design/fast-format.md`, `tools/hw/fmthw.py`, `probe81.py`, `romdump.py` (if `fmt/fast-format` lands), `docs/design/fast2-1581-plan.md` (covered by the `fast2` regex), and the loader-only `.blocks/` the study still has to classify. Straddling planning docs (`plan-0.2.md`, `1571-sizing.md`, this file): the loader halves move as a copy into the loader repo's notes; breadbox keeps the OS halves.
4. The extraction's own gate passes: `ldtool.py` byte-identical at the cut tip, the VICE lab tests in the container from the extracted tree, and one hardware LOAD from the extracted tree.
5. The owner has answered R1 to R4 (`repo-split.md` section 5), or accepted the recommendations.

Output: a local loader repo with a **signed cut tag** naming the breadbox commit it came from. The backport vendors from that tag or a later one, so P3 never blocks P5.

## 4. Long poles (breadbox side, start now, VICE only)

The 0.2 IO gate is only a valid decision once the new path has had its levers. These are the long poles, in the order they make the decision valid. None needs the hook, the bench or the split.

| | long pole | why first | output |
|---|---|---|---|
| LP0 | **The gate table**: a repeatable OS IO benchmark: `cp` and `cat` of a fixed file set, a directory walk, a write and read-back; per path (standard IEC, `JIFFY=1`, `fast.km`, `fast2.km`, later the new drivers); per drive (1541, 1581, and a **non-1541/1581 JiffyDOS device**, e.g. VICE's 1571 with a JiffyDOS ROM or the Ultimate's soft IEC); fallback counts printed | without it nobody can say "beats `JIFFY=1`"; it also settles the coordinator's point that `JIFFY=1` speeds up every JiffyDOS device, not only 1541s and 1581s | a test (`make`-able, container), baseline numbers in a doc |
| LP1 | **Drive-led sequential reads** (plan-0.2 8.1 lever 1), prototyped on the 1581 through the existing `fast2.km` (OS-owned, no loader code): on a sequential read, the drive takes the file's remaining blocks of a track as they pass | the biggest payoff by the plan's estimate (from ~0.6 kB/s to 3 to 4 kB/s); if it does not move the table, the gate is decided early | VICE numbers in LP0's table |
| LP2 | **Kernel bus session** design: silence the others, burst, release before any IEC to another drive; its kernel byte cost against `make size` | the OS cannot use a fast 1541 link on a shared bus without it; it fixes what the backport must expect from the loader's silencers | a design note with bytes, no code until the loader's silencer contract settles |
| LP3 | **Metadata off the critical path** and **allocate for speed** (levers 3 and 2): cache inode, bitmap and directory blocks; keep a file's blocks on few tracks in burst order | seconds a command, independent of the wire | VICE numbers in LP0's table |
| LP4 | **Rename** `fast2.km` to `1581.km` (D5, 8.2) | removes the name collision before the split tidies names | do it in the split's tidy commit, not before (avoid churn during P1). **Done 2026-12-16** (after the gate, O2) |

**State (2026-12-13, `io-bench.md` on `claude/project-thread-6nute0`, f6b52ba; VICE, 19 cells, 0 bad reads, 0 retries).** Net read B/s: 1541 std 275 to 287, `JIFFY=1` on a JiffyDOS drive 577, `fast.km` 297 stock / 582 JiffyDOS; 1581 std 339, `fast2.km` 3,227 to 3,441; boot drive std 286 to 301, `JIFFY=1` 603 (JiffyDOS), `fast.km` 796 to 799. What it changes:

- **LP0 done** except 8 cells that need JiffyDOS 1571 and 1581 drive ROMs. The owner supplied them (CI ROM dir, 2026-12-13; never in the repo) and the cells are running. The 1571 JiffyDOS row is the one T3 needs.
- **LP1 done**: the 1581's track cache already makes `fast2.km` drive-led; about 60 ms a batch is left, a resident drive loop (about 3.9 kB/s) does not fit in the drive's free bytes. Not worth it before 0.2.
- **On the 1541, `fast.km` only ties `JIFFY=1`** (582 against 577). The 1541 gate needs the new driver (the backport), not `fast.km`.
- **`fast.km` never serves a second 1541** (its `#` channel gets buffer 3 on drive 9 and it declines): the OS's own "second device moots it" gap.
- **New LP5: the boot drive is the floor under every command, and it is a filesystem cost as much as a wire cost** (owner). The null op (exec of a command that does nothing) costs 9.5 s stock, 3.8 s JiffyDOS, 2.9 s with `fast.km`: path lookups, inode reads and the binary load from the root, before any data moves; a faster drive 9 cannot help. In a 1581 copy through `fast2.km` 15.0 of 19.7 s were 15 block reads from the boot 1541 (the 1581 file took about 3.3 s). `ls -l` on the boot drive does 96 kernel reads on `JIFFY=1` builds against 30 on `JIFFY=0` (drive 9: 29), so the root's access pattern, not the protocol, sets much of the floor. LP5 owns it as a filesystem plus root-device problem: name and inode caching, the REU cache's role on Classic against Expanded, the binary layout; IEC speed is one lever, not the frame. Output: the levers ranked by profile. Any 0.2 IO that leaves the boot drive slow does not show.
- **LP3 is large:** writes take 114 to 360 s for 33 blocks.
- **Safety items** (before the long poles): `Fast2D81.test_power_off_after_write` fails on the bench branch (the file reads back as `x\0`); check it on main and fix. `fast.km`'s probe accepts a 1571 (1541 mode works; a 157x left at 2 MHz is untested): test it in VICE, refuse the 157x if it breaks (least surprise).

Next for the long-poles thread, in order: the two safety items, LP5, LP3, LP2.

The one long pole that is not breadbox-side is the **bus-safe, screen-on 1541 link** (plan-0.2 B1, the PRG's option B). It lives in the loader lab and goes to the loader backlog at the cut; the backport needs it. If the loader repo has not built it by the time LP0 to LP3 are done, the backport builds it from the cut tag.

## 5. The 0.2 IO gate

- **Owner (2026-12-13):** `JIFFY=1` is retired unless the new IO fails to beat it; if it fails, 0.2 ships without new IO. "Existing `fast.km` and `JIFFY=1`" is a valid 0.2 IO, but not the first choice. The goal state of this plan: the loader finishes and ships on its own track, the backport starts as soon as the loader is stable enough to work from (the cut tag), and then the 0.2 IO is decided.
- **"Beat"** is read from LP0's table: the new path at or above `JIFFY=1` on 1541 and 1581 for every row, with 0 fallbacks, in VICE (stock and JiffyDOS ROMs) and on the physical 1541 and the FNX.
- **Other drives:** `JIFFY=1` is the kernel's JiffyDOS byte protocol, so retiring it also slows every other JiffyDOS device on the bus (157x, CMD, SD2IEC with JiffyDOS) to standard IEC. LP0 measures that row. If it regresses, the choice is the owner's: retire anyway, or keep the JiffyDOS byte protocol for non-1541/1581 devices only. Recommendation then, not now.
- This thread surfaces the table and a recommendation; the owner decides.

## 6. Bench and hardware

- Until the cut, the bench (Ultimate, physical 1541, FNX-1591) belongs to P1: the fast2 thread first, the silencer runs second. P4 is VICE only.
- After the cut, the split's one extracted-tree LOAD, then the backport's hardware legs.
- All runs under `tools/with-lock -r ultimate`, config restored by trap.

## 7. Threads and who does what

| thread | now | next |
|---|---|---|
| fast2 triage (1581 plan B) | fix the two 1581 hardware faults (the hook declines at start; rst 8 and a ROM reload at the end) | if fixed and converged (cut item 4): keep; else guard the 1581 off. Then sil81 into the hook (cut item 5) |
| repo split study | round 2 done (`repo-split.md`, not yet committed) | commit the study; update the path list (section 3 item 3); wait for the go |
| 1571 study | sizing done (`1571-sizing.md`, not yet committed) | commit it; add the 1571 ROM to `tools/setup-vice-roms.sh`; S1 (a 157x as device 8 gives rst 12 and a byte-exact ROM LOAD) as a cut item 1 test; `SilMix` with a 1571 as drive 9 (lab only, no hook bytes) |
| long poles (to start) | LP0 | LP1, LP3, LP2 |
| backport (later) | | after the split, from the cut tag |

## 8. Decisions for the owner

| | question | recommendation |
|---|---|---|
| T1 | Cut timebox | **Accepted (owner, 2026-12-13)** as an outer limit: 2026-12-20; at the timebox, cut with items 1, 2, 3, 7 and turn off what is not converged. Plan to come in well ahead: take the first obvious cut point. A backport delay is cheaper than a long block on the split; 0.2 likely depends on later loader work unless early backport perf or the long poles say otherwise, and the first days of backport decide defer vs. hand to breadbin-next |
| T2 | Split calls R1 to R4 (`repo-split.md` 5) | **R1 answered (owner, 2026-12-13): no scrub, no force-push.** `loader-poc` stays in public history; the forward tree drops it in an early tidy commit among the 0.2 work (nothing post-split uses it: only two doc pointers, `fast-io.md` 320 and `fast2-triage-2026-12-06.md` 34, which the same commit repoints at the history). R2 to R4: **accepted (owner, 2026-12-13)** as the study recommends. Study's recommendations: leave `loader-poc` public, move loader hardware notes with a pointer, prune the 18 old mirror branches at 0.2, vendor by plain copy with a provenance header |
| T3 | `JIFFY=1` for non-1541/1581 drives | decide when LP0 has numbers |

## Next actions (kept current; a dropped session resumes here)

Owner, 2026-12-15: start the split now; the Dec 20 rule decides what goes in; self-unblock.

1. **Done 2026-12-15: the cut.** Triage landed `loader/int` (685ef7e) with the 1581 guarded off (rst 12); fault 2 continues in the loader repo.
2. **Done: extraction** to the local loader repo `breadbox-loader` (working name; next to the primary clone): 334 history commits, trailers stripped, plus README/LICENSE/Makefile, hardware notes, packaging notes. Audit clean.
3. **Done: main tidy** landed b6c4593 (90 loader files out; `fast2.md` stays for `fast2.km`).
4. **Open: the hardware LOAD** from the loader repo: 1541 DTB, LOAD >= 8,000 and SAVE >= 3,000 B/s. Needs the owner to put the 1541 back as device 8. One run closes this gate and triage's open hardware item.
5. Then: signed loader tag; backport sizing read; the backport from the tag (and LP4, `fast2.km` -> `1581.km`); one more privacy pass before any push.

## 9. Log

- 2026-12-13: plan opened; threads briefed.
- 2026-12-16: **history rewrite of the unpushed main** (owner's go): the 460 commits after the last pushed `origin/main` were replayed with the `Co-Authored-By: Claude ...` lines dropped (107 messages) and hashes cited in messages remapped; every tree, author, committer and date is the same, every commit re-signed with the public key. Old tip 9ac4a77, new tip a7abc92, same tree (0d0a7f4). The old-to-new map is `docs/history-map-2026-12-16.tsv`; docs citing old hashes were swept in the commit that adds it. The old main stays as `backup/main-pre-strip` until the owner signs off. A branch forked from the old main is rebased before it lands: `old=$(git merge-base B backup/main-pre-strip); new=$(awk -v o=$old '$1==o{print $2}' docs/history-map-2026-12-16.tsv); git rebase --onto $new $old B`. Blocks: `strip-trailers`, `hash-sweep`.
- 2026-12-13: owner accepted T1 (Dec 20 as outer limit; take an earlier obvious cut).
- 2026-12-13: owner's reasoning for T1: the backport blocks only the release path, not 0.2 work. The cut opens safe parallel tracks; the loader then runs at its own pace, the backport becomes one go/no-go among the release run-up, and the cut gives enough data to size the backport investment (if any). After the split the loader is a soft dependency to watch; otherwise 0.2 stays on the IO gate glide path.
- 2026-12-13: owner answered R1: `loader-poc` rides along in history, deleted from the tree by an early 0.2 tidy commit; no force-push.
- 2026-12-14: 1571 silencer landed on main (6dabaf8). Long poles, on `claude/project-thread-6nute0`, not yet on main: power-off-after-write fixed (write order data before metadata, free before reuse; 592b883, 0e05be1; std path too, so a pre-existing data-loss bug); LP5 profiled (cabee5d: the floor is block reads only, CPU <0.1 s; levers ranked: `fast.km` early in boot, metadata kept across commands, REU cache already covers Expanded); LP3 green (d520943: data evicted before metadata; cp 33 blocks + sync 119 -> 71 s on 1541/JiffyDOS, 128 -> 66 s on 1581/fast2; suite 181/181); LP2 design note (69bdb5c, no code, open questions for the loader's silencer contract). Write-back timer: owner left the interval to the bench thread. fast2: first-block checksum mismatch on the 1581 being dumped on hardware; 1581 still below the JiffyDOS baseline.
- 2026-12-14 (late): fast2 fault 1 (hook declines, rst 11) fixed by bus-probe retries 8 -> 80 (engaged 3/3). Fault 2: all 177 blocks fail the XOR; IEC capture shows the unhandshaked burst fails on the FNX clone while the handshaked send (4.4-4.6 kB/s) works; next a slower pitch. If not fixed by the timebox the 1581 path is guarded off (rst 12). Long poles: write-back age 2 s -> about 8.5 s (1c8117a, owner left the interval to the thread; cp 33 + sync 71 -> 62 s); full suite not yet run on it, so the long-pole branch is not landed.
- 2026-12-15: owner: this thread owns the 1571 work and the IO long-pole benchmarks as well as the split. At the safe-done cut into the split, the fast2 triage thread becomes de facto loader owner until loader ship. A 0.2 release owner starts on this thread's go-ahead (given 2026-12-15) and runs the remaining 0.2 feature and release prep; the IO gate mates to it without blocking it. Boundaries for the release owner until the split: no edits to the loader paths in the split list, no tags or pushes without the owner, the release-notes IO section stays a placeholder until the gate.
- 2026-12-15: split prep on the owner's go. `git-filter-repo` 2.47.0 (`--version` a40bce548d2c) pinned in a virtualenv. Blocks: `split-loader` (the graft and filter of `repo-split.md` 3, tags dropped so upstream history cannot ride along) and `hist-audit` (identities, model ids in messages, leak patterns over every blob). Dry run at main 65d85c3, `loader/int` a6fc32e, `fmt/fast-format` f82345a: 332 commits (27 merges), one root, two runs identical (root 22fde221a45b); `ldtool.py --blocks 20` and `--hook` byte-identical to the originals at both tips; `tools.test_gcr` and `test_gcr_drive` 14 OK; every loader commit present (diff of author dates and subjects: only the start's own commits fold into the root; messages differ only by rewritten commit ids). Audit: one identity (the public facet), no blob hits, **51 commit messages carry a `Co-Authored-By: Claude ...` trailer** (owner call before any tag). Squash dry run on main 65d85c3: 88 loader files out, `make BUILDREV=fixed000` image byte-identical to main's, `make test-host` 1,049 run, 1 failure (the expected `docs/wip.md` -> `docs/dtb.md` drift the tidy commit fixes). Not run: VICE lab tests or hardware in the extracted repo (the extraction's gate at the cut). The owner's leak patterns were missing from this worktree's gitignored `.blocks/leak-scan.patterns`, so earlier leak-scan runs here were generic only; now restored locally, the branch scans clean.
- 2026-12-13: fast2 thread accepted (1581 faults being captured). Split study committed (eabf759, `claude/project-thread-4zpeay`), path list updated, extraction dry run to be redone at the cut tip. 1571 row done (c9ca403: 1571 ROM in the VICE setup, `sil.s` clock handling, Sil71, SilMix71, Hook S1 green in VICE); to land on main before the cut. LP0 and LP1 done (above).
- 2026-12-15: the cut. Triage landed `loader/int` as 685ef7e (1581 guarded off, 11 Hook81 checks skipped, fault 2 open) and cleared the cut. Extraction (`split-loader --strip_trailers --sign`; the root signature does not survive filter-repo, so the tag carries the signature): 334 commits, 28 merges, one root (22fde221a45b, as in the dry run). `hist-audit` is clean with the owner's patterns. Gate: the `ldtool` images are byte-identical to main a3e8bd9's (LD, hook, `--test`, `--h81`, `--no-res`); `make test-host` 41 OK; VICE Hook, HookRes, HookNtsc, Ld and LdNtsc 43 OK. The VICE lab classes that boot breadbox (`Lab`, `Srv5`) need a breadbox image and were not run. The tidy landed b6c4593 (test-host 1,049 OK, smoke 4 OK, image byte-identical). Not run: the full suite, the hardware LOAD (waits on the 1541 as device 8).
