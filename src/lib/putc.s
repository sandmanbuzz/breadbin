; Breadbin user library: print a character
.include "../../include/breadbin.inc"
.include "lib.inc"
.export fputc, putc, eputc, newline

.segment "CODE"
; fputc: A = char, Y = fd. The four entries fall into each other; $2c (bit abs) eats the ldy #2.
newline:
        lda #10
putc:   ldy #1
        .byte $2c
eputc:  ldy #2
fputc:  sta lt0                 ; the one-byte buffer, in zero page
        lda #lt0
        sta r0
        lda #1
        sta r1
        lsr a                   ; A = 0
        sta r0+1
        sta r1+1
        tya
        jmp SYS_WRITE
