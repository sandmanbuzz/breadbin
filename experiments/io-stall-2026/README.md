# IEC stall investigation, 2026-10/11: archive

Closed 2026-11-18. Cause: the test harness (a REST memory read halts the 6510 mid-byte); see
`docs/design/io-attack-log.md` (closing entry) and `docs/design/io-evidence.md`. Kept here: `results/` (trial
and gate logs, referenced from `docs/design/io-trial-protocol.md`), `disksum/` (whole-disk checksum reader and
its host tests), and the one-shot `bisect.sh` and `cabletest.sh`. The scripts that are still used (boot, probes,
trial runners, imaging) are in `tools/hw/`. Do not add new tools here.
