"""chainload: the host's algorithm that loads a 1541 file (a T/S chain) through srv5's set read
(fast2.md, "Chain read (loader lane A, 2026-12-06)"). Lab reference, written to be ported to 6502:
fixed-size tables, one track at a time, no buffer for blocks (each goes straight to its place).

srv5 reads a set of sectors on one track in arrival order; it cannot walk a chain. The host predicts the
file's sectors on the track from the chain's next T/S (the anchor), its index in the file and an
interleave K, with the DOS's own allocation rule (d64lay.dos_next), wants them all in one command, puts
each block where its predicted index says, and then walks the chain over what came: a block counts only
when the block before it names it (its link) and it sits at the index the walk has reached. Anything the
walk does not reach is asked again on a new prediction from the walk's anchor.

Identity (fast2.md "R measured", the identity contract): a rescued block carries no sector id of its own
(its sector is the drive's timing window's, its header checksum stale). So it is placed only when its own
link agrees with the prediction (the sector predicted after it, or another track when it is the track's
last predicted block, or the end when it is the file's last); and nothing is ever accepted except
through the chain walk. A normal block's id is its header (Seeker checks the header checksum).

State, as a 6502 port keeps it (bytes):
  N        the directory's block count: the prediction's bound (2)
  T, NS    the track being read and its sector count (2)
  A, J     the anchor: the chain's next sector on T, its index in the file (1, 2)
  JB       the index of T's first block in the file (2)
  K        the interleave (1): learnt from each track's first pair of blocks (the last K if it fits)
  ACC      the sectors of T the walk accepted (3, a bit mask)
  FOR      sectors of T the DOS skipped while writing this file: another file's (3)
  POS[s]   the predicted index on T (index - JB) of sector s, $FF none (21)
  OWN[i]   the sector whose bytes sit at block JB + i's place, $FF none (21)
  LNK[s]   the two link bytes of the block that came for sector s (42)
  LOAD     the load address, from block 0 (2)
A block j's 254 bytes go to LOAD - 2 + 254 j (block 0's first two are the load address)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tools"))
import gcr  # noqa: E402
from d64lay import dos_next  # noqa: E402

FF = 0xFF
MAXCMD = 6          # commands on one track before the loader gives up (the product falls back to the DOS)


class Fail(Exception):
    pass


def learn_k(p, s, ns, used, last=None, dec=1):
    """(interleave, wrap rule) under which the DOS goes from p to s (used: taken before s): the last
    interleave if it fits under either rule, else SAVE's and JiffyDOS's 1541's (6, rule 0) or the stock
    DOS's (10, rule 1), else the smallest under rule 1; None. A nearly full
    track hides the interleave (17 -> 18 fits every K whose step lands on used sectors), so it is learnt
    again on every track."""
    if last:
        for w in (dec, dec ^ 1):
            if dos_next(p, last, ns, used, w) == s:
                return last, w
    for k, w in ((6, 0), (6, 1), (10, 1), (10, 0)) + tuple((k, 1) for k in range(1, ns)):
        if dos_next(p, k, ns, used, w) == s:
            return k, w
    return None


class ChainLoad:
    def __init__(self, t0, s0, n, k=10, mem=None):
        self.N, self.K, self.W = n, k, 1   # W: the wrap rule (dos_next's dec)
        self.mem = mem if mem is not None else bytearray(65536)
        self.LOAD = None
        self.J, self.end, self.endlen, self.cmds, self.log = 0, None, 0, 0, []
        self.stash = None
        self.track(t0, s0)

    def track(self, t, s):
        """Start track t at anchor s (the chain's next block, index J)."""
        self.T, self.NS, self.A, self.JB = t, gcr.sectors(t), s, self.J
        self.ACC = self.FOR = 0
        self.POS, self.OWN, self.LNK = [FF] * 21, [FF] * 21, [None] * 21
        self.ncmd = 0
        self.k_known = False

    # -- the want set ------------------------------------------------------------------------------
    def plan(self):
        """Predict T's blocks from the anchor on; returns the sectors to ask for (not already in place)."""
        self.POS = [FF] * 21
        if self.LOAD is None:           # the first command: block 0 alone (the load address, then K)
            self.POS[self.A] = 0
            return [self.A]
        used = self.ACC | self.FOR
        i, s, want = self.J - self.JB, self.A, []
        # the last block (N - 1) with the rest: what comes for it goes to a stash (take), and to its place
        # only once the walk has come to it, so no other file's last block is stored past this file's end
        m = min(self.NS - bin(used).count("1"), self.N - self.J)
        while m and s is not None:
            self.POS[s] = i
            if self.OWN[i] != s:
                want.append(s)
            used |= 1 << s
            i, m = i + 1, m - 1
            s = dos_next(s, self.K, self.NS, {x for x in range(self.NS) if used >> x & 1}, self.W)
        return want

    # -- one block ---------------------------------------------------------------------------------
    def take(self, s, d, rescued=False):
        """A block srv5 delivered for sector s of T (Seeker checked its data checksum and, unless
        rescued, its header). Placed at its predicted index or dropped; nothing is accepted here."""
        i = self.POS[s] if s < 21 else FF
        if i == FF:
            return "unpredicted"
        j, last = self.JB + i, d[0] == 0
        if j > self.N - 1 or last != (j == self.N - 1):
            return "overrun"            # nothing past N - 1, no end before it
        if rescued:                     # no id of its own: only inside a track, its link the prediction's next
            if last or d[0] != self.T or d[1] >= self.NS or self.POS[d[1]] != i + 1:
                return "rescue-link"
        if j == 0:
            self.LOAD = d[2] | d[3] << 8
            body, at = d[4:d[1] + 1] if last else d[4:], self.LOAD
        else:
            body, at = d[2:d[1] + 1] if last else d[2:], self.LOAD - 2 + 254 * j
        if last and j:                  # unproven: kept aside until the walk is done
            self.stash = i, at, body
        else:
            self.mem[at:at + len(body)] = body
        self.OWN[i] = s
        self.LNK[s] = (d[0], d[1])
        return "placed"

    # -- the chain walk ----------------------------------------------------------------------------
    def walk(self):
        """Accept blocks along the chain from the anchor: 'done', 'track' (T moved on) or 'more'."""
        while self.OWN[self.J - self.JB] == self.A:
            lt, ls = self.LNK[self.A]
            self.ACC |= 1 << self.A
            self.J += 1
            if lt == 0:
                if self.J != self.N:
                    raise Fail("the chain ends at %d blocks, the directory says %d" % (self.J, self.N))
                self.end, self.endlen = self.J, ls - 1
                if self.stash:          # its place: the chain came to it
                    _, at, body = self.stash
                    self.mem[at:at + len(body)] = body
                return "done"
            if self.J == self.N:
                raise Fail("the chain is longer than the directory's %d blocks" % self.N)
            if lt != self.T:
                if not 1 <= lt <= 35 or ls >= gcr.sectors(lt):
                    raise Fail("link %d/%d" % (lt, ls))
                self.track(lt, ls)
                return "track"
            if ls >= self.NS or self.ACC >> ls & 1:
                raise Fail("link %d/%d: off the track or a loop" % (lt, ls))
            if self.J - self.JB >= self.NS:
                raise Fail("more blocks on track %d than sectors" % self.T)
            used = {x for x in range(self.NS) if self.ACC >> x & 1}
            if not self.k_known:        # the first pair on one track: the interleave
                k = learn_k(self.A, ls, self.NS, used, self.K, self.W)
                if k:
                    (self.K, self.W), self.k_known = k, True
            else:                       # the DOS went from A to ls: what it skipped was another file's
                self.FOR &= ~(1 << ls)
                taken = used | {x for x in range(self.NS) if self.FOR >> x & 1}
                c = dos_next(self.A, self.K, self.NS, taken, self.W)
                if c != ls and dos_next(self.A, self.K, self.NS, taken, self.W ^ 1) == ls:
                    self.W, c = self.W ^ 1, ls     # the other DOS's wrap rule
                for _ in range(self.NS):
                    if c == ls:
                        break
                    if not self.ACC >> c & 1:
                        self.FOR |= 1 << c
                    c = (c + 1) % self.NS
            self.A = ls
        return "more"

    # -- the loop ----------------------------------------------------------------------------------
    def load(self, get):
        """get(t, want) -> (ok, [(sector, 256 bytes, rescued)]): one command's good blocks (the lab:
        a Seeker). Returns (first address, end address)."""
        while True:
            want = self.plan()
            if not want:
                raise Fail("nothing to ask on track %d at block %d" % (self.T, self.J))
            if self.stash:              # not proven: dropped (the 6502 keeps it in a page it needs to send)
                self.OWN[self.stash[0]], self.stash = FF, None
            self.ncmd += 1
            self.cmds += 1
            if self.ncmd > MAXCMD:
                raise Fail("track %d: %d commands" % (self.T, MAXCMD))
            if self.LOAD is not None and self.LOAD - 2 + 254 * (self.J + 1) > 0x10000:
                raise Fail("past the top of memory: a chain longer than any file")
            ok, blks = get(self.T, want)
            if not ok:
                raise Fail("track %d: the read gave up" % self.T)
            got = [self.take(s, d, r) for s, d, r in blks]
            self.log.append((self.T, len(want), len(blks), got.count("placed")))
            st = self.walk()
            if st == "done":
                if self.end != self.N:
                    self.log.append(("count", self.N, self.end))
                return self.LOAD, self.LOAD - 2 + 254 * (self.end - 1) + self.endlen


class FakeDrive:
    """srv5's set read on a D64, timed by a model (lab): get(t, want) reads the wanted sectors in arrival
    order. A track turns in 200 ms; a block takes a slot to read (200/ns ms) and SEND ms to send, after
    which the drive takes the first wanted header it has not passed. A command costs CMD ms before the
    drive starts (the session start and the 26 bytes), a track change STEP ms a track plus SETTLE.
    rescue: sectors whose delivery is marked rescued (rescued=True), for the identity tests."""
    CMD, STEP, SETTLE = 7.5, 6.0, 10.0

    def __init__(self, img, send=21.0):
        self.img, self.send, self.t, self.ms = img, send, 18, 0.0
        self.mislabel, self.rescue, self.cmds = {}, set(), 0

    def block(self, t, s):
        o = (sum(gcr.sectors(x) for x in range(1, t)) + s) * 256
        return bytes(self.img[o:o + 256])

    def get(self, t, want):
        self.cmds += 1
        self.ms += self.CMD
        if t != self.t:
            self.ms += self.STEP * abs(t - self.t) + self.SETTLE
            self.t = t
        ns, slot, out, left = gcr.sectors(t), 200.0 / gcr.sectors(t), [], set(want)
        while left:
            pos = (self.ms / slot) % ns                     # where the head is, in slots
            s = min(left, key=lambda x: (x - pos) % ns)
            self.ms += ((s - pos) % ns) * slot + slot + self.send
            left.discard(s)
            real = self.mislabel.get((t, s), s)
            out.append((s, self.block(t, real), (t, s) in self.rescue or (t, s) in self.mislabel))
        return True, out
