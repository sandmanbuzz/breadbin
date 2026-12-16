; sum [file]: the BSD 16-bit checksum (rotate right, add the byte) of a file or standard input, in decimal
; (temporary: the 1581.km bench compares a file read through the module with the host's sum)
.include "../../include/breadbin.inc"
.import argn, open_or_die, getc, set_input, print_dec, newline

.segment "CODE"
        lda #0
        sta s
        sta s+1
        lda #1
        jsr argn
        bcs @in
        ldy #O_RDONLY
        jsr open_or_die
        jmp @go
@in:    lda #0
@go:    jsr set_input
@c:     jsr getc
        bcs @d
        lsr s+1             ; s = s >> 1 | (s & 1) << 15, then s += the byte
        ror s
        bcc :+
        pha
        lda s+1
        ora #$80
        sta s+1
        pla
:       clc
        adc s
        sta s
        bcc @c
        inc s+1
        jmp @c
@d:     lda s
        ldx s+1
        jsr print_dec
        jmp newline
.segment "BSS"
s:      .res 2
