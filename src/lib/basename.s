; Breadbin user library: basename
.include "../../include/breadbin.inc"
.include "lib.inc"
.export basename

.segment "CODE"
; basename: A/X = path -> A/X = part after the last '/'. X is never reloaded.
basename:
        sta lp1
        stx lp1+1
        ldy #0
@m:     sty lt0
@l:     lda (lp1),y
        beq @d
        iny
        cmp #'/'
        beq @m
        bne @l
@d:     lda lt0
        clc
        adc lp1
        bcc @r
        inx
@r:     rts
