"""The Ultimate's debug stream, watched in the background: IEC line activity, and the reads and writes of
chosen addresses. Cold means no IEC line changed level for a while (an idle C64 holds CLK: $DD00 $97 at
READY, so "all released" is not idle). A harness touches the machine's memory (readmem/writemem halt the 6510: a DMA) only while
the stream shows the serial bus cold, and learns that the C64 finished a step from the bus itself, not by
polling memory.

Format (fw 1.2.x, docs: memory notes on the debug stream): UDP to a multicast group; a packet is u16 seq,
2 bytes, then up to 360 little-endian u32 words, one per cycle: bits 0-15 the address, 16-23 the data,
24-31 flags (bit 0: read; bits 4, 5, 6: CLK, DATA, ATN levels, 1 released). Mode "6510 w/IEC".

Packets are not all full: in the 6510 modes the last packet of each PAL frame carries 216 words (an 868-byte
datagram; 54 x 360 + 216 = 312 x 63), and `6510 & 1541` sends 353- and 354-word packets. Take every datagram
as (len - 4) / 4 words. Counted that way the stream showed no sequence gaps (docs/hardware-notes.md,
2026-11-28), so any gap is lost data.

    w = Watch(u, watch=(0x1110,)).start()
    w.cold(100)                     # no IEC line change for 100 ms of machine time, the stream alive
    w.writes(0x1110, after=n0)      # [(word index, data)]
    w.stop()                        # the stream stopped, the mode put back

In "6510 & 1541" the two CPUs' cycles interleave: flag bit 7 is 1 on a 6510 word, 0 on a drive word, and only
the drive words carry the IEC levels (bits 4-6). There `watch` is matched on 6510 words, the line levels and
`dwatch` (reads counted) on drive words; drive A is the emulated drive.
"""
import collections, socket, threading, time, urllib.parse

import numpy as np

GROUP, PORT = "239.0.1.66", 11002
CFG = "/v1/configs/" + urllib.parse.quote("Data Streams") + "/" + urllib.parse.quote("Debug Stream Mode")
WPMS = 1000             # words a millisecond (one a 6510 cycle: 985 PAL, 1023 NTSC); thresholds only
LINES = 0x70
GAP_OK = 0              # packets a gap may miss and still count as quiet: none, a gap is lost data


class StreamError(RuntimeError):
    pass


