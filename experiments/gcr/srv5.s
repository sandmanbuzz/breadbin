; srv5: srv4 (the resident v2 server, fast2.md) with kr as its reader: Krill's loop shape, our tables
; (kr.s, krloop.inc, kr_tabs.py). The wire protocol, the states and the head handling are srv4's (srv4.s
; describes them); what changed is memory and the reader.
;   - The tables (kr_tabs.image: 156 bytes of KR_PAGE, 59 of zero page) come with the code in boot.s's
;     records: no gen_rd, no rd tables (4 pages), no code in table holes.
;   - The block lands in the stack page as kr leaves it (d_i at $01FF - i): the send's PLAs from SP 0
;     give d254..d0, then d255 ($0100), as srv4's did.
;   - The header is decoded with kr's tables (sector, track, the checksum hk), rd_perm'd as srv4's. A
;     wanted sector leaves the set only once its block is read: a data block whose first GCR byte is not
;     the $07 marker's goes back to the hunt with the set intact (srv4 had no check).
; Memory: zero page T2/T4/T5 with the variables in their gaps ($00-$7F), the loop $0080-zend, boot's
; BTRK at $FD (init reads it once); the stack page the block (init, below boot's body, runs once first);
; $0200 the hunt and kr's entry; $0300 the send and the command; $0400 the rest; the command at CMDB;
; KR_PAGE the tables, its gaps free.
;
;   The loop is Krill's: Loader by Krill. Copyright 2022 Gunnar Ruthenberg. BSD-3, the full notice in
;   krloop.inc and kr.s.
.setcpu "6502X"
.include "kr_tabs.inc"
.include "wait.inc"
.ifndef UD
UD = 2
.endif
VIA2 = $1c00
DATA = $1c01
DDRA = $1c03
PCR  = $1c0c
PB   = $1800
BTRK = $fd                      ; boot.s keeps the DOS's track there

secp  = $01
cur   = $02
hcnt  = $03
dir   = $08
tgt   = $10
ck    = $11                     ; the 258th byte: the data checksum, or (the $FF record) the last header's track
ph1   = $18                     ; the stepper phase that holds the head at track 1 (the stop)
ho1   = $19                     ; the header's o1, o2, o3
o2    = $20
o3    = $21
hk    = $22                     ; the 259th byte: the matched header's checksum (rd_perm)
hix   = $23                     ; the wanted sector's index in want
t     = $3e                     ; rcv's first and third reads
u     = $3f
wfl   = $28                     ; bit 7: the hunt writes the wanted sector (then reads it back)
.ifdef RES
HT    = $0200                   ; RES: hand's blob: the M-E, then the tail (the M-E's end clears $0200-$0228)
arm   = $54                     ; RES: bit 0 after the host's CLK-alone handshake (ow): the next ATN is its
                                ; command (idle clears it after ~5 ms); bit 7 deaf (the probe): ATN ignored
                                ; for a while (bits 0-6: what is left of DK, oat)
spf   = $58                     ; RES: 1 when the probe started the motor (rd0 waits the rest of its spin-up)
tz    = $56                     ; RES: out's quiet count past X's (deaf ends at 0)
DK    = $40                     ; RES: deaf's ATN budget: DK x 64 polls of a held ATN (about 37 us each: 150 ms)
RSD   = $b2                     ; RES: 230 ms of dly (330 ms at $FF): the probe to the first READ is
                                ; at least 100 ms of the host's (hbus, hdef, SRCHNG, the session)
