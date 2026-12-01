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
wk    = $29                     ; byte-readies from the header's o4 to the write's sync (per bit rate)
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

        .org $0080
        .include "krloop.inc"
.assert zend <= BTRK, error, "srv5: the loop runs into BTRK"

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
fs1:    lda DATA
        clv
h0:     bvc h0
        clv
        lda DATA
        cmp #$52                ; a header?
        bne find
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
fnd:    jmp find
hit:    sta secp
        stx hix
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
        ldx hix                 ; the sector out of the set: the last one into its slot
        ldy nwant
        lda want-1,y
        sta want-1,x
        dec nwant
        ldx #0
        txs                     ; the send's PLAs: $0101.. (d254..d0), then $0100 (d255)
        jmp sgo
pg2e:
.assert pg2e <= $0300, error, "srv5: page 2"
.assert >w0 = >pad, error, "srv5: entry branches cross a page"

        .org $0300              ; the send and the command: one page, no branch crosses one
pg3:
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

; a command: the preamble, 26 bytes by rcv, busy, the check. A bad one gets the $FF record.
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
        bcc c4
        jmp rng                 ; op bit 0: READ
c4:     jmp ld0                 ; else LOAD
bad:    jmp tmo                 ; ck is RDP0 (the last send ended at ck0): the host reads 0, no header
w3:     lda #$10
        bit VIA2
        beq bad                 ; PB4 low: write-protected (the DOS checks it in software; so do we)
        lsr
        sta PB                  ; busy
        lda #1
        sta nwant               ; one wanted header, whatever the frame says
        lda #$80
        sta wfl
        ldx #$ff                ; rd0's spin-up
        jmp rng
pg3e:
.assert pg3e <= $0400, error, "srv5: page 3"

        .org $0400
pg4:
rng:    ldy nwant               ; READ: nwant 1-21, trk 1-42, else the $FF record (trkp, want: no header matches)
        dey
        cpy #21
        bcs rbad
        ldy trk
        dey
        cpy #42
        bcc rd0
rbad:   jmp tmo
rd0:    lda VIA2                ; motor and LED on
        ora #$0c
        cmp VIA2
        sta VIA2
        beq rd3
        jsr dly                 ; they were off: X is $FF from the check, 330 ms to spin up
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
        lsr
        lsr
        lsr
        lsr
        lsr
        tax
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
        lda dwk,x
        sta wk
        jmp ck0
dsw0:   .byte $50, $50, $50, $70
dsw1:   .byte $fe, $fe, $fe, <(readloop11 - (densityswt + 2))
dbr:    .byte <(readloop00 - (bitrateswt + 2)), <(readloop01 - (bitrateswt + 2))
        .byte <(readloop10 - (bitrateswt + 2)), <(readloop11 - (bitrateswt + 2))
d11:    .byte $70, $70, $70, $f0
dpad:   .byte $ea, $ea, $ea, $0c
dwk:    .byte 8, 8, 8, 8            ; the sync from about the gap's 5th byte (o4, ~4 bytes of decode, 7 more): mid-gap
wrt:    ldx wk                  ; the header's gap: wk bytes, then the block's sync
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
        jmp find
; LOAD (ld0, page 6) jumps to want[19..20]: wr is a write's (trk, trkp, nwant, want[0..15] a READ's).
wr:     bit op                  ; LOAD 2's jump: a write never recalibrates (below the stop of some 1541s
        bmi wx                  ; lie stale headers that say track 1, hardware-notes.md 2026-11-28); the host
        jmp w3                  ; recalibrates by a READ
wx:     jmp tmo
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
ck0:    lda #RDP0               ; no header seen: the host unperms it to 0 (no track is 0)
        sta ck
        jmp next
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
ix:     jmp idle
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
idle:   ldx #$ff
        txs                     ; BUF2 below: JSRs from here on stay at the page's top
        lda #0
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
pg4e:
.assert pg4e <= BUF, error, "srv5: the code runs into the write buffer"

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
        jmp out
iniend:
.assert iniend <= $0180, error, "srv5: init runs into boot's body"
