; zeros n: write n times 256 zero bytes to standard output; zeros alone: the jiffy clock, low 16 bits
; (temporary: the 1581.km bench)
.include "../../include/breadbin.inc"
.import argn, parse_dec, print_dec, newline

.segment "CODE"
        lda #1
        jsr argn
        bcs @t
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
@t:     lda $d020           ; a write the debug stream timestamps (tests/fast2_hw.py --stream: the jiffy
        sta $d020           ; clock stops while the kernel's bus code holds IRQs off)
        jsr SYS_TIME
        jsr print_dec
        jmp newline
.segment "BSS"
buf:    .res 256
n:      .res 1
