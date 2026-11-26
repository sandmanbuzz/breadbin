; rxwin2.inc: two bytes a handshake, the host side of sndwin2.inc. Go at 0, reads at 17, 27, 38, 48 |
; 59, 70, 81, 92, busy (DATA held) at 108. Waits for the drive's ready (CLK released), then for a safe
; raster unless `blank` has bit 7 set (v1's guard: the next bad line at least 3 lines on, which covers
; the 108 cycles). Y indexes both stores. In the 13 cycles after go it stores the previous handshake's
; second byte through U at dsta,y (labelled sa); after busy the first byte of this one through U at
; dstb,y (labelled sb). The second byte (wire value) ends in prev. Needs PORT, U, prev, gox, iob, busy,
; blank; X and A are lost.
.macro window2 sa, dsta, sb, dstb
.local w1, safe, go
        ldx gox
w1:     bit PORT                ; the drive releases CLK when its bytes are ready
        bvc w1
        bit blank
        bmi go
safe:   sec
        lda $d011
        sbc $d012
        and #7
        cmp #3
        bcc safe
go:     stx PORT                ; go                                0
        ldx prev                ;                                   4
        lda U,x                 ;                                   8
sa:     sta dsta,y              ;                                   13
        lda PORT                ; first byte: bits 0, 1             17
        lsr
        lsr
        nop
        eor PORT                ; bits 2, 3                         27
        lsr
        lsr
        bit $02
        eor PORT                ; bits 4, 5                         38
        lsr
        lsr
        nop
        eor PORT                ; bits 6, 7                         48
        tax
        bit $02
        nop
        lda PORT                ; second byte: bits 0, 1            59
        lsr
        lsr
        bit $02
        eor PORT                ;                                   70
        lsr
        lsr
        bit $02
        eor PORT                ;                                   81
        lsr
        lsr
        bit $02
        eor PORT                ;                                   92
        eor iob
        sta prev
        lda busy
        sta PORT                ; busy                              108
        txa
        eor iob
        tax
        lda U,x
sb:     sta dstb,y
.endmacro
