; GCR encoder for the 1541 drive side (fast-GCR lab, spike 1; docs/design/fast-io.md 18.19).
; Our own code, written from the public description of the format (four bytes become five GCR
; bytes; the nibble table is the common one, as in cc1541, MIT). Input: 260 bytes at IN (marker,
; 256 data, checksum, 0, 0); output: 325 GCR bytes at OUT. 65 groups = 5 blocks of 13 groups
; (52 bytes in, 65 out): an index register cannot span 260 bytes, so a block is copied to a
; work page, encoded there, and copied out. Legal opcodes only, so py65 can time it
; (tools/test_gcr_drive.py). Baseline: correctness first, then cycles.
        .setcpu "6502"
IN      = $0300
OUT     = $0600
WIN     = $0480                 ; work page: the block's input (52 bytes)
WOUT    = $04c0                 ; and its output (65 bytes)
q       = $f0                   ; the eight nibbles of a group (zero page)
ip      = $f8                   ; input pointer
op      = $fa                   ; output pointer
blk     = $fc

        .org $0a00
enc:    lda #<IN
        sta ip
        lda #>IN
        sta ip+1
        lda #<OUT
        sta op
        lda #>OUT
        sta op+1
        lda #5
        sta blk
@blk:   ldy #51                 ; the block in
@ci:    lda (ip),y
        sta WIN,y
        dey
        bpl @ci
        ldx #0                  ; x: input index, y: output index
        ldy #0
@grp:   lda WIN,x
        pha
        lsr a
        lsr a
        lsr a
        lsr a
        sta q+0
        pla
        and #$0f
        sta q+1
        lda WIN+1,x
        pha
        lsr a
        lsr a
        lsr a
        lsr a
        sta q+2
        pla
        and #$0f
        sta q+3
        lda WIN+2,x
        pha
        lsr a
        lsr a
        lsr a
        lsr a
        sta q+4
        pla
        and #$0f
        sta q+5
        lda WIN+3,x
        pha
        lsr a
        lsr a
        lsr a
        lsr a
        sta q+6
        pla
        and #$0f
        sta q+7
        ldx q+0                 ; o0 = TA[q0] | TB[q1]
        lda TA,x
        ldx q+1
        ora TB,x
        sta WOUT,y
        lda TC,x                ; o1 = TC[q1] | TD[q2] | TE[q3]
        ldx q+2
        ora TD,x
        ldx q+3
        ora TE,x
        sta WOUT+1,y
        lda TF,x                ; o2 = TF[q3] | TG[q4]
        ldx q+4
        ora TG,x
        sta WOUT+2,y
        lda TH,x                ; o3 = TH[q4] | TI[q5] | TJ[q6]
        ldx q+5
        ora TI,x
        ldx q+6
        ora TJ,x
        sta WOUT+3,y
        lda TK,x                ; o4 = TK[q6] | TL[q7]
        ldx q+7
        ora TL,x
        sta WOUT+4,y
        tya                     ; next group: y += 5, x = the input index += 4
        clc
        adc #5
        tay
        ldx gx
        inx
        inx
        inx
        inx
        stx gx
        cpx #52
        beq @gd
        jmp @grp
@gd:
        lda #0
        sta gx
        ldy #64                 ; the block out
@co:    lda WOUT,y
        sta (op),y
        dey
        bpl @co
        lda ip                  ; ip += 52
        clc
        adc #52
        sta ip
        bcc @n1
        inc ip+1
@n1:    lda op                  ; op += 65
        clc
        adc #65
        sta op
        bcc @n2
        inc op+1
@n2:    dec blk
        beq @end
        jmp @blk
@end:   rts
gx:     .byte 0
        .include "tabs.inc"
