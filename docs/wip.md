# Work in progress

Open items and standing rules only. Read `CLAUDE.md` first (build, tests, standing decisions), then `docs/process.md` and `docs/roadmap.md` (direction and stories). Sizes: `make size` and `docs/size-ledger.tsv`. Hardware facts: `docs/hardware-notes.md`.

Trimmed 2026-11-23. The earlier text (the lanes and roster, the 2026-10/11 session state blocks, the sprint branch table, the hater-review requests, the first-milestone gaps, the 2026-11-06 retro) is in git: `git show cbd0d88:docs/wip.md`. Agent management is manual: there is no roster, lane board or facilitator, and the `fleet-store` branch is history.

## 0.2 release (2026-12-16)

Release notes: `docs/release-0.2.md` (second draft, awaiting the owner's review). Evidence, run sheet and owner calls: `docs/design/release-0.2-record.md`. All hardware rows are run or accepted as not run (owner, 2026-12-16). Open: the owner's approval of the notes, landing, then the go/no-go, signed tag and push. Only fixes and usability changes before the tag. Nothing is tagged or pushed.

## Rules of the road

- Local `main` in the primary clone is the shared truth. Origin is a mirror; a push waits for the owner's go (`docs/process.md`, "Origin"; decided: push at the first numbered release).
- Each session works in its own worktree. Land on local `main` under the land lock (`tools/with-lock -r land -- ...`), and say what was run and not run in the commit message.
- A commit records state, not success: red is fine when it is what you are working on.
- Emulator runs go through `tools/ci/run.sh`; timing runs take every slot with `BREADBIN_CI_EXCLUSIVE=1`. Since 2026-11-23 the vice pool is 12 slots and a work unit takes at most six (`docs/process.md`). Hardware runs take `tools/with-lock -r ultimate -- ...`, announce the write first, restore the configuration by trap, and read it back.
- Owner decisions still in force from the 2026-11-06 retro: the size ledger gets one row per landing; `make` is the `test-host` backstop (`test-host` builds first); NBUF is a build-constant experiment, a perf study a nice-to-have; footprint Level 1 approved, Level 2 on the table, Level 3 deferred to a corner.

## Open items

- **The KERNAL fast loader** (LOAD and SAVE hook, its lab, DTB) moved to its own repo at the split (2026-12-15; `docs/design/transition-0.2.md`). Here only its backport into `fast` is tracked.

- **Backlog (owner, 2026-11-26): naming and branding strategy.** Working rule, not final: **breadbox** is this project (the published repo and this body of work); **breadbin** is the upstream it is a variant of. Applied in README and CLAUDE.md; file and command names keep `breadbin` until renamed. Open: whether `breadbox` becomes the product name, the clone URL (`sandmanbuzz/breadbin.git`), and whether to say "ecosystem" at all. Other docs have not been swept.
- **con80 glyphs (owner 2026-11-23).** Done: `{ | } ~` (glyphs `$65-$68`, 2026-11-24), `@` (glyph `$00` was blank; drawn 2026-11-24). Still open, see `docs/design/glyph-survey.md`: the backtick (no glyph; needs an 8th page or 6 bytes of driver code saved), and typing `{ } ~` and the backtick from the keyboard (no key on the C64 layout; a chord is the owner's decision). The new shapes are hand-drawn and need an eyes-on check.
- **Story: `test_tab_no_match_does_not_fire` (keyboard test; owner-promoted from known issue, 2026-11-07).** Green in the full sharded stock-ROM suite at 421930a (2026-11-24, 175 of 175, keyboard shard 33 of 33), so a harness fix (`2c42747`) made it pass; the lost RETURN is still not root-caused (`docs/testing.md`, "Known issues"). Done when the cause is named and its positive control shows Return ran; until then watch for recurrence.
- **Backlog (owner, 2026-11-24): is `--exclusive` needed for timing validity?** A timing run takes the whole vice pool on the assumption that a neighbour VICE run skews its figures; the owner suspects the runner has spare capacity and it does not. Measure it: one timing-sensitive test (`Boot.test_26_error_messages_from_the_file`) ten times alone, then ten times beside 5 and beside 11 other VICE runs of the same test, all plain slots; compare spread and mean of the emulated-time figures. Done when a three-case table is in `docs/ci.md` with a verdict on whether exclusive is needed, where the figure starts to move, and the default for quoted timings. Until then an exclusive run is by exception: say why in its commit.
- **Backlog: trim `tools/claude-quota` to the ad hoc `now` / `raw` query** (owner, 2026-11-23). The poller, units, installer and strategy doc are removed; the `poll`, `status`, `history`, `mark` subcommands, the history DB and their tests in `tools/test_claude_quota.py` remain and should go.
- **Backlog (`tools/ci/sharded.sh`): the driver can exit before its shards clean up.** `stop_all` signals each shard's subshell directly, so `wait` can return while a shard's `run.sh` is still removing its container. Not seen in 25 runs of the ctrl-c test; the test polls for the stopped count (9d4edb7). Fix when the driver is next touched: let each subshell finish its cleanup and wait for it.
- **Block-I/O profiler.** First cut built 2026-11-20 (`tools/vprof.py`, `.blocks/vice-profile.py`, `tests.test_vprof`): a cycle-exact phase table from VICE tracepoints. Open: the per-block split on the standard and JiffyDOS paths (needs their labels as points), tabulated. Traps: warp mode changes the emulated cycle count, so time at real speed; counters are cumulative, so take a delta per operation.
- **Backlog (owner, 2026-12-08): the Keymaster nibbler wrote an unreadable track 19** (`docs/hardware-notes.md`, 2026-12-08). Parked, not being worked. Switching the copier to **Maverick** is on the table: per the owner its experiment succeeded, but the code was never merged (none found in git history). Until then, verify a nibbled disk before trusting it.
- **Physical-disk compare:** parked. The reader stalls before the first status byte of the first U1; cause unknown. The read-back that exists (`mcdup`) rewrites every sector and is the owner's call.
- **UCI:** the disk-full case (Q4) and Q9 (turbo with UCI, low priority) are open; disk-full is the owner's to run on a scratch image.
- **Physical-1541 image write** takes about 25 minutes and holds the `ultimate` lock throughout. A faster path (a drive-side fast loader, or only the changed sectors) would cut lock hold time; do it before the next major series of image writes.
- **High-region room is tiny** (above the BSS and `CODEHI`, up to `$FFFA`; a link-time assert in `main.s` guards it): shrink BSS or move code out first, never raise the assert. The `$CF00` syscall page is full (SYS_LSEEK took the last slot): see the control call, `docs/design/next/cp3-spec.md`.
- **Wart list:** the mount call clobbers the caller's first argument register; the argument copier has an inherited bound hole (needs memory the caller does not own); `mod_load` maps a refused `init` to ENODEV. Modules are a cooperative trust model (`docs/design/next/modules-v1.md`, "Security model").
- **Held branch:** `feat/cp2-sh-bss` (the 20-page `sh` buffer) stays unmerged; the owner accepted CP2 at 21 idle pages on main.
- **Tests:** `test_keyboard` needs X (container); the hardware run of the final tip is the open milestone gate (0.2 section above).
- **`bas` BUILD/`brun` accepted limits (2026-11-24):** a corrupt `.bx` can point variable and call offsets anywhere (the VM has no sandbox); `rtid` is a sum of sizes (the host layout test compares labels); LEAVE trusts frame byte 0; no +-127/-128 branch edge tests.
