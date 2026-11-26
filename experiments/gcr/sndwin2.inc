; sndwin2.inc: two bytes a handshake (fast2.md, the T lever). Enter at nx2 with zb the first byte and A
; the same, zb2 the second, X = $0A, Y the port value for ready. Each byte goes out with SAX from the
; byte itself shifted in the window (no precomputed shifts): b (b1,b3), b>>4 (b5,b7), b>>3 (b4,b6),
; b<<1 (b0,b2), gen_tabs.SND_K2. Pairs at 6, 18, 28, 39 | 49, 61, 72, 83 after go, busy (CLK held) at 94;
; the host reads at 17, 27, 38, 48 | 59, 70, 81, 92 (rxwin2.inc). The margin model (fast2.md) gives
; 1.29 cycles at worst, v1's window 1.27. Ready is released 12 cycles before the first go poll, as in
; v1's d_send: time for CLK to rise on a loaded bus (VICE's bus is instant; the hardware's is not).
; Needs zb, zb2.
.include "wait.inc"
nx2:    sty PB                  ; ready: CLK released
        nop
        nop
        nop
        nop                     ; CLK rises
sw2:    cpy PB                  ; go?                               cycle 0
        beq sw2
        sax PB                  ; b1, b3                            6
        lsr
        lsr
        lsr
        lsr
        sax PB                  ; b5, b7                            18
        asl
        wait 4
        sax PB                  ; b4, b6                            28
        lda zb
        asl
        wait 2
        sax PB                  ; b0, b2                            39
        lda zb2
        wait 3
        sax PB                  ; the second byte                   49
        lsr
        lsr
        lsr
        lsr
        sax PB                  ;                                   61
        asl
        wait 5
        sax PB                  ;                                   72
        lda zb2
        asl
        wait 2
        sax PB                  ;                                   83
        lda #$08
        wait 5
        sta PB                  ; busy                              94
