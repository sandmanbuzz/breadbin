; rx64: the C64 side of the snd lab. 257 windows of the kernel's jif_rx timing (src/kernel/iec.s: go
; at 0, reads at 16, 26, 37, 48, status at 59, busy at 63). The 12 cycles between go and the first
; read, which jif_rx spends in a JSR/RTS, store the previous byte through U (gen_tabs.snd_u): the
; drive's bit order, the inversion and rd's permutation undone in one lookup.
; Stores d254..d0 at buf+254..buf+0, d255 at buf+255 (the store address's low byte wraps), the
; checksum at ck. Times the transfer on CIA 1 timer B. blank: bit 7 set blanks the screen (no bad
; lines, so no raster guard). Lab only: takes the machine and ends at jmp *.
.include "rxtab.inc"
PORT = $dd00

        .org $0900
start:  sei
        lda #$ff
        sta $dc06
        sta $dc07
        bit blank
        bpl nb
        lda $d011
        and #$ef
        sta $d011               ; DEN off: no bad lines from the next frame on
v1:     lda $d011               ; wait for the bottom of the frame (past the last bad line)
        bpl v1
nb:     lda PORT
        and #$07
        sta base
        tax                     ; X: every line released (go)
        lsr
        lsr
        eor base
        sta iob                 ; what bits 0-2 of the port leave in the byte
        txa
        ora #$20
        tay                     ; Y: DATA held (busy)
        stx gox
        sty PORT
w0:     bit PORT                ; the drive is up when it holds CLK
        bvs w0
        lda #$11
        sta $dc0f               ; timer B from $FFFF, counting cycles
        lda #0
        sta cnt
.include "rxwin.inc"
la:     window st1, buf+255
        dec st1+1
        dec cnt
        beq tail
        jmp la
tail:   window st2, buf+255
        lda #0
        sta $dc0f               ; stop
        ldx prev
        lda U,x
        sta ck
        lda $dc06
        sta tlo
        lda $dc07
        sta thi
        lda $d011
        ora #$10
        sta $d011
        lda gox
        sta PORT                ; leave the bus idle: a held DATA would start the next send before we wait
        inc done
        jmp *
.align 256
U:      rx_u
prev:   .byte 0
base:   .byte 0
iob:    .byte 0
gox:    .byte 0
cnt:    .byte 0
ck:     .byte 0
tlo:    .byte 0
thi:    .byte 0
blank:  .byte 0
done:   .byte 0
.align 256
buf:    .res 256                ; after everything: the received bytes overwrite nothing
