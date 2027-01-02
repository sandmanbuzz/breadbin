# Breadbox 0.2.2

A fix release for 0.2 and 0.2.1. **If you use normal C64 disks (on drive 9, 10 or 11, or in drive 8 after `eject`), upgrade:** 0.2 and 0.2.1 can delete files you did not name.

## Fixed

On a normal C64 disk (not the boot disk), the drive reads some characters in a file name as more than themselves. `?` and `*` match other files, and a comma ends the name. Breadbox passed such names on, so this deleted a file:

- `echo x > /mnt/mot?` deleted `motd`,
- `echo x > /mnt/motd,readme` deleted `readme` (the drive takes a comma to start another name, so files on either side of it are at risk).

Both reported only an i/o error. Deleting and renaming went through the same path.

Saving, `mv` and `rm` now answer "invalid argument" when a name reaching the disk has `?`, `*`, `,`, `:`, `=`, `{`, `}`, `~` or the backquote, and change nothing. A file `ls` shows with a `?` (a graphic character in its name) or a comma can be read, but only another C64 tool can rename or delete it.

**The shell still expands `?` and `*`,** as usual: `rm /mnt/m*` deletes every file that matches. So do not try `rm` or `mv` on a file listed with a `?`: the pattern also matches other files (`a?` matches `ab`), and those are deleted or moved.

**This does not bring back files that were already deleted.** Restore them from a backup.

## Upgrading

0.2.2 comes as a new disk image. The format is the same as in 0.2, but there is no tool that updates an existing boot disk in place. Copy your files across with a second drive, or on a PC (`python3 tools/mkimage.py cat old.d64 /home/file` reads a file out of an image). Coming from 0.2, read [the notes for 0.2.1](release-0.2.1.md) too: they fix a REU bug that can damage your boot disk. Coming from 0.1, read [the notes for 0.2](release-0.2.md) first.
