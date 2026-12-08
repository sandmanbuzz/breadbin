"""HookRes: drive 9 switched on while srv5 is resident, KERNAL LISTEN 8 during drive 9's power-on (DATA held)."""
import sys, time, unittest
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_gcr_write as tw


class D9Boot(tw.HookResMore):
    DELAY = 0.0
    CONTROL = False

    def test_swap(self): pass
    def test_lost(self): pass
    def test_rguard(self): pass
    def test_drive9_on(self): pass

    def test_d9boot(self):
        v, r, prg = self.start("hd9")
        L = r["labels"]
        try:
            t0 = self.load(v, L, prg, "hd9 load 0")["cycles"] / self.hz()
            self.rload(v, L, prg, "hd9 load 1", t0)
            time.sleep(3)   # srv5 idle long, bus quiet
            if self.CONTROL:
                print("d9 control: %r" % (self.direct(v, L, "hand back first"),), file=sys.stderr)
            for c in ('resourceset "Drive9Type" "1541"', 'attach "%s" 9' % self.blank()):
                print("d9: %s: %s" % (c, " ".join(v._cmd(c).split())[-80:]), file=sys.stderr)
            self.poke(v, L["dedv"], b"\x08")
            self.poke(v, L["dmode"], b"\x01")
            self.poke(v, L["ddone"], b"\x00")
            v._cmd("x")
            time.sleep(3)          # drive 9's DOS booted and idle
            v._cmd("> 9:1800 02")  # drive 9 holds DATA alone (its $FF10 boot state)
            v._cmd("x")
            time.sleep(0.5)
            arm = self.dmem(v, 0x54)
            print("d9: DATA held by 9: d8 arm %02x (80: deaf)" % arm, file=sys.stderr)
            self.poke(v, L["dgo"], b"\x01")  # KERNAL LISTEN 8 / SECOND 15 / UNLSN, TALK 8 ...
            v._cmd("x")
            time.sleep(0.5)
            v._cmd("> 9:1800 00")  # drive 9's boot done: DATA released (if its DOS has not already)
            v._cmd("x")
            try:
                self.wait(v, lambda: self.peek(v, L["ddone"])[0] == 1, 60, "KERNAL LISTEN/TALK 8 while drive 9 boots")
            except AssertionError:
                print("d9: drive 8 $1800 %02x arm %02x tz %02x" % (self.dmem(v, 0x1800), self.dmem(v, 0x54), self.dmem(v, 0x56)), file=sys.stderr)
                print("d9: c64 $dd00 %s" % self.peek(v, 0xdd00).hex(), file=sys.stderr)
                raise
            n = self.peek(v, L["dbl"])[0]
            print("d9: error channel %r" % self.peek(v, L["dbuf"], n), file=sys.stderr)
        finally:
            v.close()


class D9BootCtl(D9Boot):
    """Control: drive 8 handed back to its DOS first (as if the loader had never been there)."""
    CONTROL = True
