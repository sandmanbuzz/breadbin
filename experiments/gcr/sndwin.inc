; sndwin.inc: snd's per-byte send, shared by snd.s and srv.s. Enter at nx with A the byte, X = $0A, Y
; the port value for ready (the device jumpers, CLK and DATA released, ATNA 0). Writes the four pairs at
; 6, 17, 27 and 38 cycles after the host's go and busy (CLK held) at 49. Uses zb, z1, z2, z3.
.macro wait n
        .if (n) & 1
        bit $00
        .repeat ((n) - 3) / 2
        nop
        .endrepeat
        .else
        .repeat (n) / 2
        nop
        .endrepeat
        .endif
.endmacro

nx:     sta zb
        asl
        sta z3                  ; b<<1: b0, b2
        lda zb
        lsr
        lsr
        lsr
        sta z1                  ; b>>3: b4, b6
        lsr
        sta z2                  ; b>>4: b5, b7
        lda zb                  ; b: b1, b3
        sty PB                  ; ready: CLK released
sw:     cpy PB                  ; go?                               cycle 0
        beq sw
        sax PB                  ;                                   6
        lda z1
        wait 4
        sax PB                  ;                                   17
        lda z2
        wait 3
        sax PB                  ;                                   27
        lda z3
        wait 4
        sax PB                  ;                                   38
        lda #$08
        wait 5
        sta PB                  ; busy                              49
