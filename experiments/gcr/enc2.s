; GCR encoder, version 2: two 256-byte tables (A = code >> 2, H = code & 255, the ten-bit code of a
; byte) and shifts. Our own work; written from the public description of the format.
;   o0 = A0   o1 = H0<<6 | A1>>2   o2 = H1<<4 | A2>>4   o3 = H2<<2 | A3>>6   o4 = H3
; Frame: marker $07, 256 data, checksum, 0, 0 at IN (data at IN+1: a receive loop stores 256 bytes
; at IN+1,y and the frame is whole; the last group is IN+256..259). Output: o0..o3 of every group
; in stream order at OUT (so the writer reads four bytes from OUT+4g and the fifth from OUT5+4g,
; one index for both), the last group at OUT+256 and OUT5+256. Legal opcodes only.
        .setcpu "6502"
IN      = $0300
OUT     = $0600
OUT5    = $0800                 ; o4 of group g at OUT5+4g (the bytes between are free for
                                ; other sectors' o4 columns)
t       = $f0

        .org $0a00
enc:    ldy #0
grp:
i0:     ldx IN,y                ; b0
i1:     lda IN+1,y
        sta t+1                 ; keep b1, b2, b3 as indices below
i2:     lda IN+2,y
        sta t+2
i3:     lda IN+3,y
        sta t+3
        lda TA,x                ; o0 = A0
o0:     sta OUT,y
        lda TH,x                ; H0<<6: bits 1..0 to 7..6
        lsr a
        ror a
        ror a
        and #$c0
        sta t
        ldx t+1                 ; b1
        lda TA,x
        lsr a
        lsr a
        ora t                   ; o1
o1:     sta OUT+1,y
        lda TH,x                ; H1<<4
        asl a
        asl a
        asl a
        asl a
        sta t
        ldx t+2                 ; b2
        lda TA,x
        lsr a
        lsr a
        lsr a
        lsr a
        ora t                   ; o2
o2:     sta OUT+2,y
        lda TH,x                ; H2<<2
        asl a
        asl a
        sta t
        ldx t+3                 ; b3
        lda TA,x                ; A3>>6: the top two bits
        asl a
        rol a
        rol a
        and #3
        ora t                   ; o3
o3:     sta OUT+3,y
        lda TH,x                ; o4 = H3
o4:     sta OUT5,y
        iny
        iny
        iny
        iny
        lda tail
        bne done
        cpy #0
        bne grp
        inc tail                ; the last group: the same code one page up
        inc i0+2
        inc i1+2
        inc i2+2
        inc i3+2
        inc o0+2
        inc o1+2
        inc o2+2
        inc o3+2
        inc o4+2
        jmp grp
done:  rts
tail:   .byte 0
        .include "tabs2.inc"