class Watch:
    def __init__(self, u, watch=(), mode="6510 w/IEC", dwatch=(), ring=0):
        self.ring = collections.deque(maxlen=ring) if ring else None    # the last `ring` edges: (index, lines, pc)
        self.u, self.mode, self.addrs = u, mode, np.array(sorted(set(watch)), dtype=np.uint32)
        self.mixed = "6510 &" in mode and "1541" in mode
        self.daddrs = np.array(sorted(set(dwatch)), dtype=np.uint32)
        self.dr = {int(a): 0 for a in self.daddrs}     # drive reads: count
        self.lock = threading.RLock()
        self.n = 0              # words seen
        self.quiet_from = 0     # word index after the last IEC line change, or the last long sequence gap
        self.edges = 0          # IEC line changes, in all
        self.gaps = 0           # packets missed, in all (any gap restarts the quiet window)
        self.lines = None
        self.pkts = 0           # packets received
        self.gaplog = []        # (packets received before it, packets missed)
        self.pkt_t = 0.0        # wall time of the last packet
        self.w = {int(a): [] for a in self.addrs}      # writes: (index, data)
        self.r = {int(a): 0 for a in self.addrs}       # last read: index
        self.old_mode, self.started, self.run, self.th, self.rx = None, False, False, None, None
        self.hist = None        # hist_arm(): the bus addresses of every cycle between the next two writes of `gate`
        self.hgate, self.hon = None, False

    def hist_arm(self, gate):
        """Records the address of every cycle from the next write of `gate` (a watched address) to the one after;
        hist_counts() then counts them. Not in the mixed modes."""
        with self.lock:
            self.hist, self.hgate, self.hon = [], gate, False

    def hist_done(self):
        with self.lock:
            return self.hist is not None and self.hgate is None

    def hist_counts(self):
        """-> cycles per address (65536 counts) of the armed window, or None."""
        with self.lock:
            h = self.hist
        if not h:
            return None
        return np.bincount(np.concatenate(h), minlength=65536)

    def start(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect((self.u.host, 80))
        me = s.getsockname()[0]
        s.close()
        rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        rx.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        rx.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 << 20)
        rx.bind(("", PORT))
        rx.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(GROUP) + socket.inet_aton(me))
        rx.settimeout(0.2)
        self.rx = rx
        cur = self.u.call("GET", CFG)
        self.old_mode = _value(cur)
        self.u.call("PUT", CFG, {"value": self.mode})
        self.u.stream_start("debug", GROUP)
        self.started = self.run = True
        self.th = threading.Thread(target=self._loop, daemon=True)
        self.th.start()
        if not self.wait(lambda: self.n > 0, 3.0):
            self.stop()
            raise StreamError("no debug stream packets (multicast %s:%d)" % (GROUP, PORT))
        return self

    def stop(self):
        """Stops the stream, puts the mode back; -> the mode read back."""
        self.run = False
        if self.th:
            self.th.join(2.0)
        try:
            if self.started:
                self.u.stream_stop("debug")
                self.started = False
            if self.old_mode is not None:
                self.u.call("PUT", CFG, {"value": self.old_mode})
            return _value(self.u.call("GET", CFG))
        finally:
            if self.rx:
                self.rx.close()
                self.rx = None

    def _loop(self):
        last = None
        while self.run:
            try:
                d = self.rx.recv(2048)
            except socket.timeout:
                continue
            except OSError:
                return
            k = (len(d) - 4) >> 2
            if k <= 0 or len(d) & 3:
                continue
            seq = d[0] | d[1] << 8
            x = np.frombuffer(d, dtype="<u4", count=k, offset=4)
            fl = x >> 24
            if self.mixed:
                dv = (fl & 0x80) == 0
                dpos = np.flatnonzero(dv)
                xd, x, fl = x[dv], x[~dv], fl[~dv]
                ln = ((xd >> 24) & LINES).astype(np.int16)
                dh = xd[np.isin(xd & 0xFFFF, self.daddrs) & ((xd >> 24) & 1 == 1)] if len(self.daddrs) else ()
                if not len(ln):
                    ln = np.full(1, self.lines if self.lines is not None else 0, np.int16)
            else:
                ln, dh = (fl & LINES).astype(np.int16), ()
            prev = ln[0] if self.lines is None else self.lines
            ed = np.flatnonzero(np.diff(ln, prepend=prev) != 0)
            if self.mixed and len(ed):
                ed = dpos[ed] - ed - 1      # the 6510 words before that drive word, less one: quiet_from = their count
            hit = np.flatnonzero(np.isin(x & 0xFFFF, self.addrs)) if len(self.addrs) else ()
            with self.lock:
                base = self.n
                miss = 0 if last is None else (seq - last - 1) & 0xFFFF
                if miss:
                    self.gaps += miss
                    self.gaplog.append((self.pkts, miss))
                    if miss > GAP_OK:
                        self.quiet_from = base
                last = seq
                self.lines = int(ln[-1])
                if len(ed):
                    self.edges += len(ed)
                    if self.ring is not None and not self.mixed:
                        self.ring.extend((base + int(i), int(ln[i]), int(x[i] & 0xFFFF)) for i in ed)
                    self.quiet_from = base + int(ed[-1]) + 1
                for a in dh:
                    self.dr[int(a & 0xFFFF)] += 1
                cut = 0
                for i in hit:
                    a, f = int(x[i] & 0xFFFF), int(fl[i])
                    if f & 1:
                        self.r[a] = base + int(i)
                    else:
                        self.w[a].append((base + int(i), int(x[i] >> 16 & 0xFF)))
                        if a == self.hgate and not self.mixed:
                            if self.hon:
                                self.hist.append((x[cut:i] & 0xFFFF).astype(np.uint16))
                                self.hgate = None
                            cut, self.hon = int(i), self.hgate is not None
                if self.hon:
                    self.hist.append((x[cut:] & 0xFFFF).astype(np.uint16))
                self.n = base + len(x)
                self.pkts += 1
                self.pkt_t = time.time()

    def wait(self, pred, tmo):
        end = time.time() + tmo
        while time.time() < end:
            with self.lock:
                if pred():
                    return True
            time.sleep(0.005)
        return False

    def _cold(self, ms):
        return time.time() - self.pkt_t < 0.1 and self.n - self.quiet_from >= ms * WPMS

    def cold(self, ms=100, tmo=30, spin=None):
        """Waits until no IEC line changed for ms of machine time (and, given spin, that address was read
        in the last ms too: the C64 waits in a loop of ours). Raises StreamError on the timeout."""
        def ok():
            return self._cold(ms) and (spin is None or self.n - self.r[spin] < ms * WPMS)
        if not self.wait(ok, tmo):
            with self.lock:
                raise StreamError("bus not cold in %.0f s (quiet %d words, stream %.2f s old)" % (
                    tmo, self.n - self.quiet_from, time.time() - self.pkt_t))

    def edges_since(self, after=0):
        """The ring's edges at or after word index `after`: [(index, lines, the 6510's address)]."""
        with self.lock:
            return [e for e in self.ring if e[0] >= after] if self.ring is not None else []

    def mark(self):
        with self.lock:
            return self.n

    def writes(self, addr, after=0):
        with self.lock:
            return [e for e in self.w[addr] if e[0] >= after]


def _value(resp):
    """The value out of a GET of one config item ({"Data Streams": {"Debug Stream Mode": v}, ...})."""
    def find(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k == "Debug Stream Mode":
                    return v.get("current", v.get("value")) if isinstance(v, dict) else v
                r = find(v)
                if r is not None:
                    return r
        return None
    return find(resp)
