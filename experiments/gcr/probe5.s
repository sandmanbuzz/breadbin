; probe5: a raw track map for srv5's write margin (fast2.md, W1 open item R4). LOAD 1 puts it at BUF and
; jumps to idle; a READ puts the head on the track at its density; LOAD 2 jumps here. From the next sync,
; 42 entries of 6 bytes, one per sync: the sync's length (9-cycle polls), the first GCR byte after it,
; the 3rd and 4th (a header's sector), then the bytes up to the next sync, the 4 above included (16 bits).
; Zone 1 has 21 sectors: 42 syncs, one revolution. The map goes out as a block (d_i at $01FF - i) with
; nwant 0, so the send ends in idle. Defines: SGO (srv5's send). SECP and NWANT are srv5's equates (the
; test checks them against srv5.s).
.include "kr_tabs.inc"
SECP  = $01
NWANT = KR_PAGE + 3
PB   = $1800
VIA2 = $1c00
DATA = $1c01
MAP  = $0100
N    = 42

        .org $0600
start:  lda #$08
        sta PB                  ; busy (CLK held), as w3: a LOAD leaves CLK released, the host's "ready"
        lda VIA2                ; motor and LED on: the READ before the jump spun it up, but idle's 1.5 s
        ora #$0c                ; quiet turns them off and a slow host (VICE's monitor) can be slower
        sta VIA2
on:     ldx #0
p0:     lda VIA2                ; out of the sync we may be in, into the next one
        bpl p0
p1:     lda VIA2
        bmi p1
ent:    ldy #0
        lda DATA                ; as srv5's fs1, read in the sync, then V cleared
        clv                     ; in the sync, as srv5's fs1: no byte-ready there, and the first one after
s1:     iny                     ; it can come before the stores below (the real drive: o0 missed)
        lda VIA2                ; the sync's length
        bpl s1
        tya
        sta MAP,x
b0:     bvc b0
        clv
        lda DATA
        sta MAP+1,x             ; o0: $52 a header, $55 a data block
b1:     bvc b1
        clv
        lda DATA                ; o1 read, unused: the real drive's latch serves o2 only after it
b2:     bvc b2
        clv
        lda DATA
        sta MAP+2,x             ; o2, o3: a header's sector
b3:     bvc b3
        clv
        lda DATA
        sta MAP+3,x
        lda #4
        sta MAP+4,x
        lda #0
        sta MAP+5,x
c0:     lda VIA2                ; bytes to the next sync: about 20 cycles a byte, 29 on a carry; V
                                ; stays latched, so a byte late to its clv is counted, not lost
        bpl cs
        bvc c0
        clv
        inc MAP+4,x
        bne c0
        inc MAP+5,x
        bne c0                  ; always
cs:     txa
        clc
        adc #6
        tax
        cpx #6*N
        bne ent
        lda #0
        sta NWANT               ; the send ends in idle
        tax
        txs                     ; the send's PLAs from $0101; d255 is $0100
        lda #$21                ; RDP0: sector 0 to the host
        sta SECP
        jmp SGO
.assert * <= RCV, error, "probe5: past the write's tail (srv5's RCV)"
