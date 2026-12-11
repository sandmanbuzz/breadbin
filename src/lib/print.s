; Breadbin user library: print a string
.include "../../include/breadbin.inc"
.include "lib.inc"
.import strlen
.export fprint, print, eprint

.segment "CODE"
; fprint: A/X = string, Y = fd. print and eprint fall in; $2c (bit abs) eats the ldy #2.
print:  ldy #1
        .byte $2c
eprint: ldy #2
fprint:
        sty lt0
        sta r0
        stx r0+1
        jsr strlen
        sta r1
        lda #0
        sta r1+1
        lda lt0
        jmp SYS_WRITE