.endif
lflag = $e9                     ; $80: the last block was read and sent (a late data block may be the
                                ; next sector's); 0 after find took one as that; 1 after a header hit
pv    = $ea                     ; rd_perm(the last block's sector)
zn    = $eb                     ; the density index (rd2's X)
pdir  = $ec                     ; pst's step: 0 none, 1 in, $FF out (rd2 sets it from op)
SSD   = 13                      ; pst: 256-cycle units from dr2's T2 restart to the second half-step (Krill's
                                ; SINGLESTEPSPEED + 1: about 3.4 ms)
N3    = $40                     ; rd_perm(s) -> rd_perm(s + 3) at N3 - $20 + rd_perm(s), s 0..17
SEED  = $a5
RDP0  = $21                     ; rd_perm(0): 'no header', the host unperms it to 0
CMDB  = KR_PAGE                 ; the table page's first 34 bytes are free (kr_tabs.pack)
BUF2  = $0100                   ; a write's GCR: the first 240 of 325 bytes at the stack page's bottom (idle
                                ; keeps SP at $FF; the seek's JSRs stay above $01F0), the last 85 at BUF
BUF   = $0600
NB2   = 240
                                ; the contract: a write is both LOADs back to back, and a $FF record on
                                ; either means resend both (a READ, or tmo's ck/hk stores, overwrite BUF2)
RCV   = $06f0 - 111             ; page 6's top: the LOAD, the receive, hi; below it the write's tail, then a
                                ; lab stub's room (probe5, up5: LOADed at BUF)
op    = CMDB                    ; the command: op, trk, trkp, nwant, want[21], check
trk   = CMDB + 1
trkp  = CMDB + 2
nwant = CMDB + 3
want  = CMDB + 4
WANT_MAX = 21
CMDN  = 26

        .org N3                 ; rd_perm(s + 3) by rd_perm(s) - $20 (the test checks it against rd_perm)
n3:     .byte $2a, $27, $24, $2d, $2f, $20, $25, $2e, $23, $2b, $2c, $31, $32, $36, $28, $29, $00, $37, $34
n3e:
        .org $0080
        .include "krloop.inc"
.assert zend <= lflag, error, "srv5: the loop runs into its variables"

        .org $0200
pg2:
next:   lda nwant
        bne nx
        jmp idle
nx:     lda #200                ; syncs to the next wanted header
        sta hcnt
find:   dec hcnt
        beq tmo
        ldy #0
        ldx #0
fs:     bit VIA2                ; a sync
        bpl fs1
        dex
        bne fs
        dey
        bne fs
tmo:    lsr wfl                 ; not writing any more
        lda #0                  ; no sync, no wanted header, a bad command: a $FF record, then idle
        sta nwant
        tax
        txs
        dex
        stx secp
        jmp sgo
.ifndef RES
nh:     asl lflag               ; not a header: armed ($80) and a data block is the next sector's, late
        bcc find                ; (its header passed in the send); 0 or $80 to 0 (1 never gets here)
        cmp #$55
        bne find
        jmp w1
.endif
fs1:    lda DATA
        clv
h0:     bvc h0
        clv
        lda DATA
        cmp #$52                ; a header?
.ifdef RES
        bne find
.else
        bne nh
.endif
h1:     bvc h1                  ; o1: hk's
        clv
        lda DATA
        sta ho1
h2:     bvc h2
        clv
        lda DATA
        sta o2
h3:     bvc h3
        clv
        lda DATA
        sta o3
h4:     bvc h4
        clv
        ldy DATA                ; o4
        and #$0f                ; A is o3
        tax
        lda KR_PAGE + KR_K6,x   ; T6[o3&$0F] + T7[o4], carry 0: rd_perm(track)
        clc
        adc KR_PAGE + KR_B7,y
        sta ck                  ; the $FF record's checksum: the last header's track (the host unperms it)
        cmp trkp
        bne tmo                 ; another track: the host learns where the head is, at once
        lda o3
        alr #%11111100
        tay
        lda o2
        and #$0f
        tax
        lda $00,x               ; T4[o2&$0F] ^ T5[(o3&$FC)>>1]: rd_perm(sector)
        eor a:KR_B5,y
        ldx nwant
sl:     cmp want-1,x
        beq hit
        dex
        bne sl
.ifdef RES
fnd = find2
find2:  jmp find
.else
fnd:    lda #0                  ; disarm (stored: lflag is only ever 0, 1 or drt's $80)
        sta lflag
        jmp find
.endif
hit:    sta secp
        stx hix
.ifndef RES
        lda #1
        sta lflag               ; a header's block (drt)
.endif
        lda ho1                 ; hk: T2[o1&$3E] ^ T3[ARR(o2, C = o1 bit 0)]
        lsr
        lda o2
        arr #%11110000
        tay
        lda ho1
        and #%00111110
        tax
        lda $00,x
        eor KR_PAGE + KR_B3,y
        sta hk
        bit wfl
        bpl sy
        cmp want+1              ; a write: hk must be the host's (track, sector, id): a header misread
        bne fnd                 ; into the wanted sector is not written on
        jmp wrt                 ; a fixed path per zone, give or take a byte-ready (dwk)
sy:     bit VIA2                ; the data block's sync
        bmi sy
        lda DATA
        clv
w0:     bvc w0                  ; from here to readdata: kr.s's entry, cycle for cycle
        clv
        lda DATA                ; o0: $07's first five bits and three of d0's
        cmp #$55
        bne fnd
w1:     bvc w1
        clv
        lda DATA                ; o1
        ldx #%00111110
        sax decode2 + 1
        lsr                     ; C = q3hi
        ldx #$ff
        txs
w2:     bvc w2                  ; o2's byte-ready; read it 14 (%11) or 16 cycles on, where the loop does
pad:    .byte $ea, $ea, $ea     ; %11: nop $eaea (4); else three nops (6)
        jmp readdata
dataread:                       ; the last group: d255 pushed, o2 has the checksum's high quintet's tail
        lda DATA
        arr #%11110000
        tay
        ldx z:decode2 + 1
        lda $00,x
        eor KR_PAGE + KR_B3,y
        sta ck
        jmp drt
.ifdef RES
mof:    lda VIA2                ; motor and LED off
        and #$f3
        sta VIA2
        rts
        .res $0300 - *, 0           ; RES: init's check sums whole ranges (ldtool: the upload covers them)
.endif
pg2e:
.assert pg2e <= $0300, error, "srv5: page 2"
.assert >w0 = >pad, error, "srv5: entry branches cross a page"

        .org $0300              ; the send and the command: one page, no branch crosses one
pg3:
; the send (without RES; RES's is the burst at dr3): Krill's loop shape (drivecode1541.s sendloop; Loader by Krill, BSD-3), one byte b a turn on
; the host's four flips: v1 released: b1 DATA, b3 CLK (SAX, X $EF: ATNA clear); v2 asserted: b0, b2 with
; ATNA; v3 released: b4 CLK, b5 on ATNA (it pulls DATA); v4 asserted: b6 CLK, b7 on ATNA (clear pulls
; DATA). Preparation 6, 7, 4, 6 cycles. Pass 1: the sector, d254 .. d0 (Y 0 .. $FF); pass 2: d255, ck, hk
; (Y 0 .. 2, ck and hk over the sent d254, d253); the v1 after hk is $0103's $08 on the host's ack: busy.
.ifdef RES
drt:
.else
drt:    ldx lflag
        bne dpl
        jmp rsc                 ; a late block: which sector, by the time since the last
dpl:    lda secp
        sta pv
.endif
dr2:    ldx #$ff
        stx $1809               ; VIA1 T2 from $FFFF: 256-cycle units to the next block's drt
        ldx hix                 ; the sector out of the set: the last one into its slot
        ldy nwant
        lda want-1,y
        sta want-1,x
        dec nwant
        bne dr3
        lda pdir
        beq dr3
        jmp pst                 ; the last wanted block, a pre-step asked (op bit 4 clear): pst, then the send
.ifdef RES
; RES: the send as a burst (the hook's receive, h4 BST): the block from $0100 up (d255, d254 .. d0) in
; two passes of 128 bytes, then secp, ck, hk and a spare. CLK released: ready. Each pass starts on the
; host's ATN edges (ASR, 10 host cycles, REL, 8, ASR, 8, REL), which leave 1.6 us of jitter; then 32 cycles a
; byte (133 four), two bits each 8, a 1 pulling the line: b1 DATA, b3 CLK; b0, b2; b5 ATNA (ATN released: it
; pulls DATA), b4 CLK; b7, b6. No handshake: 8.9 ms a block, so the sector after next's header is still to come
; (the flips' 18.5 ms cost a third revolution a track in zone 3).
ps      = pv
dr3:
sgo:    lda #2
        sta ps
        ldy #32
        ldx #$ff
        txs
        ldx #$ef
        lda #0
        sta PB
        beq g0                  ; always
st:     lda secp                ; the block is gone: the last four bytes over it
        sta $0100
        lda ck
        sta $0101
        lda hk
        sta $0102
        ldy #1
g0:     bit PB                  ; T0
        bpl g0
        bit PB
        bpl a1
        nop
        nop
a1:     bit PB
        bmi a2
        bit $00
a2:     bit PB
        bpl sl4
        nop
sl4:
        .repeat 4
        pla
        sax PB
        asl
        nop
        sax PB
        ror
        alr #$f0
        sta PB
        lsr
        alr #$30
        sta PB
        .endrepeat
        dey
        bne sl4
        dec ps
        bmi sd
        beq st1
        ldy #32
        bne g0                  ; always
st1:    jmp st
sd:     lda #$08
        sta PB                  ; busy
        jmp ck0                 ; every send ends there: ck is RDP0 until a header sets it
.else
dr3:    lda #$80
        sta lflag               ; armed
        ldx #0
        txs                     ; the send's PLAs: $0101.. (d254..d0), then $0100 (d255)
sgo:    lda #$ff
        sta cpo + 1             ; pass 1 ends at Y $FF
        ldy #0
        sty PB                  ; ready: CLK released
        lda #$10
g0:     bit PB
        bpl g0                  ; the host's first flip, an assert, only wakes (the wake: sil.s)
        sta PB                  ; ATNA
        lda secp
        ldx #$ef
        clc
        bcc p1                  ; always
lp:     asl
        ora #$10                ; v2: b0, b2, ATNA
p2:     bit PB
        bpl p2
        sta PB
        ror                     ; b | $08 (C was b7)
        alr #$f0                ; v3: b4 CLK, b5 ATNA
p3:     bit PB
        bmi p3
        sta PB
        lsr
        alr #$30                ; v4: b6 CLK, b7 ATNA
cpo:    cpy #$ff                ; C: the pass's last byte
p4:     bit PB
        bpl p4
        sta PB
        iny
        lda $0100,y             ; the next: pass 1 d254 .. d0, then d255 (Y 0)
p1:     bit PB
        bmi p1
        sax PB                  ; v1: b1, b3
        bcc lp
        cpy #3
        beq ak                  ; pass 2 done: that v1 was busy
        ldx ck
        stx $0101
        ldx hk
        stx $0102
        ldx #$08
        stx $0103
        ldx #2
        stx cpo + 1
        ldx #$ef
        bcc lp                  ; always (Y 0 < 3); the host waits 52 or more from F1 to F2 here
ak:     jmp ck0                 ; every send ends there: ck is RDP0 until a header sets it
.endif

; a command: the preamble, 26 bytes by rcv, busy, the check. A bad one gets the $FF record.
.macro cmdm
cmd:    lda #$10
        sta PB                  ; the preamble: ATNA
c0:     bit PB
        bmi c0
        lda #0
        sta PB
        lda #<(CMDB + CMDN - 256)
        sta rs + 1
        lda #>(CMDB + CMDN - 256)
        sta rs + 2
        lda #<cmc
        sta rj + 1
        lda #>cmc
        sta rj + 2
        ldy #<-CMDN
        jmp rcv                 ; the host's first flip is 90 or more after the release
.endmacro
.ifndef RES
        cmdm
.endif
cmc:    lda #$08
        sta PB                  ; busy, before the host polls
        ldx #CMDN-1
        lda #SEED
cx:     eor op,x
        dex
        bpl cx
        tay
        bne bad
        lda op
        bne c3
        ldy #9                  ; QUIT: the head into zone 1, whose density the reset sets, so the DOS (its
        jsr seek                ; $22 0) learns the track from a header; 9, not 1: a count off by the stop
                                ; (as far back as track -2, hardware-notes.md) still lands in zone 1
        jmp ($fffc)             ; the DOS's reset
c3:     lsr
        bcs wj                  ; op bit 0: READ (w3's jmp rng)
        jmp ld0                 ; else LOAD
bad:    jmp tmo                 ; ck is RDP0 (the last send ended at ck0): the host reads 0, no header
.ifdef RES
; RES (resident lab): no write path (the hook never writes): its bytes hold the foreign-ATN handover.
wj = rng
.else
w3:     lda #$10
        bit VIA2
        beq bad                 ; PB4 low: write-protected (the DOS checks it in software; so do we)
        lsr
        sta PB                  ; busy
        lda #1
        sta nwant               ; one wanted header, whatever the frame says
        lda #$80
        sta wfl
wj:     jmp rng                 ; (rd0 sets X for its spin-up)
.endif
.ifdef RES
        .res $0400 - *, 0           ; RES: init's check sums whole ranges (ldtool: the upload covers them)
.endif
pg3e:
.assert pg3e <= $0400, error, "srv5: page 3"

        .org $0400
pg4:
rng:    ldy nwant               ; READ: nwant 1-21, trk 1-42, else the $FF record (trkp, want: no header matches)
        dey
        cpy #21
.ifdef RES
        bcs bad                 ; page 3's JMP tmo (RES: rbad's 3 bytes go to the probe)
.else
        bcs rbad
.endif
        ldy trk
        dey
        cpy #42
.ifdef RES
        bcs bad
.else
        bcc rd0
rbad:   jmp tmo
.endif
rd0:    lda VIA2                ; motor and LED on
        tay
        ora #$0c
        sta VIA2
.ifdef RES
        ldx #$ff
        tya
        lsr spf                 ; C: the probe started the motor (spf cleared, once)
        and #$04                ; the motor's bit alone: a compare of the port saw SYNC (bit 7) change
        beq rd6                 ; it was off: 330 ms to spin up
        ldx #RSD
        bcc rd3                 ; on, and spun up for 330 ms (or by the probe: RSD of them left)
rd6:    jsr dly
.else
        tya
        and #$04                ; the motor's bit alone: a compare of the port saw SYNC (bit 7) change
        bne rd3                 ; and spun up for 330 ms on a running motor
        ldx #$ff
        jsr dly                 ; it was off: 330 ms to spin up
.endif
rd3:    bit op
        bpl rd2
        lda #42                 ; recalibrate: out from 42 to the stop, then track 1's phase
        sta cur
        ldy #1
        jsr seek
        jsr al
rd2:    ldy trk
        jsr seek
        lda VIA2                ; the density (bits 5, 6) from op
        eor op
        and #$9f
        eor op
        sta VIA2
        and #$60                ; kr's loop for it: the density switches, the entry's pad
        asl
        rol
        rol
        rol                     ; bits 6, 5 to 1, 0
        tax
        stx zn
        lda dsw0,x
        sta densityswt
        lda dsw1,x
        sta densityswt + 1
        lda dbr,x
        sta bitrateswt + 1
        lda d11,x
        sta densty11sw
        lda dpad,x
        sta pad
        lda op                  ; pdir for pst: op bit 4 clear, a pre-step out (bit 3 clear) or in (set)
        and #$18
        cmp #$10
        bcs pn
        lsr
        lsr
        sbc #0                  ; (C clear) $FF out, $01 in
        .byte $2c               ; bit abs: skips the lda
pn:     lda #0                  ; bit 4 set (every host before this): none
        sta pdir
        jmp ck0
; a late block (lflag 0 at drt: find took a data block, its header missed, as the next sector's): it
; is the last block's sector + 3 if the time since that one's drt is 2.5 to 3.5 slots (T2 not run out),
; the sector is wanted (never one past the track's last: the host wants none), else dropped. Sent as
; rd_perm(s) ^ $70 = rd_perm(s | $40): the host sees the mark; hk is the last header's (stale).
.ifdef RES
        cmdm
hfin:   sta $7c                 ; A 1: the ATN the IRQ would have flagged
        sta $0255               ; the M-E in the command buffer: the DOS's loop runs it first
        lda VIA2                ; the stepper on phase 0: the DOS's init keeps the head there, so it may
        and #3                  ; know the track (quit5's rule, without its phase-2 step); else 0, it
        bne hf1                 ; reads a header
        lda #9
        sta $22
hf1:    lda #0
        tax
        jmp ht0
.else
rsc:    lda #$20
        bit $180d
        bne rx                  ; T2 ran out: over 65 ms
        lda $1809               ; T2H = $FF - e: TH - 1 - e by tb, in [0, TH - TL) for e in [TL, TH)
        sec
        ldx zn
        sbc tb,x
        cmp tw,x
        bcs rx
        ldx pv
        cpx #$33
        bcs rx                  ; s > 17
        lda N3 - $20,x          ; zp,x
        ldx nwant
wl:     dex                     ; want[0] too (the track's last predicted): the host proves it by the link of
        bmi rx                  ; the block before it
        cmp want,x
        bne wl
        inx
        stx hix
        sta pv
        eor #$70
        sta secp
        jmp dr2
rx:     jmp ck0                 ; lflag is 0: disarmed; ck held the dropped block's checksum
.endif
.ifdef RES
wrt = tmo
wr = tmo
.else
wrt:    ldx #8                  ; the header's gap: 8 bytes (o4, ~4 bytes of decode, 7 more: mid-gap), then the block's sync
wg:     bvc wg
        clv
        dex
        bne wg
        lda #$ff
        sta DDRA
        sta DATA
        lda #$ce
        sta PCR                 ; write, 23 to 27 after the byte-ready: zone 3's next (26) is the first
        ldx #5                  ; $FF's or a read-mode one counted as it; no clv here (one cost a byte, R4)
ws:     bvc ws
        clv
        dex
        bne ws
        ldx #256 - NB2
wb:     lda a:BUF2 - (256 - NB2),x ; the 325 GCR bytes: 240 from BUF2 (abs: $00F0 would be zp,x; a page crossed each, 5 cycles)
wb1:    bvc wb1
        clv
        sta DATA
        inx
        bne wb
wc:     lda BUF,x               ; X 0: 85 from BUF
wc1:    bvc wc1
        clv
        sta DATA
        inx
        cpx #325 - NB2
        bne wc
        lda #$55                ; a gap byte, so the last one is clocked out whole
we:     bvc we
        clv
        sta DATA
we1:    bvc we1
        lda #$ee
        sta PCR                 ; read
        lda #0
        sta DDRA
        lsr wfl
        jmp fnd                 ; lflag 0: hit's 1 never reaches nh
; LOAD (ld0, page 6) jumps to want[19..20]: wr is a write's (trk, trkp, nwant, want[0..15] a READ's).
wr:     bit op                  ; LOAD 2's jump: a write never recalibrates (below the stop of some 1541s
        bmi wx                  ; lie stale headers that say track 1, hardware-notes.md 2026-11-28); the host
        jmp w3                  ; recalibrates by a READ
wx:     jmp tmo
.endif
seek:   tya                     ; to track Y from cur: two half-steps (10 ms each) a track, then 41 ms
        sec                     ; to settle. Clobbers all.
        sbc cur
        beq dr
        sty cur
        ldy #1
        bcs s0                  ; in
        ldy #$ff
        eor #$ff
        adc #1                  ; (carry clear)
s0:     sty dir
        asl
        sta tgt                 ; half-steps
hs:     lda VIA2                ; a half-step: the phase (bits 0, 1) + dir
        clc
        adc dir
        eor VIA2
        and #$03
        eor VIA2
        sta VIA2
        ldx #8
        jsr dly
        dec tgt
        bne hs
        ldx #32
dly:    ldy #0                  ; X units of 1280 cycles (0: 256)
d1:     dey
        bne d1
        dex
        bne dly
dr:     rts
.ifndef RES
mof:    lda VIA2                ; motor and LED off
        and #$f3
        sta VIA2
        rts
.endif
ap:     eor VIA2                ; phase A (bits 0, 1), then 41 ms
        and #$03
        eor VIA2
        sta VIA2
        ldx #32
        jmp dly
al:     ldx ph1                 ; between tracks), so a half-step out first, then ph1: 90 degrees each
        dex
        txa
        jsr ap
        lda ph1
        jmp ap
.ifdef RES
; RES: srv5 stays between LOADs. A foreign ATN (the KERNAL's LISTEN/TALK) hands the drive back (hand). The
; hook's probe (DATA alone after a quiet bus, from idle or out; o1 asks only when init's guard knows the
; ROM): CLK held until DATA's release, then deaf (its bus scan, hbus): ATN ignored until 128 quiet polls in
; a row (then idle, motor off later), or DK x 64 polls of a held ATN (then hand: no state ignores a held
; ATN for good). DATA still held after about 3 ms is not the probe (a drive switching on holds it): no deaf.
oat:    bit arm
        bpl hnd
        dex                     ; deaf: 64 polls of a held ATN (o0's X) a step of DK
        bne o1
        dec arm
        bmi o0
hnd:    jmp o0                  ; init's guard makes it JMP hand (an unknown ROM: never hand, srv5 silent)
oa:     tay                     ; A 1 (spf's)
        lda #$04
        bit VIA2
        bne pr0                 ; the motor on (the end-of-LOAD probe, a session's idle)
        ora VIA2
        sta VIA2                ; off: start it now, its spin-up overlaps the host's bus scan and
        sty spf                 ; session
pr0:    lda #$08
        sta PB                  ; CLK held: here
pr1:    dex                     ; X 0: 255 polls, about 3 ms
        beq out                 ; DATA still held: not the probe (motor off, no deaf)
        lda PB
        lsr
        bcs pr1
        lda #$80 + DK
        sta arm                 ; deaf
        bne o0                  ; (o1 releases CLK)
ot:     dec tz
        bne o1
        asl arm                 ; deaf ends (C); a stale bit 0 goes too
        bcc o1
        stx arm                 ; X 0: what deaf left of DK
        jmp idle
.endif
ck0:    lda #RDP0               ; no header seen: the host unperms it to 0 (no track is 0)
        sta ck
        jmp next
.ifdef RES
acc:    lsr arm                 ; an ATN in idle: the host's only right after its handshake
        bcc hnd
        jmp cmd
.endif
iex:    ldx #9                  ; CLK and DATA held: 9 x 256 polls of 15 cycles, about 35 ms
ie1:    lda PB
        and #$85
        cmp #$05
        bne idle
        dey
        bne ie1
        dex
        bne ie1
        beq out                 ; always
out:    jsr mof
o0:     ldx #64
.ifdef RES
        stx tz                  ; deaf ends after 128 quiet polls in a row (about 4.6 ms)
.endif
o1:     lda PB
        tay
        lsr
        lsr
        lsr
        and #$10
        sta PB                  ; ATNA follows ATN, lines released
        tya
        and #$85
        beq oq                  ; quiet
.ifdef RES
        bmi oat                 ; ATN
        cpx #0
        bne o0                  ; not after a quiet bus
        cmp #$ff                ; DATA alone: the probe (init's guard makes it CMP #1)
oac = * - 1
        beq oa
        cmp #$04                ; CLK alone
        bne o0
.else
        cmp #$04                ; CLK alone, after a quiet bus?
        bne o0
        txa
        bne o0
.endif
os:     ldy #8                  ; idle comes here too: a session start in a session is the host's
oc:     lda PB
        and #$85
        cmp #$04
        bne out                 ; out, not o0: from idle the motor is on (out keeps it off)
        dey
        bne oc
        lda #$02
        sta PB                  ; DATA held: seen (Y is 0)
ow:     lda PB
        and #$04
        .ifdef RES
        beq owa
        .else
        beq idle                ; the host let CLK go
        .endif
        dey
        bne ow
        beq out                 ; not within 3.3 ms (a host lost mid-start): DATA released at o1, motor off
oq:     txa
.ifdef RES
        beq ot
.else
        beq o1
.endif
        dex
        bpl o1                  ; always
.ifdef RES
owa:    lda #1                  ; the host's handshake: its next ATN is a command
        sta arm
.endif
idle:   ldx #$ff
        txs                     ; BUF2 below: JSRs from here on stay at the page's top
        lda #0
        sta PB                  ; lines released
        sta lflag
        tax
        tay
i1:     lda PB
        bpl i3
.ifdef RES
        jmp acc
.else
        jmp cmd
.endif
i3:     and #$05
        cmp #$04                ; CLK alone: a session start (the host's every command opens with one)
        beq os
        cmp #$05
        beq iex
.ifdef RES
        cmp #$01                ; DATA alone: the host's probe
        beq io
.endif
i2:     dex
        bne i1
.ifdef RES
        lsr arm                 ; a handshake with no command (a host lost, RESTORE) expires in about 5.6 ms
.endif
        dey
        bne i1
        jsr mof                 ; about 1.5 s quiet: the session ends (motor off), the drive back to a
io:     ldx #0                  ; silent device on ATN: a lost host leaves the bus clean after that. Into
        jmp o1                  ; out with its quiet count done (idle was quiet): a session start that
                                ; races the timeout is still taken
.ifdef RES
        .res BUF - *, 0           ; RES: init's check sums whole ranges (ldtool: the upload covers them)
.endif
pg4e:
.assert pg4e <= BUF, error, "srv5: the code runs into the write buffer"
.ifdef RES
; hand: a foreign ATN (the KERNAL's LISTEN/TALK, a stock or JiffyDOS one). PB 0: ATNA 0, so the ATN
; acknowledge holds DATA (the KERNAL's 1 ms check passes, then it waits for DATA's release with no
; timeout). The head to zone 1 (quit's), the RAM as the DOS's RAM test leaves it, $7C 1 (the IRQ's ATN
; flag: the reset's IFR clear forgets the edge, nothing from $EB25 to the loop writes $7C), the M-E in
; the command buffer; then the DOS's reset past its RAM test. The DOS's loop runs the M-E (error 00),
; then takes the ATN that is still held. An unknown ROM never gets here (hnd stays JMP o0): srv5 stays
; silent, as a lost host leaves it without RES. In the write's tail (BUF): RES has no write path. The M-E
; runs hdx first: device 8 over the jumpers' number the reset read (software may have set 8: M-W $77/$78).
        .org BUF
res6:
hand:   lda #0
        sta PB
        ldy #9
        jsr seek
        ldx #0
        txa
hz:     sta $00,x
        sta $0100,x
        sta $0200,x
        inx
        bne hz
        ldx #htn - 1
hy:     lda ht,x
        sta HT,x
        dex
        bpl hy
        lda #1
        sta $76                 ; the RAM test's leftover (its $6F the M-E's own)
        jmp hfin                ; page 4, not cleared yet (A 1)
ht:
        .org HT
        .byte "M-E", <hdx, >hdx ; M-E hdx: the device number, then $C194, the command's own end (00, OK
                                ; over the reset's 73)
ht0:    sta $0300,x             ; pages 3-7 (this code's own among them)
        inx
        bne ht0
        inc ht0 + 2
        ldy ht0 + 2
        cpy #8
        bne ht0
        ldx #$45
        txs
        jmp $eb25               ; the reset past its RAM test
hdx:    lda #$48                ; TALK 8: the hook runs only on device 8 (hookins: $BA 8), so the drive
        sta $78                 ; srv5 is in answered as 8 (by its jumpers or by software's M-W); boot's
                                ; zero page records overwrite $78, so init cannot read it
        eor #$60
        sta $77                 ; LISTEN 8
        jmp $c194
htn = * - HT
        .org ht + htn
ckb:    .byte 0, 0              ; init's check: ldtool's two bytes that sum the upload to 0, 0
        .res BUF + 325 - NB2 - *, 0
res6e:
.assert res6e <= BUF + 325 - NB2, error, "srv5: hand runs into pst"
.assert HT + htn <= $022b, error, "srv5: hand's blob past the command buffer (the reset fills $022B-$023D)"
.assert <hand = 0, error, "srv5: init's patch of hnd takes hand's low byte as 0"
.endif

; the density's tables in KR_PAGE's gaps (s5map: $799+15, $7bf+9, $7df+9), by density index (rd2's X:
; 0 tracks 31-35, 17 sectors; 1 25-30, 18; 2 18-24, 19; 3 1-17, 21)
        .org KR_PAGE + $99
kg1:
dsw0:   .byte $50, $50, $50, $70
dsw1:   .byte $fe, $fe, $fe, <(readloop11 - (densityswt + 2))
dbr:    .byte <(readloop00 - (bitrateswt + 2)), <(readloop01 - (bitrateswt + 2))
        .byte <(readloop10 - (bitrateswt + 2)), <(readloop11 - (bitrateswt + 2))
kg1e:
        .org KR_PAGE + $bf
kg2:
d11:    .byte $70, $70, $70, $f0
dpad:   .byte $ea, $ea, $ea, $0c
kg2e:
        .org KR_PAGE + $df
kg3:                            ; rsc's window, 256-cycle units: TL 2.5 and TH 3.5 slots, a slot 200 ms /
TH0 .set 156                       ; (NS + 1) to 200 ms / NS (the physical tail gap to VICE's none): 3 slots
TL0 .set 112                       ; 131-138, 2 under 92, 4 over 173
TH1 .set 147                       ; 124-130, 87, 165
TL1 .set 106
TH2 .set 140                       ; 118-123, 82, 157
TL2 .set 100
TH3 .set 128                       ; 107-112, 74, 142
TL3 .set 90
.ifdef RWIN                     ; lab mutation: the window RWIN units later (the test must catch it)
TH0 .set TH0 + RWIN
TL0 .set TL0 + RWIN
TH1 .set TH1 + RWIN
TL1 .set TL1 + RWIN
TH2 .set TH2 + RWIN
TL2 .set TL2 + RWIN
TH3 .set TH3 + RWIN
TL3 .set TL3 + RWIN
.endif
tb:     .byte 256 - TH0, 256 - TH1, 256 - TH2, 256 - TH3
tw:     .byte TH0 - TL0, TH1 - TL1, TH2 - TL2, TH3 - TL3
kg3e:

; pst (from dr2, the last wanted block read, before its send): Shrydar stepping, as Krill's loader does it
; (drivecode1541.s, "Shrydar Stepping", Loader by Krill, BSD-3; the idea Shrydar's): a half-step toward
; the next track, SSD x 256 cycles while the head gains momentum, the second half-step long before the head
; reaches the intermediate magnet, then the block's send (about 20 ms) while the head moves on and settles.
; The next READ of the new track then seeks nothing. The host asks for it (op bit 4 clear, bit 3 the
; direction) only when it knows the next track: a wrong guess costs a normal seek back, never a wrong
; block (cur follows the head). No JSR here: the block is in the stack page. The host must not ask for an
; out-step on track 1 (the stop: cur would leave the head). A write's op keeps bit 4 set (else it
; pre-steps after the read-back). Lab stubs LOADed at BUF (probe5) overwrite pst: a session that ran one
; must not ask for a pre-step. Under VICE the head moves at once: only hardware can show the settle.
        .org BUF + 325 - NB2
pst:    sta dir                 ; A: pdir, not 0 (dr2 checked)
        clc
        adc cur
        sta cur
        ldy #2
ph:     lda VIA2                ; a half-step: the phase (bits 0, 1) + dir
        clc
        adc dir
        eor VIA2
        and #$03
        eor VIA2
        sta VIA2
pw:     lda $1809               ; T2H, $FF at dr2: wait for SSD units (the second pass falls through)
        cmp #$100 - SSD
        bcs pw
        dey
        bne ph
pz:     jmp dr3
.ifdef RES
        .res RCV - *, 0           ; RES: init's check sums whole ranges (ldtool: the upload covers them)
.endif
pste:
.assert pste <= RCV, error, "srv5: pst runs into page 6's receive"

; LOAD (op even, not 0): DATA held, CLK released: ready for the data; -want[16] bytes (0: 256) by rcv to
; want[17..18] + want[16] (the host subtracts), then jmp (want[19..20]). A bad frame got the $FF record before this.
        .org RCV
pg6:
ld0:    ldy want + 16           ; -n (0: 256), the host's
        lda want + 17
        sta rs + 1              ; the address less Y's start, the host's
        lda want + 18
        sta rs + 2
        lda want + 19
        sta rj + 1
        lda want + 20
        sta rj + 2
        lda #$02
        sta PB                  ; ready for the data
; rcv (W2, fast2.md): bytes by the up-link to rs's operand + Y, Y up to 0, then rj. A byte is 4 ATN flips
; (assert, release, assert, release), each a pair on DATA and CLK set by the host's same store; ATNA
; follows each edge (until then the drive's XOR, and the silencers', pull DATA), the pair is read UD after
; the mirror. Unmasked: r1 | r2 << 1 is K | n (K constant: ATN, ATNA, the jumpers), the byte
; (K | n2) ^ hi[n1] (hi and ex's operand from init). hi sits at $xxF0, at or above K: ex never crosses a page.
rcv:
f1:     bit PB
        bpl f1                  ; ATN asserted
        ldx #$10
        stx PB                  ; ATNA
        wait UD
        lda PB
        sta t
f2:     bit PB
        bmi f2                  ; released
        ldx #0
        stx PB
        wait UD
        lda PB
        asl
        ora t
        tax                     ; K | n1
f3:     bit PB
        bpl f3
        lda #$10
        sta PB
        wait UD
        lda PB
        sta u
f4:     bit PB
        bmi f4
        lda #0
        sta PB
        wait UD
        lda PB
        asl
        ora u                   ; K | n2
ex:     eor $ffff,x
rs:     sta $ffff,y
        iny
        bne f1
rj:     jmp $ffff
pg6e:
        .res $06f0 - *
hi:
.assert pg6e = hi, error, "srv5: page 6 is not flush with hi (RCV)"
.assert RCV >= BUF + 325 - NB2, error, "srv5: page 6 runs into the write's tail"

        .org $0100              ; the stack page: init runs once, below boot's body, before any block
ini:
start:  cld
.ifdef RES
; RES: the guard. One Fletcher sum (quit5's fa: t, u) over ckt's ranges: first quit5's 146 ROM bytes (the
; reset's before $EB22: its K1, K2), then every RAM byte srv5 runs or keeps, the upload as fs5 placed it
; (ldtool's ckb makes the whole 0, 0). Then $EB22's entry, stock or 1541-II's JMP $FF49 (quit5's). Only when
; both hold does hnd become JMP hand and the probe get its answer (oac); else srv5 serves this LOAD and the
; hook QUITs (the stock reset). A wrong byte in what srv5 runs or keeps, in its placement (the rest of RAM
; is the DOS's, never srv5's: hand and quit clear it) or in ckt fails the sum. Not covered: this code itself,
; up to the decision, is the trust root. A wrong byte there can still end resident with a damaged table (the
; read path's checks then fail the track and the stock LOAD takes over) or jam the drive. Past $0180: in the
; hook's split upload boot.s's body is done by now (fs5 never returns to it).
        lda #0
        sta arm
        sta spf
        sta t
        sta u
        sta ex + 1              ; fs5's by the jumpers (built again below): out of the sum
        sta ex + 2
        ldx #CKN * 3 - 3
ga:     lda ckt,x
        sta gp + 1
        lda ckt + 1,x
        sta gp + 2
        ldy ckt + 2,x           ; base + Y, Y n to 1 (0: base + 0, then 255 to 1)
gp:     lda $ffff,y
        clc
        adc t
        sta t
        clc
        adc u
        sta u
        dey
        bne gp
        dex
        dex
        dex
        bpl ga
        lda t
        ora u
        bne gx
        ldx #2
gs:     lda $eb22,x             ; stock: LDX #$45, TXS
        cmp gtb + 1,x
        bne g2
        dex
        bpl gs
        bmi gk
g2:     ldx #2
g3:     lda $eb22,x             ; 1541-II: JMP $FF49 and what it runs
        cmp gtj,x
        bne gx
        dex
        bpl g3
        ldx #6
g4:     lda $ff49,x
        cmp gtb,x
        bne gx
        dex
        bpl g4
gk:     inx                     ; X $FF: 0, hand's low byte
        stx hnd + 1
        inx
        stx oac                 ; the probe answered (CMP #1)
        lda #>hand
        sta hnd + 2             ; JMP hand
gx:
.endif
        lda $1c0b
        ora #$01
        sta $1c0b               ; ACR: port A latched at byte-ready
        lda #$ee
        sta PCR                 ; read mode, byte-ready to V
        lda #0
        sta DDRA
        lda $180b
        and #$df
        sta $180b               ; VIA1 ACR: T2 counts cycles
        lda #$ff
        sta $1808               ; T2's low latch
        lda #RDP0
        sta ck
        lda BTRK                ; the DOS's track for drive 0, aligned with the phase now
        sta cur
        lsr                     ; C: odd (track 1's phase); even: 2 half-steps off
        lda VIA2
        and #$03
        bcs ia
        eor #$02
ia:     sta ph1
        ldy cur
        bne i0
        lda #42                 ; the DOS never knew: recalibrate, ph1 a guess (the host has the DOS
        sta cur                 ; read first: fast2.md)
        iny
        jsr seek
        jsr al
i0:     lda PB                  ; K: the bits a pair's read carries besides the data (ATN, ATNA, the
        and #$60                ; jumpers, from r1 and r2 << 1); hi[n] = n << 4 ^ K cancels them
        sta t
        asl
        ora t
        ora #$90
        sta t
        ldx #15
ih:     txa
        asl
        asl
        asl
        asl
        eor t
        sta hi,x
        dex
        bpl ih
        lda #<hi                ; ex indexes by K | n1
        sec
        sbc t
        sta ex + 1
        lda #>hi
        sbc #0
        sta ex + 2
        jmp idle                ; not out (motor off): boot.s started the motor, idle stops it after about
                                ; 1.5 s without a session, so the first READ needs no spin-up. The host
                                ; must not raise ATN between the stream and the session (idle takes it
                                ; as a command, out would ignore it)
.ifdef RES
gtj:    .byte $4c, $49, $ff
gtb:    .byte $78, $a2, $45, $9a, $4c, $25, $eb ; $FF49-$FF4F (1541-II); $EB22-$EB24 stock: gtb + 1..3
iniend:
.assert iniend <= $01f0, error, "srv5: init runs into the stack"
; ckt: init's ranges, (base, n) as gp reads them, the last first. In the command buffer (CMDB: free until the
; first command, after init). ldtool checks that the upload writes every byte of them.
        .org CMDB
ckt:    .word $06ff             ; $0700-$07FE: this table, kr's page tables, kg1-3
        .byte 255
        .word $05ff             ; $0600-$06EF: hand, its blob, ckb, pst, page 6 (hi: built again)
        .byte 240
        .word $0500             ; pages 5 to 2 (0: 256)
        .byte 0
        .word $0400
        .byte 0
        .word $0300
        .byte 0
        .word $0200
        .byte 0
        .word $00ff             ; init
        .byte <(iniend - $0100)
        .word $003f             ; $40 to the loop's end (zend)
        .byte <(zend - $40)
        .word $0003             ; $04 (kr's first table byte) to $3D: t, u are the sum
        .byte <(t - 4)
        .word $ff0f             ; quit5's: $FF10-$FF1F, then (first) $EAA0-$EB21
        .byte 16
        .word $ea9f
        .byte $82
CKN = (* - ckt) / 3
        .res CMDB + 34 - *, 0
ckte:
.assert CKN = 11 && ckte = CMDB + 34, error, "srv5: ckt"
.else
iniend:
.assert iniend <= $0180, error, "srv5: init runs into boot's body"
.endif
