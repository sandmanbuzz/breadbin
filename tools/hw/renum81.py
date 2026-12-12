"""Can the 1581 clone be renumbered in software? From BASIC: UI on device FROM, `U0>` + chr$(TO) on its command
channel, then a scan. The drive keeps the number in RAM only, and the Ultimate's machine reset or reboot (which `loadkit.restore` ends with) undoes it for both drives: renumber after the last reset of a run.

    BREADBIN_ULTIMATE=host tools/with-lock -r ultimate -- python3 tools/hw/renum81.py [--from 10] [--to 12]

Prints the screen: the DOS version at each number, or the error that ended the program."""
import argparse
import time

from bench_basic import feed, screen, u
import loadkit

ap = argparse.ArgumentParser()
ap.add_argument("--from", dest="src", type=int, default=10)
ap.add_argument("--to", type=int, default=12)
ap.add_argument("--swap", action="store_true", help="the 1541 (8) to 9 by M-W $77/$78, then the 1581 to 8")
a = ap.parse_args()
saved = loadkit.snapshot(u)
try:
    loadkit.quiet_bus(u, print, time.sleep)
    u.reset()
    time.sleep(6)
    f, t = a.src, a.to
    if a.swap:
        feed('1open15,8,15:print#15,"m-w"+chr$(119)+chr$(0)+chr$(2)+chr$(41)+chr$(73):close15\n')
        feed('2open15,10,15:print#15,"u0>"+chr$(8):close15\n')
        feed('3fori=8to12:poke144,0:poke780,i:sys65457:sys65454:printi;st:next:print"done"\n')
        feed('run\n')
        time.sleep(15)
        print(screen())
        raise SystemExit
    feed('1open15,%d,15,"ui":input#15,a,b$:print"at%d:"a;b$\n' % (f, f))
    feed('2print#15,"u0>"+chr$(%d):close15\n' % t)
    feed('3print"sent"\n')
    feed('4fori=8to12:poke144,0:poke780,i:sys65457:sys65454:printi;st:next:print"done"\n')
    feed('run\n')
    time.sleep(40)
    print(screen())
finally:
    loadkit.restore(u, saved, print, time.sleep)
