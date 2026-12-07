; hookins.s: the hook's installer (ld.s with HOOK; fast2.md, "Resident LOAD (loader lane F)"). The transient
; part at $0801: LOAD"H",8,1 and RUN (or SYS 2061). Copies the resident part under the KERNAL (RBASE), boot.s
; and srv5's record stream under I/O (IMGB), measures the frame (RG 14, else h4's reads patched to RG 15),
; puts the stub at STUB and points ILOAD ($0330) at it, then returns to BASIC. Running it again reinstalls
; (after RUN/STOP-RESTORE, whose RESTOR puts ILOAD back to the ROM's).
; -D TEST: a driver for the VICE tests (hooktool.py, test_gcr_write.Hook*) instead of the return: it waits
; for a step poked into dgo and runs one KERNAL LOAD as the step's parameters say (DTB-shaped by default).
        .org $07ff
        .word $0801
        .word bl1, 10
        .byte $9e, "2061", 0
bl1:    .word 0
.assert * = 2061, error, "hook: the SYS address"
ent:    sei
        lda #<resld             ; the resident part to RBASE (stores reach the RAM under the ROM)
        sta src
        lda #>resld
        sta src + 1
        lda #<RBASE
        sta zp
        lda #>RBASE
        sta zp + 1
        ldx #>(rend - RBASE + 255)
        jsr icp
        lda #<boot              ; boot.s and the stream under I/O: all RAM while copying
        sta src
        lda #>boot
        sta src + 1
        lda #<IMGB
        sta zp
        lda #>IMGB
        sta zp + 1
        lda $01
        pha
        and #$f8
        ora #$04
        sta $01
        ldx #>(BOOTN + IMGN + 255)
        jsr icp
        pla
        sta $01
        ldx #STN - 1            ; the stub
is1:    lda stsrc,x
        sta STUB,x
        dex
        bpl is1
        lda $0330               ; ILOAD: the ROM's (or whoever hooked it before us) unless it is us already
        ldx $0331
        cmp #<hook
        bne is2
        cpx #>hook
        beq is3
is2:    sta orig
        stx orig + 1
is3:    jsr clock
        lda #<hook
        sta $0330
        lda #>hook
        sta $0331
        cli
.ifdef TEST
        jmp drv
.else
        rts
.endif
icp:    ldy #0                  ; X pages from (src) to (zp)
ic1:    lda (src),y
        sta (zp),y
        iny
        bne ic1
        inc src + 1
        inc zp + 1
        dex
        bne ic1
        rts

; clock: as ld.s's (cycles a frame on CIA 2 from raster line 48 to 48): PAL takes RG 14, else h4's four
; receive reads are patched to RG 15 (in the resident copy). CIA 2's timer A is left stopped, its ICR as found.
clock:  sei
c1:     lda $d012
        cmp #$30
        bne c1
        lda $d011
        bmi c1
        lda #$ff
        sta $dd04
        sta $dd05
        lda #$19
        sta $dd0e
c2:     lda $d012
        cmp #$30
        beq c2
c3:     lda $d012
        cmp #$30
        bne c3
        lda $d011
        bmi c3
        lda #$08
        sta $dd0e
        lda $dd04
        eor #$ff
        sta frm
        lda $dd05
        eor #$ff
        sta frm + 1
        cmp #$4b
        bcc ntsc
        cmp #$4e
        bcs ntsc
        lda #0
        sta rg15
        rts
ntsc:   lda rg15
        bne nt2                 ; patched already (a second install over the same copy cannot happen: the
        inc rg15                ; copy above is fresh, but keep the patch idempotent)
        ldx #3
nt1:    ldy rgo,x
        lda rgb,y
        ora #$10
        sta rgb,y
        lda rgl,x
        sta rgb + 1,y
        lda #>(PORT - ASR)
        sta rgb + 2,y
        dex
        bpl nt1
nt2:    rts
rgb     = rg1
rgo:    .byte rg1 - rgb, rg2 - rgb, rg3 - rgb, rg4 - rgb
rgl:    .byte <(PORT - ASR), <(PORT - REL), <(PORT - ASR), <(PORT - REL)
.assert >(PORT - ASR) = >(PORT - REL), error, "hook: the RG 15 operands' high bytes"

; the stub ($02A7-$02FF): ILOAD's target. A load (A 0) from device 8 goes to the resident part (the
; KERNAL out, IRQs off) if its signature holds; it answers with C, A, X, Y as the KERNAL's LOAD does, or with
; V set: not for us, and the original ILOAD runs as if we had not been there (its own A 0: a load). A verify,
; another device, a signature that does not hold: the original at once. kc: a KERNAL call from the resident
; part (kj's operand the target; A in, A, X, Y and C out; IRQs as the KERNAL leaves them, off on return).
stsrc:
        .org STUB
hook:   tax                     ; A: 0 load, 1 verify (kept for the original)
        bne pass
        lda $ba
        cmp #8
        bne pass0
        lda $01
        sta hs01
        and #$f8
        ora #$05                ; the KERNAL and BASIC out, I/O in
        sta hb35
        sei
        sta $01
        lda hsig
        cmp #SIG0
        bne pass1
        lda hsig + 1
        cmp #SIG1
        bne pass1
        jsr hsig + 2
        bvs pass1
        pha
        lda hs01
        sta $01
        pla
        cli
        rts
pass1:  lda hs01
        sta $01
        cli
pass0:  lda #0
pass:   jmp (orig)
kc:     pha
        lda hs01
        sta $01
        pla
kj:     jsr $ffff
        sei
        pha
        lda hb35
        sta $01
        pla
        rts
gnm:    lda ($bb),y             ; the name's byte Y, read as the caller's banks show it
        rts
hs01:   .byte 0
hb35:   .byte 0
orig:   .word $f4a5
stend:
STN     = stend - STUB
        .org stsrc + STN
.assert stend <= $0300, error, "hook: the stub runs past $02FF"

.ifdef TEST
        .include "hookdrv.s"
.endif
boot:   .incbin "ld_boot.bin"
BOOTN   = * - boot
.assert BOOTN < 256, error, "hook: boot.s"
img:    .incbin "ld_img.bin"
IMGN    = * - img
.assert IMGB + BOOTN + IMGN <= $e000, error, "hook: the drive side under I/O"
