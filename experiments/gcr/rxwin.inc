; rxwin.inc: one byte of the host side, in the kernel's jif_rx timing (go at 0, reads at 16, 26, 37, 48,
; status at 59, busy at 63). Waits for the drive's ready (CLK released), then for a safe raster unless
; `blank` has bit 7 set. In the 12 cycles after go it stores the previous byte through U at `dst`
; (the instruction is labelled st, for self-modification); the new byte (wire value) ends in `prev`.
; Needs PORT, U, prev, gox, iob, blank, Y = the port value for busy.
.macro window st, dst
.local w1, safe, go
        ldx gox
w1:     bit PORT                ; the drive releases CLK when its byte is ready
        bvc w1
        bit blank
        bmi go
safe:   sec                     ; no bad line in the next 100 cycles (jif_safe)
        lda $d011
        sbc $d012
        and #7
        cmp #3
        bcc safe
go:     stx PORT                ; go                                0
        ldx prev                ; (the previous byte, stored now)    4
        lda U,x                 ;                                   8
st:     sta dst                 ; (its low byte walks down)         12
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
        sta prev
.endmacro
