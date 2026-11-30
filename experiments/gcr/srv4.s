; srv4: the resident v2 server (fast2.md path step 4). Loaded by boot.s after gen_rd built rd's tables;
; owns the drive until QUIT (a reset back to the DOS). ATN link only (srv.s ATNL's send).
;
; States.
;   out:  outside a session. ATNA follows ATN, so ordinary IEC to other devices passes (this drive is
;         absent, as a silenced one is); the motor is off. A session starts when the host holds CLK
;         alone (ATN, DATA released) after 64 polls of an idle bus (about 2.2 ms; ordinary IEC asserts
;         ATN with CLK, and inside a transfer the bus is never idle that long), seen in 8 polls: the
;         server holds DATA, the host lets CLK go (within about 3.3 ms, or back to out), the server lets
;         DATA go.
;   idle: in a session. Lines released. ATN asserted: a command. CLK and DATA held, ATN released, for
;         about 33 ms (the silencers' exit signal, which lasts more than 42 ms): back to out. CLK alone:
;         a session start again (out's handshake, without its quiet wait; one that fails goes to out,
;         motor off). About 1.5 s with nothing: out (the motor off, the quiet wait counted as done: a
;         start racing the timeout is taken), so a host lost between commands leaves the bus clean; the host
;         opens every command and the exit with a session start, and needs no clock of the drive's.
;         (A host lost inside a record leaves the send waiting on ATN: the next ATN traffic is clocked
;         through it until the set ends. Not covered: the C64's reset line resets the drive too.)
; Command: the preamble (one flip pair, no data: the first assert after quiet meets a silenced 1541 in
; its blind timeout path, and the release restarts its timer), then 26 bytes, each four flips (assert,
; release, assert, release) carrying (DATA, CLK) from bit 7 down, a line held is 1, read 24 to 31 cycles
; after the flip (a silenced 1541's ATN acknowledge lasts up to 13, plus rise). The host keeps flips 90
; cycles apart or more and polls for ready no sooner than 200 after the last. Bytes: op, trk, trkp
; (rd_perm), nwant (1-21), want[21] (rd_perm), check (SEED and all 26 XOR to 0: an all-zero frame is
; bad, not a QUIT). op: 0 QUIT; else bits 0-4 1 (READ), bits 5-6 the density (the host knows the zone),
; bit 7 recalibrate first (from 42 to the stop). trk is the drive's count (the host's Seeker keeps the
; offset to the physical track), trkp the physical track the headers must say.
; op even (not 0): LOAD. trk/trkp an address (low, high), nwant n (0: 256), want[0..1] where to jump
; after: the drive releases CLK and holds DATA (ready; a bad frame's $FF record has DATA released), the
; host sends n bytes with the command's flips, the drive stores them and jumps (idle: a plain load).
; READ: busy (CLK held), motor on (330 ms more if it was off), seek, then each wanted sector as its
; header comes round, sent as srv ATNL does (sector, d254..d0, d255, the data checksum, the header's
; checksum: 259 bytes; the host compares the last with s ^ t ^ the disk ID); then idle. A command
; failing the XOR or out of range (nwant 1-21, trk 1-42; trkp and want are not checked: they match no header), no
; sync for about 0.7 s, a header of another track, or 199 syncs with no wanted header: one record with
; sector $FF (rd_unperm 103: no sector) whose checksum byte is the last header's track since the last
; send (RDP0, which the host reads as 0: none), then idle. The host drops the rest of the set.
; The send is one loop of PLAs over the stack page: pass 1 the sector and d254..d0 (rdloop leaves them
; there), then TSX tells it is $FF and pass 2 sends d255 (stored over $0100), ck and hk. No JSR
; between ready and the ack: a push would land on d255 or d0.
; Recal: 82 half-steps out from an odd track end 2 half-steps off the stop's phase, so the next seek
; lands a track off; init derives ph1 (track 1's phase) from the DOS's track (BTRK, $22 saved by
; boot.s) and VIA2's phase, and after every recal `al` forces ph1 and settles. BTRK 0 (the DOS never
; read): ph1 is a guess; the host has the DOS read a block before it boots srv4.
; The reader's and the seek's code sits in rd's table holes (gen_tabs.rd_holes): k0..k7, asserted per hole.
; Memory: zero page the send and receive code ($09-$DF) and the command ($E0-$F9), ph1, ho1, hk at
; $FA-$FC, BTRK at $FD; page 2 the reader; $078F-$07FF the states; init in the stack page (gen_rd's,
; dead), run once.
.setcpu "6502X"
.include "rdtabs.inc"
VIA2 = $1c00
DATA = $1c01
DDRA = $1c03
PCR  = $1c0c
PB   = $1800
BTRK = $fd                      ; boot.s keeps the DOS's track there

v     = $00
secp  = $01
o2    = $02
o3    = $03
cur   = $04                     ; the head's track
hcnt  = $05
dir   = $06
tgt   = $07
ck    = $08                     ; the 258th byte: the data checksum, or (the $FF record) the last header's track
ph1   = $fa                     ; the stepper phase that holds the head at track 1 (the stop)
ho1   = $fb
hk    = $fc                     ; the 259th byte: the matched header's checksum (rd_perm), the host compares
SEED  = $a5                     ; the command's XOR: an all-zero frame is not a QUIT
d255  = $0100                   ; rdloop stores d255 straight over the block id: the 256th PLA
op    = $e0                     ; the command: op, trk, trkp, nwant, want[21], check
trk   = $e1
trkp  = $e2
nwant = $e3
want  = $e4
WANT_MAX = 21
CMDN  = 26

        .org $0009
zstart:
.macro pairs4
.local p0, p1, p2, p3
p0:     bit PB                  ; ATN asserted?
        bpl p0
        sta PB                  ; b1, b3; ATNA
        lsr
        lsr
        lsr
        lsr
p1:     bit PB                  ; released?
        bmi p1
        sta PB                  ; b5, b7
        txa
        asl
        ora #$10
p2:     bit PB
        bpl p2
        sta PB                  ; b0, b2; ATNA
        lsr
        lsr
        lsr
        lsr
p3:     bit PB
        bmi p3
        sta PB                  ; b4, b6
.endmacro
sgo:    lda secp
        tax
        ora #$10
        ldy #0
        sty PB                  ; ready: CLK released
        beq lpa                 ; always; no jsr: it would push over d255 ($0100) and d0 ($01FF)
lp:     pla
        tax
        ora #$10
lpa:    pairs4                  ; pass 1: the sector, d254 .. d0 (256); pass 2: d255, ck, hk (259 in all)
        dey
        bne lp
        tsx                     ; $FF after pass 1, $02 after pass 2
        bpl ak
        lda ck
        sta $0101               ; over d254, sent: the 258th byte is the 2nd PLA of pass 2
        lda hk
        sta $0102               ; over d253: the 259th
        ldy #3
        bne lp                  ; always
ak:     lda #$18                ; busy: CLK held, ATNA for the ack
e0:     bit PB
        bpl e0
        sta PB
        lda #$08
e1:     bit PB                  ; ATN released: ATNA clear
        bmi e1
        sta PB
        jmp ck0                 ; every send ends there: ck is RDP0 until a header sets it

; rb: one command byte into A; two bits a flip, read 24 to 31 cycles after it (jsr+rts the wait).
; Y counts byte pairs of flips; X kept.
rb:     ldy #2
r1:     bit PB
        bpl r1
        lda #$10
        sta PB                  ; ATNA
        jsr dl
        lda PB
        lsr                     ; DATA
        rol v
        lsr
        lsr                     ; CLK
        rol v
r2:     bit PB
        bmi r2
        lda #0
        sta PB
        jsr dl
        lda PB
        lsr
        rol v
        lsr
        lsr
        rol v
        dey
        bne r1
        lda v
dl:     rts
; a command: the preamble, 26 bytes, busy, the check. A bad one gets the $FF record.
cmd:    lda #$10
        sta PB                  ; the preamble: ATNA
c0:     bit PB
        bmi c0
        lda #0
        sta PB
        tax
c1:     jsr rb
        sta op,x
        inx
        cpx #CMDN
        bne c1
        lda #$08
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
        jmp ($fffc)             ; QUIT: the DOS's reset
c3:     jmp x12                 ; op bit 0: READ (rng), else LOAD
bad:    jmp tmo                 ; ck is RDP0 (the last send ended at ck0): the host reads 0, no header
zend:
.assert zend <= op, error, "srv4: zero page code runs into the command"

        .org $0200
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
tmo:    lda #0                  ; no sync, no wanted header, a bad command: a $FF record, then idle
        sta nwant
        tax
        txs
        dex
        stx secp
        jmp sgo
fs1:    lda DATA
        clv
h0:     bvc h0
        clv
        lda DATA
        cmp #$52                ; a header?
        bne find
h1:     bvc h1                  ; o1: half of the header checksum (hk)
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
        and #$03                ; A is o3
        tax
        lda T6,x
        sec
        adc T7,y                ; rd_perm(track)
        sta ck                  ; the $FF record's checksum: the last header's track (the host unperms it)
        cmp trkp
        bne tmo                 ; another track: the host learns where the head is, at once
        lda o2
        and #$0f
        tax
        lda T4,x
        ldx o3
        eor T5,x                ; rd_perm(sector)
        ldx nwant
sl:     cmp want-1,x
        beq hit
        dex
        bne sl
        beq find
hit:    jmp hk0
rdl:
        .include "rdloop.inc"
        jmp sgo
end:
.assert end <= $0300, error, "srv4: the page runs into the tables"

; The rest lives in the decode tables' holes (gen_tabs.rd_holes; filled after gen_rd ran) and above
; them, chained by jumps.
        .org HOLE0
k0:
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
        jmp hs
dr:     rts
mof:    lda VIA2                ; motor and LED off
        and #$f3
        sta VIA2
        rts
k0e:
.assert k0e <= HOLE0E, error, "srv4: k0"

        .org HOLE1
k1:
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
        rts
k1e:
.assert k1e <= HOLE1E, error, "srv4: k1"

        .org HOLE2
k2:
rd2:    ldy trk
        jsr seek
        lda VIA2                ; the density (bits 5, 6) from op
        eor op
        and #$9f
        eor op
        sta VIA2
        jmp ck0
k2e:
.assert k2e <= HOLE2E, error, "srv4: k2"

        .org HOLE3
k3:
rd0:    lda VIA2                ; READ
        ora #$0c
        cmp VIA2
        sta VIA2                ; motor and LED on
        beq rd1
        jsr dly                 ; they were off: X is $FF from the check, 330 ms to spin up
rd1:    jmp rd3
k3e:
.assert k3e <= HOLE3E, error, "srv4: k3"

        .org HOLE4
k4:
rd3:    bit op
        bpl rd4
        lda #42                 ; recalibrate: out from 42 to the stop, then track 1's phase
        sta cur
        ldy #1
        jsr seek
        jsr al
rd4:    jmp rd2
k4e:
.assert k4e <= HOLE4E, error, "srv4: k4"

        .org HOLE5
k5:
iex:    ldx #9                  ; CLK and DATA held: 9 x 256 polls of 15 cycles, about 35 ms
ie1:    lda PB
        and #$85
        cmp #$05
        bne ix
        dey
        bne ie1
        dex
        bne ie1
        jmp out
k5e:
.assert k5e <= HOLE5E, error, "srv4: k5"

        .org HOLE6              ; in iex's branch range
k6:
ix:     jmp idle
ap:     eor VIA2                ; phase A (bits 0, 1), then 41 ms
        and #$03
        eor VIA2
        sta VIA2
        ldx #32
        jmp dly
k6e:
.assert k6e <= HOLE6E, error, "srv4: k6"

        .org HOLE7              ; track 1's phase after the stop. 82 half-steps leave the phase 2 off
k7:                             ; ph1 (180 degrees: no pull either way, on hardware the head can stay
al:     ldx ph1                 ; between tracks), so a half-step out first, then ph1: 90 degrees each
        dex
        txa
        jsr ap
        lda ph1
        jmp ap
ck0:    lda #RDP0               ; no header seen: the host unperms it to 0 (no track is 0)
        sta ck
        jmp next
k7e:
.assert k7e <= HOLE7E, error, "srv4: k7"

        .org HOLE8
k8:
hk0:    sta secp                ; a wanted header: take it out of the set, hk from o1 and o2
        ldy nwant
        lda want-1,y
        sta want-1,x
        dec nwant
        ldy ho1
        lda T2,y
        jmp hk1
k8e:
.assert k8e <= HOLE8E, error, "srv4: k8"

        .org HOLE9
k9:
hk1:    ldx o2
        eor T3,x
        sta hk
        jmp rdl
k9e:
.assert k9e <= HOLE9E, error, "srv4: k9"
        .org HOLE10
k10:
rng:    ldy nwant               ; Y: dly sets it, rd3 and rd2 load their own
        dey
        cpy #21
        bcc rn1
rbad:   jmp tmo
k10e:
.assert k10e <= HOLE10E, error, "srv4: k10"
        .org HOLE11
k11:
rn1:    ldy trk
        dey
        cpy #42
        bcs rbad
        jmp rd0                 ; X $FF from the check: rd0's spin-up
k11e:
.assert k11e <= HOLE11E, error, "srv4: k11"
; LOAD (op even, not 0): DATA held, CLK released: ready for the data; nwant bytes (0: 256) by rb to
; trk/trkp (low, high), then jmp (want). A bad frame got the $FF record before this (DATA released).
        .org HOLE12
k12:
x12:    lsr                     ; A is op
        bcs jr                  ; READ
        lda #$02
        sta PB                  ; ready for the data
        bcc ld1                 ; always
k12e:
.assert k12e <= HOLE12E, error, "srv4: k12"
        .org HOLE13
k13:
ld1:    jsr rb                  ; Y 0 after it
        sta (trk),y
        inc trk
        jmp ld2
k13e:
.assert k13e <= HOLE13E, error, "srv4: k13"
        .org HOLE14
k14:
ld2:    bne ld3
        inc trkp
ld3:    dec nwant
        bne ld1
        beq lx                  ; always
k14e:
.assert k14e <= HOLE14E, error, "srv4: k14"
        .org HOLE15
k15:
lx:     jmp (want)              ; idle, or code just loaded
k15e:
.assert k15e <= HOLE15E, error, "srv4: k15"
        .org HOLE17
k17:
jr:     jmp rng                 ; READ: nwant 1-21, trk 1-42, else the $FF record (trkp and want: no header matches)
k17e:
.assert k17e <= HOLE17E, error, "srv4: k17"

        .org $078f              ; after the tables; gen_rd's H block is dead by now
hi:
out:    jsr mof
o0:     ldx #64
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
        cmp #$04                ; CLK alone, after a quiet bus?
        bne o0
        txa
        bne o0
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
        beq idle                ; the host let CLK go
        dey
        bne ow
        beq out                 ; not within 3.3 ms (a host lost mid-start): DATA released at o1, motor off
oq:     txa
        beq o1
        dex
        bpl o1                  ; always
idle:   lda #0
        sta PB                  ; lines released
        tax
        tay
i1:     lda PB
        bpl i3
        jmp cmd
i3:     and #$05
        cmp #$04                ; CLK alone: a session start (the host's every command opens with one)
        beq os
        cmp #$05
        bne i2
        jmp iex
i2:     dex
        bne i1
        dey
        bne i1
        jsr mof                 ; about 1.5 s quiet: the session ends (motor off), the drive back to a
        ldx #0                  ; silent device on ATN: a lost host leaves the bus clean after that. Into
        jmp o1                  ; out with its quiet count done (idle was quiet): a session start that
                                ; races the timeout is still taken
hiend:
.assert hiend <= $0800, error, "srv4: hi leaves the drive's RAM"

        .org $0100              ; gen_rd's page, dead once it has run (boot's body is above it)
ini:
start:  cld
        lda $1c0b
        ora #$01
        sta $1c0b               ; ACR: port A latched at byte-ready
        lda #$ee
        sta PCR                 ; read mode, byte-ready to V
        lda #0
        sta DDRA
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
i0:     jmp out
iniend:
.assert iniend <= $0180, error, "srv4: init runs into boot's body"
