; GCR data-block encoder, unrolled demoscene style: eight page-aligned tables turn every output byte
; into one lookup or two ORed (no shifts); four groups per loop pass so the index steps once per 16 bytes.
; In : frame at IN (data at IN+1..IN+256, checksum, 0, 0 after).  Out: o0..o3 of group g at OUT+4g,
; o4 at OUT5+4g (the writer uses one index).  Legal 6502 only.
IN   = $0300
OUT  = $0600
OUT5 = $0800

.macro grp i, o, q
        ldx i,y
        lda TA,x
        sta o,y
        lda L2,x
        ldx i+1,y
        ora U4,x
        sta o+1,y
        lda L4,x
        ldx i+2,y
        ora U6,x
        sta o+2,y
        lda L6,x
        ldx i+3,y
        ora U8,x
        sta o+3,y
        lda TH,x
        sta q,y
.endmacro

        .org $0a00
enc:    ldy #0
@lp:    grp IN,    OUT,    OUT5
        grp IN+4,  OUT+4,  OUT5+4
        grp IN+8,  OUT+8,  OUT5+8
        grp IN+12, OUT+12, OUT5+12
        tya
        clc
        adc #16
        tay
        beq @x
        jmp @lp
@x:
        grp IN+256, OUT+256, OUT5+256
        rts
.include "tabs3.inc"
