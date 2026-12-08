; Breadbin user library: decimal output
.setcpu "6502X"                 ; anc (stable on every 6510)
.include "../../include/breadbin.inc"
.include "lib.inc"
.import print, putc
.export print_dec, print_dec_w, dec_str

.segment "BSS"
ldec:   .res 6

.segment "CODE"
; dec_str: A/X -> A/X = the digits (NUL ended), Y = length. lval ends 0.
; Digits come out backwards: stack them on top of a 0, which the unstack loop copies as the NUL.
dec_str:
        sta lval
        stx lval+1
        lda #0
        pha
@dg:    anc #0                  ; A = 0 and C = 0 in one
        ldx #17                 ; 16 divide steps; the first pass only shifts (A=0, C=0 fall through)
@dv:    rol a
        cmp #10
        bcc @n
        sbc #10
@n:     rol lval                ; C is the last quotient bit going in, the next dividend bit coming out
        rol lval+1
        dex
        bne @dv
        ora #'0'
        pha
        lda lval
        ora lval+1
        bne @dg
        tay                     ; A = 0
@u:     iny
        pla
        sta ldec-1,y
        bne @u
        dey
dptr:   lda #<ldec
        ldx #>ldec
        rts

; print_dec: A/X unsigned to stdout (width 0 = no padding)
print_dec:
        ldy #0
; print_dec_w: A/X unsigned, right aligned in Y columns
print_dec_w:
        sty lt1
        jsr dec_str
@pad:   cpy lt1
        bcs @p
        iny
        sty lt3
        lda #' '
        jsr putc
        ldy lt3
        bne @pad
@p:     jsr dptr
        jmp print
