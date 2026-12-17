# Breadbox 0.2

Changes since 0.1.

## Before you upgrade

- **0.2 uses a new disk format.** It does not mount Breadbox disks made by 0.1. To keep the files on one, convert its `.d64` image on a PC (after `make`):
  `python3 tools/mkimage.py upgrade old.d64 new.d64 --boot build/breadbin.prg`
- **Up to 8 processes** can run at once (0.1 allowed 10).
- **Disk writes are now cached.** A closed file is written at once; other changes reach the disk within about 8.5 seconds. Run `sync` before switching off.

## New

- **JiffyDOS support.** With a JiffyDOS drive, disk transfers use the JiffyDOS protocol automatically.
- **Fast disk module.** `mod load /lib/km/fast` speeds up 1541 disks in Breadbox format.
  - On a physical 1541 it was faster than the standard protocol for both reading and writing.
  - Against JiffyDOS, on a C64 Ultimate's emulated 1541, it read 18 to 25% faster but wrote about 5% slower.
  - With a stock 1541 ROM it was about 1.4 to 1.7 times faster than the standard protocol, measured in emulation only.
- **Compiled BASIC.** `bas` is a new Microsoft-style BASIC with strings and arrays. Its numbers are fixed point with four decimal places, not floating point. `SAVE` and `LOAD` keep programs, and `BUILD` makes a `.bx` file that `brun` runs. It is an early version; `basic` is still there.
- **80-column screen.** As root, run `echo 1 > /etc/con80` and reboot.
- **1581 disks.** After `mod load /lib/km/d81`, drives 9 to 11 can format and mount 1581 disks as data disks. You cannot boot from one.
- **Disk swapping with one drive.** With a REU of 256 KB or more, `eject` frees drive 8 for another disk and `reattach` brings your boot disk back.
- **Shell:** `&&`, `||` and `$?`.
- **Commands:** `calc`, `cut`, `uniq`, `sync`, `chess` and `tetris`.
- **Editor:** `^L` or CLR redraws the screen.
- `tail` is much quicker on long files.

## Fixed

- Switching off shortly after a write could leave a file that claimed data which never reached the disk.
- Failed transfers with a physical 1541 are now retried or reported as errors, never silently ignored.
- `date` could set 12 o'clock with AM and PM swapped.

## Known limits

- Formatting or writing a disk on a real 1541 fitted with the JiffyDOS ROM can fail with an i/o error; reads were not seen to fail. Drives emulated by a C64 Ultimate are not affected: on an Ultimate, format and write on its emulated drive instead. Otherwise, a retry may succeed; check the copy afterwards. Tracked for 0.3.
- In 80 columns, `{`, `}` and `~` display but cannot be typed, because the C64 keyboard has no keys for them. The backtick does not display.
- 1571 drives have been tested only in emulation.

## Requirements

A stock C64 with a 1541 is enough. A REU adds a disk cache and a RAM disk at `/tmp`. An Ultimate is the recommended machine.

Breadbox is based on [Breadbin](https://github.com/kpatr1981/breadbin) by Konstantinos Patronas, which is also the source of the new disk format, the write cache, `chess` and `tetris`.
