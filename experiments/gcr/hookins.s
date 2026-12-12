; hookins.s: the hook's installer (ld.s with HOOK; fast2.md, "Resident LOAD (loader lane F)"). The transient
; part at $0801: LOAD"H",8,1 and RUN (or SYS 2061). Copies the resident part under the KERNAL (RBASE), boot.s
; and srv5's record stream under I/O (IMGB), measures the frame (RG 14, else h4's reads patched to RG 15),
; puts the stub at STUB and points ILOAD ($0330) at it, then returns to BASIC. Running it again reinstalls
; (after RUN/STOP-RESTORE, whose RESTOR puts ILOAD back to the ROM's).
; -D TEST: a driver for the VICE tests (hooktool.py, test_gcr_write.Hook*) instead of the return: it waits
; for a step poked into dgo and runs one KERNAL LOAD as the step's parameters say (DTB-shaped by default).
.if .defined(BENCH) .or .defined(H81)
NOSAVE = 1
.endif
        .org $07ff
        .word $0801
        .word bl1, 10
        .byte $9e, "2061", 0
bl1:    .word 0
.assert * = 2061, error, "hook: the SYS address"
ent:    sei
        lda $01
        sta is01
        and #$f8
        ora #$05                ; the KERNAL out: clock patches the resident copy, read back under the ROM
        sta $01
        lda #<hrti              ; RAM's NMI vector while the KERNAL is out (DTB sets its own later)
        sta $fffa
        lda #>hrti
        sta $fffb
        lda #<resld             ; the resident part to RBASE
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
        dec $01
        ldx #>(BOOTN + IMGN + FASTN + (svall - svo) + S81N + 255) ; the SAVE's code (sv.s) right after: SVB
        jsr icp
        inc $01
.ifndef NOSAVE
        ldx #0                  ; the SAVE's M-E tails above the resident part (sv.s): SVXN, 256 to 512
is5:    lda svxsrc,x
        sta SVX,x
        lda svxsrc + SVXN - 256,x
        sta SVX + SVXN - 256,x
        inx
        bne is5
.assert SVXN >= 256 && SVXN <= 512, error, "hook: is5's copy"
        ldx #ENCN               ; v_enc (sv.s) at VENC, $FF00 up
is6:    lda encsrc - 1,x
        sta VENC - 1,x
        dex
        bne is6
.endif
        lda $0330               ; ILOAD: the ROM's (or whoever hooked it before us); if it is us already, the
        ldx $0331               ; live stub's orig (read before the copy below replaces it)
        cmp #<hook
        bne is0
        cpx #>hook
        bne is0
        lda orig
        ldx orig + 1
is0:    sta io
        stx io + 1
        lda $0332               ; ISAVE: the same, against the live stub's sorig
        ldx $0333
        cmp #<shook
        bne is2
        cpx #>shook
        bne is2
        lda sorig
        ldx sorig + 1
is2:    sta iso
        stx iso + 1
        ldx #STN - 1            ; the stub
is1:    lda stsrc,x
        sta STUB,x
        dex
        bpl is1
        ldx #S2N - 1
is4:    lda s2src,x
        sta gnm,x
        dex
        bpl is4
        jsr clock
        lda is01
        sta $01
        lda io
        sta orig
        lda io + 1
        sta orig + 1
        lda iso
        sta sorig
        lda iso + 1
        sta sorig + 1
        lda #<hook
        sta $0330
        lda #>hook
        sta $0331
        lda #<shook
        sta $0332
        lda #>shook
        sta $0333
        cli
.ifdef TEST
        jmp drv
.else
        rts
.endif
is01:   .byte 0
io:     .word 0
iso:    .word 0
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
.ifdef BST
        ldx #4
.else
        ldx #3
.endif
nt1:    ldy rgo,x
        lda rgb,y
        ora #$10
        sta rgb,y
.ifdef BST
        lda #<(PORT - 1)
.else
        lda rgl,x
.endif
        sta rgb + 1,y
        lda #>(PORT - ASR)
        sta rgb + 2,y
        dex
        bpl nt1
nt2:    rts
rgb     = rg1
.ifdef BST
rgo:    .byte rg1 - rgb, rg2 - rgb, rg3 - rgb, rg4 - rgb, rg5 - rgb
.else
rgo:    .byte rg1 - rgb, rg2 - rgb, rg3 - rgb, rg4 - rgb
rgl:    .byte <(PORT - ASR), <(PORT - REL), <(PORT - ASR), <(PORT - REL)
.endif
.assert >(PORT - ASR) = >(PORT - REL), error, "hook: the RG 15 operands' high bytes"

; the stub ($02A7-$02FF, its variables at $0334): ILOAD's and ISAVE's target. A load (A 0) or a save from
; device 8 goes to the resident part (the KERNAL out, IRQs off; X 0 a load, $80 a save) if its signature
; holds; it answers with C, A, X, Y as the KERNAL's LOAD or SAVE does, or with V set (X as it came): not for
; us, and the original ILOAD (its own A 0: a load) or ISAVE runs as if we had not been there. A verify,
; another device, a signature that does not hold: the original at once. kc: a KERNAL call from the resident
; part (kj's operand the target; A in, A, X, Y and C out; IRQs as the KERNAL leaves them, off on return;
; hb35 is the resident part's, set on its entry). ISAVE's ABI: $C1/$C2 to $AE/$AF, $BA, $BB/$B7; A, X, Y
; carry nothing ($F5DD stored them), so X is free for the mode.
stsrc:
        .org STUB
hook:   tax                     ; A: 0 load, 1 verify (kept for the original)
        bne pass
hk2:    lda $ba
        cmp #8
        bne pass0
        lda $01
        sta hs01
        and #$f8
        ora #$05                ; the KERNAL and BASIC out, I/O in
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
pass0:  txa                     ; a load: A 0 again
        bne spass
pass:   jmp (orig)
spass:  jmp (sorig)
shook:  ldx #$80                ; ISAVE
        bne hk2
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
sorig:  .word $f5ed
stend:
STN     = stend - STUB
        .org stsrc + STN
.assert stend <= $0300, error, "hook: the stub runs past $02FF"
; $0334-$033B (below the cassette buffer): gnm (kc's target: the name's byte Y as the caller's banks show
; it) and the stub's variables
s2src:
        .org $0334
gnm:    lda ($bb),y
        rts
hs01:   .byte 0
hb35:   .byte 0
orig:   .word $f4a5
s2end:
S2N     = s2end - gnm
        .org s2src + S2N
.assert s2end <= $033c, error, "hook: the variables run into the cassette buffer"

.ifdef TEST
        .include "hookdrv.s"
.endif
.ifdef H81                      ; the 1581 build: srv81's image (ld_s81.bin) in the 1541's place, no SAVE
boot:
BOOTN   = 0
IMGN    = 0
FASTN   = 0
.else
boot:   .incbin "ld_boot.bin"
BOOTN   = * - boot
.assert BOOTN < 256, error, "hook: boot.s"
img:    .incbin "ld_img.bin"
IMGN    = * - img
fast:   .incbin "ld_fast.bin"   ; srv5's fast stage (fs5.s: hookres's hfst)
FASTN   = * - fast
.endif
.ifndef NOSAVE
.include "sv.s"
.else                           ; a BENCH build's log and timers have the SAVE's room: every SAVE is the ROM's
svsrc:
        .org UT1
svo:    jmp hpass
svall:
SVP     = 1
SVB     = IMGB + BOOTN + IMGN + FASTN
        .org svsrc + (svall - svo)
.endif
.ifdef H81
s81:    .incbin "ld_s81.bin"
S81N    = * - s81
S81B    = SVB + (svall - svo)
.include "s81.inc"
.assert S81B + S81N <= $e000, error, "hook: srv81's image past the I/O page's RAM"
.else
S81N    = 0
.endif
