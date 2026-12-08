; Breadbin user library: argument access
.setcpu "6502X"                 ; lax (zp),y (stable on every 6510)
.include "../../include/breadbin.inc"
.export argn

.segment "CODE"
; argn: A = index -> A/X = argv[index]; carry set if index >= argc (argc < 128)
argn:
        cmp argc
        bcs @r
        asl a                   ; also leaves C = 0 for the return
        tay
        iny
        lax (argv),y
        dey
        lda (argv),y
@r:     rts
