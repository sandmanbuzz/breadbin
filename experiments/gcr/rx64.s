; rx64: the C64 side of the snd lab. Receives 257 bytes in the kernel's jif_rx window (src/kernel/
; iec.s, the same cycles: reads at 16, 26, 37, 48, status at 59, busy at 63), stores them downwards
; (d255 at buf+255 .. d0 at buf+0, the checksum at ck), and times the whole transfer on CIA 1 timer B.
; Lab only: it takes the machine (SEI, timer B) and ends at jmp *.
PORT = $dd00
buf  = $0a00

        .org $0900
start:  sei
        lda #$ff
        sta $dc06
        sta $dc07
        lda PORT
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
        sty goy
        sty PORT
w0:     bit PORT                ; the drive is up when it holds CLK
        bvs w0
        lda #$11
        sta $dc0f               ; timer B from $FFFF, counting cycles
        lda #$ff
        sta idx
la:     jsr rxb
        ldx idx
        sta buf,x
        dec idx
        lda idx
        cmp #$ff
        bne la
        jsr rxb
        sta ck
        lda #0
        sta $dc0f               ; stop
        lda $dc06
        sta tlo
        lda $dc07
        sta thi
        inc done
        jmp *

rxb:    ldx gox
        ldy goy
w1:     bit PORT                ; the drive releases CLK when its byte is ready
        bvc w1
safe:   sec                     ; no bad line in the next 100 cycles (jif_safe)
        lda $d011
        sbc $d012
        and #7
        cmp #3
        bcc safe
        stx PORT                ; go                                0
        jsr r12                 ;                                   12
        lda PORT                ; bits 0, 1                         16
        lsr
        lsr
        nop
        eor PORT                ; bits 2, 3                         26
        lsr
        lsr
        bit $02
        eor PORT                ; bits 4, 5                         37
        lsr
        lsr
        bit $02
        eor PORT                ; bits 6, 7                         48
        eor iob
        bit $02
        bit PORT                ; status                            59
        sty PORT                ; busy                              63
r12:    rts
base:   .byte 0
iob:    .byte 0
idx:    .byte 0
gox:    .byte 0
goy:    .byte 0
ck:     .byte 0
tlo:    .byte 0
thi:    .byte 0
done:   .byte 0
