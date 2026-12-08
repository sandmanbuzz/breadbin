; Breadbin user library: decimal input
.include "../../include/breadbin.inc"
.include "lib.inc"
.export parse_dec

.segment "CODE"
; parse_dec: A/X = string -> A/X = value (mod 65536), also in lval; carry set if not a number
; (then A = the first bad character - '0', 0 for an empty string; X is junk).
parse_dec:
        sta lp1
        stx lp1+1
        ldy #0
        sty lval
        sty lval+1
@l:     lda (lp1),y
        eor #'0'                ; '0'-'9' -> 0-9, everything else, NUL too, -> 10 or more
        cmp #10
        bcs @e
        ; lval = lval*10 + A: right-shifting multiply, A is both the digit and the accumulator
        ldx #17
        bcc @p                  ; (C = 0) the first pass only fetches multiplier bit 0
@m:     bcc @s
        adc #10-1               ; C = 1
@s:     ror a
@p:     ror lval+1
        ror lval
        dex
        bne @m
        iny
        bne @l
@k:     clc
        lda lval
        ldx lval+1
        rts
@e:     eor #'0'                ; back to the character; C stays set
        beq @z
        sbc #'0'                ; head and passwd.s skip the carry test: A stays char - '0'
        sec
        rts
@z:     tya                     ; the NUL: a number unless the string was empty (A = 0)
        bne @k
        rts
