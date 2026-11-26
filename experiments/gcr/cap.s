; Lab: motor on, wait for a sync mark, capture the 768 bytes after it to $0400 (raw GCR as the
; head delivers them), set DONE and sit. Run from the VICE monitor with the drive CPU selected.
BUF  = $0400
DONE = $0003
VIA2 = $1c00

        .org $0300
        sei
        lda VIA2
        ora #$04
        sta VIA2                ; motor on
        ldx #4                  ; spin-up wait, about a second
@w1:    ldy #0
@w2:    dey
        bne @w2
        sta $ff
        lda #0
@w3:    sec
        sbc #1
        bne @w3
        dex
        bne @w1
        lda #$ee
        sta VIA2+12             ; PCR: read mode, CA2 high = byte-ready reaches the V flag (DOS idles with $ec)
@hunt:  bit VIA2
        bmi @hunt               ; bit 7 low = sync
        lda VIA2+1
        clv
        ldy #0
@a:     bvc @a
        clv
        lda VIA2+1
        sta BUF,y
        iny
        bne @a
@b:     bvc @b
        clv
        lda VIA2+1
        sta BUF+256,y
        iny
        bne @b
@c:     bvc @c
        clv
        lda VIA2+1
        sta BUF+512,y
        iny
        bne @c
        lda #1
        sta DONE
        jmp *
