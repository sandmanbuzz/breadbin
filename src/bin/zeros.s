; zeros n: write n times 256 zero bytes to standard output (temporary: a write-path bench, fast2 K3)
.include "../../include/breadbin.inc"
.import argn, parse_dec

.segment "CODE"
        lda #1
        jsr argn
        bcs @d
        jsr parse_dec
        bcs @d
        sta n
        lda #0
        tax
@z:     sta buf,x
        inx
        bne @z
@l:     lda n
        beq @d
        lda #<buf
        sta r0
        lda #>buf
        sta r0+1
        lda #0
        sta r1
        lda #1
        sta r1+1
        lda #1
        jsr SYS_WRITE
        bcs @e
        dec n
        jmp @l
@e:     lda #1
        jmp SYS_EXIT
@d:     rts
.segment "BSS"
buf:    .res 256
n:      .res 1
