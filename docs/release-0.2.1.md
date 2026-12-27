# Breadbox 0.2.1

A fix release for 0.2. **If you use a REU, upgrade:** 0.2 can lose files and damage your boot disk.

## Fixed

0.2 kept its REU disk cache across a reset. It could not tell that the disk had changed meanwhile, and went on serving the old blocks. This happened after:

- putting an older copy of the boot disk back,
- writing to the disk while booted without the REU, or from drive 9.

Files then appeared to be missing or stale, and writing to the disk in that state damaged it for good.

The cache now starts empty at every boot. The first reads after a reset come from the disk again, so a warm boot is slower than in 0.2.

**This does not repair a disk that is already damaged.** Restore it from a backup. A restored 0.2 disk still boots 0.2 and its old cache, so boot 0.2.1 and copy your files off the restored disk from there.

## Not covered

These can still serve stale data:

- `reattach` of the disk you ejected, or a copy of it, if it was changed while it was out.
- Swapping the disk in drive 8 without `eject`.
- A program that writes to the REU while Breadbox is running.

## Upgrading

0.2.1 comes as a new disk image. The format is the same as in 0.2, but there is no tool that updates an existing 0.2 boot disk in place. Copy your files across with a second drive, or on a PC (`python3 tools/mkimage.py cat old.d64 /home/file` reads a file out of an image). Coming from 0.1, read [the notes for 0.2](release-0.2.md) first.
