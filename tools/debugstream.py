"""The Ultimate's debug stream, watched in the background: IEC line activity, and the reads and writes of
chosen addresses. Cold means no IEC line changed level for a while (an idle C64 holds CLK: $DD00 $97 at
READY, so "all released" is not idle). A harness touches the machine's memory (readmem/writemem halt the 6510: a DMA) only while
the stream shows the serial bus cold, and learns that the C64 finished a step from the bus itself, not by
polling memory.

Format (fw 1.2.x, docs: memory notes on the debug stream): UDP to a multicast group; a packet is u16 seq,
2 bytes, then 360 little-endian u32 words, one per 6510 cycle: bits 0-15 the address, 16-23 the data,
24-31 flags (bit 0: read; bits 4, 5, 6: CLK, DATA, ATN levels, 1 released). Mode "6510 w/IEC".

The 6510 modes are not lossless (fw 1.2.1, FPGA 126, core 1.50; docs/hardware-notes.md, 2026-11-28): each
PAL video frame (312 x 63 = 19,656 cycles) goes out as 54 full packets (19,440 cycles); the frame's last 216
cycles are never sent and the sequence number skips one. So one missed seq per frame is that hole, frame-locked,
the same each frame; more than one in a row is real loss. `1541 Only` showed no gaps.

    w = Watch(u, watch=(0x1110,)).start()
    w.cold(100)                     # no IEC line change for 100 ms of machine time, the stream alive
    w.writes(0x1110, after=n0)      # [(word index, data)]
    w.stop()                        # the stream stopped, the mode put back
"""
import socket, threading, time, urllib.parse

import numpy as np

GROUP, PORT = "239.0.1.66", 11002
CFG = "/v1/configs/" + urllib.parse.quote("Data Streams") + "/" + urllib.parse.quote("Debug Stream Mode")
WPMS = 1000             # words a millisecond (one a 6510 cycle: 985 PAL, 1023 NTSC); thresholds only
LINES = 0x70
GAP_OK = 1              # the per-frame hole (216 cycles, see above) keeps the quiet window: the line levels on
                        # either side are compared, so only a pulse wholly inside a 0.22 ms hole goes unseen


class StreamError(RuntimeError):
    pass


class Watch:
    def __init__(self, u, watch=(), mode="6510 w/IEC"):
        self.u, self.mode, self.addrs = u, mode, np.array(sorted(set(watch)), dtype=np.uint32)
        self.lock = threading.RLock()
        self.n = 0              # words seen
        self.quiet_from = 0     # word index after the last IEC line change, or the last long sequence gap
        self.edges = 0          # IEC line changes, in all
        self.gaps = 0           # packets missed, in all (GAP_OK or fewer in a row keep the quiet window)
        self.lines = None
        self.pkts = 0           # packets received
        self.gaplog = []        # (packets received before it, packets missed)
        self.pkt_t = 0.0        # wall time of the last packet
        self.w = {int(a): [] for a in self.addrs}      # writes: (index, data)
        self.r = {int(a): 0 for a in self.addrs}       # last read: index
        self.old_mode, self.started, self.run, self.th, self.rx = None, False, False, None, None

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
            if len(d) < 1444:
                continue
            seq = d[0] | d[1] << 8
            x = np.frombuffer(d, dtype="<u4", count=360, offset=4)
            fl = x >> 24
            ln = (fl & LINES).astype(np.int16)
            prev = ln[0] if self.lines is None else self.lines
            ed = np.flatnonzero(np.diff(ln, prepend=prev) != 0)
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
                    self.quiet_from = base + int(ed[-1]) + 1
                for i in hit:
                    a, f = int(x[i] & 0xFFFF), int(fl[i])
                    if f & 1:
                        self.r[a] = base + int(i)
                    else:
                        self.w[a].append((base + int(i), int(x[i] >> 16 & 0xFF)))
                self.n = base + 360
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
