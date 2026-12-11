; wr2: write one sector with the GCR encoded on the fly, cycle-locked, no output buffer.
;
; Drive memory while we own it (the DOS is gone; leave by reset):
;   $0000-$00FF  TA  = c>>2                (o0; zp,x lookup)
;   $0100-$01FF  the frame ring: $07, d0..d254, read with PLA (SP is pointer and loop counter)
;   $0200 U4 = c>>4   $0300 P = (c&3)<<6 | c>>8   $0400 Q = (c&15)<<4 | c>>6
;   $0500 L6 = (c&63)<<2   $0600 TH = c&255     (c: the ten-bit GCR code of a byte)
;   $0700 this code (one page: every branch stays in it, no page-cross cycles)
; Per group of 4 bytes b0..b3:   o0 = TA[b0]            o1 = P[b0]&$C0 | U4[b1]
;   o2 = Q[b1]&$F0 | Q[b2]&$0F   o3 = L6[b2] | P[b3]&$03   o4 = TH[b3]
; the masked ORs as a bit merge: ((a ^ t) & m) ^ t.
;
; Timing. Bit clock and CPU share the 16 MHz crystal: a byte is exactly 26/28/30/32 cycles
; (zones 3..0), so after the sync the group loop runs open-loop at exactly five byte times,
; and every STA lands a fixed distance after its byte-ready. Each segment (STA to STA) has a
; slide: BCC (carry is clear all loop long) into three NOPs, the offset patched per zone:
; 3 / 5 / 7 / 9 cycles. Segment cycles at 26: 23, 30, 27, 27, 23 = 130.
; The first group's o0 is computed before the last sync byte and stored on its byte-ready;
; the tail (d255, checksum, 0, 0: five GCR bytes the caller precomputes) is polled.
VIA2 = $1c00
DATA = $1c01
DDRA = $1c03
PCR  = $1c0c
TA   = $00
U4   = $0200
P    = $0300
Q    = $0400
L6   = $0500
TH   = $0600

.macro slide lbl
lbl:    bcc *+2                 ; operand patched: 0..3 NOPs run
        nop
        nop
        nop
.endmacro

        .org $0700
start:  sei
        ldx #$ff
        txs
        lda VIA2
        ora #$04
        sta VIA2                ; motor on
        lda #$ee
        sta PCR                 ; read mode, byte-ready to V
find:   bit VIA2
        bmi find
        lda DATA
        clv
        ldx #9
hd:     bvc hd
        clv
        lda DATA
        cmp hdr,x               ; hdr is stored reversed: counting down saves the cpx
        bne find
        dex
        bpl hd
        ldx #9
gap:    bvc gap
        clv
        dex
        bne gap
        ldx #$ff
        stx DDRA
        lda #$ce                ; PCR is $EE (ours): write mode is a constant, not a read-modify-write
        sta PCR
        stx DATA                ; sync
        pla                     ; b0 of group 0 ($07)
        tax
        lda TA,x                ; o0, held for the last sync byte-ready
        ldy #5
        clc
        clv
sy:     bvc sy
        clv
        dey
        bne sy
        sta DATA                ; o0 of group 0: lands s cycles after the last sync byte-ready
        bcc seg1                ; (3) taken, as the loop's back-branch: group 0 times like the rest

; The open-loop body. Cycles per segment (STA to STA) at zone 26, slides at 3:
;   seg1 30 (with the back-branch), seg2 27, seg3 27, seg4 23, seg0 23 = 130 = 5 x 26.
; Each STA's offset from its byte-ready, relative to o0's s: 0, +4, +5, +6, +3, back to 0;
; s is about 11..13 (bvc latency + clv/dey/bne + sta), so every store lands in its window.
seg1:   pla                     ; 4  b1
        tay                     ; 2
        lda U4,y                ; 4
        eor P,x                 ; 4  x = b0
        and #$3f                ; 2
        eor P,x                 ; 4
        slide z1                ; 3
        sta DATA                ; 4  o1
        pla                     ; 4  b2
        tax                     ; 2
        lda Q,y                 ; 4
        eor Q,x                 ; 4
        and #$f0                ; 2
        eor Q,x                 ; 4
        slide z2                ; 3
        sta DATA                ; 4  o2
        pla                     ; 4  b3
        tay                     ; 2
        lda L6,x                ; 4
        eor P,y                 ; 4
        and #$fc                ; 2
        eor P,y                 ; 4
        slide z3                ; 3
        sta DATA                ; 4  o3
        lda TH,y                ; 4
        nop                     ; 12 (six NOPs: room for more work later)
        nop
        nop
        nop
        nop
        nop
        slide z4                ; 3
        sta DATA                ; 4  o4
seg0:   tsx                     ; 2  SP = $FF once all 256 ring bytes are pulled
        cpx #$ff                ; 2  C = 0 except on the exit, so the slides stay armed
        beq tail                ; 2 (3 taken)
        pla                     ; 4  b0
        tax                     ; 2
        lda TA,x                ; 4
        slide z0                ; 3
        sta DATA                ; 4  o0
        bcc seg1                ; 3

; Exit: beq took one cycle more; lda/bit/nop make the first tail byte land where o0 would.
tail:   lda k                   ; 4
        bit $00                 ; 3
        nop                     ; 2
        slide zt                ; 3
        sta DATA                ; 4  k[0]
        ldx #1
t1:     clv                     ; the rest polled: d255.., checksum, 0, 0, two gap bytes
t1w:    bvc t1w
        lda k,x
        sta DATA
        inx
        cpx #7
        bne t1
        clv
t2:     bvc t2                  ; the last gap byte is in the shifter
        lda #$ee
        sta PCR                 ; read mode
        lda #0
        sta DDRA
        inc done
        jmp *
hdr:    .res 10                 ; the header to write after (10 raw GCR bytes, last first)
k:      .res 5                  ; the last group (d255, checksum, 0, 0) encoded
        .byte $55, $55          ; two gap bytes
done:   .byte 0
end:
.assert end - start <= 256, error, "wr2 must fit one page"
