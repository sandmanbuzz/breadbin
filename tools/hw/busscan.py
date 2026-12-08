"""Which serial devices answer? LISTEN/UNLISTEN 4..30 by the KERNAL from BASIC, with the Ultimate's own
devices (software IEC, emulated drives) off first and the configuration put back afterwards.

    BREADBIN_ULTIMATE=host tools/with-lock -r ultimate -- python3 tools/hw/busscan.py

Prints "device ST" for every number whose ST is not -128 (device not present); drive 8 gives "8 0".
"""
import time

from bench_basic import feed, screen, u
import loadkit

saved = loadkit.snapshot(u)
try:
    loadkit.quiet_bus(u, print, time.sleep)
    u.reset()
    time.sleep(6)
    feed("1fori=4to30:poke144,0:poke780,i:sys65457:sys65454:ifst<>-128thenprinti;st\n")
    feed('2next:print"done"\nrun\n')
    time.sleep(30)
    print(screen())
finally:
    loadkit.restore(u, saved, print, time.sleep)
