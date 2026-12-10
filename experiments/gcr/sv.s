; sv.s: the SAVE (fast2-save-plan.md, "Writer B"). Stored under I/O at SVB (hookins.s), copied onto UT1.. by hsv
; and run there, the KERNAL out, IRQs off, the caller's zero page and $FFFA-$FFFF set aside (hm9). The DOS keeps
; the file: OPEN 1 (the ROM SAVE's own: the DOS makes the entry, checks the name, write protect, room), the load
; address by the DOS's own path, then our writer (v_wnx, below) into drive buffers 0 and 1 ($0300-$04FF) and its
; write job into the stack page ($0146) by M-W, started by M-E. The body comes in blocks (v_sd0..: a count, the
; bytes, their XOR): the drive's ready (CLK low), the C64's answer, then per byte four bit pairs on CLK and DATA
; 12 C64 cycles apart from a start edge (v_sby, v_rx), the screen and the sprites off (hm9). A bad XOR: both
; lines let go, and the block again (v_RT tries, then 25). A full buffer goes through the DOS's own block change
; at our skew when the next block's count says more comes (v_blk: the next block allocated in the BAM, this one
; linked and written by job 0 with no verify revolution, one buffer: the DOS's double buffer would take the BAM's),
; so a file that ends on a block's last byte allocates nothing past it and the result is the stock SAVE's chain
; and bytes. The BAM goes to disk once, at CLOSE ($02F9 bit 6, v_m2), not at each track change. CLOSE 1 (the
; DOS's) writes the last block, the entry and the BAM. Before the OPEN, M-R finds buffers 0 and 1 free
; (bufuse $024F bits 0, 1), and v_m1 marks them used, so neither the OPEN nor the second write buffer lands on
; the writer; v_wfix gives them back on every way out (a DOS error inside the block change never returns: the C64
; times out and runs v_m3 by M-E, which raises the same error again). Not for us (V, the original ISAVE, as if
; we had not been there): a wildcard in the name, an empty or backward range, one past $CFFF, one the caller's
; BASIC ROM hides, a drive that does not answer, buffer 0 or 1 held by a file of the caller's, a DOS error on OPEN.
.macro kcl t                    ; kcall (hookres.s), defined here first: X lost
        ldx #<t
        stx kj + 1
        ldx #>t
        stx kj + 2
        jsr kc
.endmacro
; The writer's variables: the command buffer past the M-E that started it (no command comes in the session)
v_t     = $0208                 ; v_r1: the byte
v_p     = $52                   ; v_rx: the page's pointer (the GCR's scratch: not in use while receiving)
v_sp    = $0229                 ; v_wat: SP at v_m2
; and in zero page bytes neither the 1541's DOS ROMs nor JiffyDOS's use
v_wn    = $1b                   ; v_wnx: the bytes to come
v_ck    = $37                   ; v_rx: the XOR
v_bx    = $3b                   ; v_wnx: the channel's buffer, times 2
.ifndef v_RT
v_RT    = 4                     ; a block's tries
.endif
.ifndef v_SK
v_SK    = 6                     ; the next block this many sectors on, past the wrap too (v_nx). DTB PAL (VICE,
                                ; the 1541's and JiffyDOS's ROMs): 6 2,845 and 3,058 B/s, 7 2,526 and 2,725
.endif
; Our zero page: the caller's $02 and $FB-$FE are set aside with the rest (hm9) and put back on every way out
sv_e0   = $02                   ; rderr: the error's two digits
v_cx    = $fd                   ; the block's XOR
v_n1    = $fe                   ; v_sto: the number being read
; The tables and variables: BUFP's page, idle in a SAVE and past hsv's copy (svend at most $FE00). Not stored
;OUT: v_enc's GCR (318 bytes) over the setup's code (v_sd0 past it), its pointer's low byte no carry
OUT     = UT1 + 2
v_TB    = BUFP                  ; v_enc's tables (v_gen): TH r at +16 r (r 0..7), TL r at +64 + 16 r (r 4..7)
v_ta    = BUFP + 192            ; v_sby: the symbols with the bank bits (v_sd10); on 16, neither across a page
v_tb    = v_ta + 16
v_sb    = v_tb + 16             ; $DD00's bank bits and TXD (absolute: v_sby's timed ORAs)
v_lo    = v_sb + 1              ; v_sby: the low nibble (absolute: its timed LDX)
v_wc    = v_sb + 2              ; the block's bytes
v_ct    = v_sb + 3              ; its count sent: v_wc, or 255 (v_enc's GCR)
v_sx    = v_se + 1              ; v_sby: v_sl's end
v_to    = v_sb + 5              ; v_sby: the ready's wait
v_rt    = v_sb + 6              ; the block's tries left
v_wv    = v_sb + 7              ; v_wt: the value, the mask
v_wm    = v_sb + 8
v_ud    = v_sb + 9
v_dh    = v_sb + 10
v_wl    = v_sb + 11
v_n     = v_sb + 12
v_t0    = v_sb + 13
v_t1    = v_sb + 14
sv_kx   = v_sb + 15
sv_ky   = v_sb + 16
v_er    = v_sb + 17             ; v_sto: the error, its track and sector (v_m3's order)
v_n0    = v_sb + 18
v_tm    = v_sb + 19
rml     = v_sb + 20             ; the length (the gate's)
rmh     = v_sb + 21
.assert rmh < BUFP + 256, error, "sv: the variables past BUFP's page"
svsrc:
        .org UT1
svo:    jmp sv0                 ; hsv's entry (the setup's subroutines first, OUT over them later)
; v_up: M-W Y pieces of 32 bytes from v_us on (moved on) to the drive's X:A (the last piece's tail past an
; image's end lands in the buffer or the GCR overflow, both written before they are read)
v_up:     sta v_ud
        stx v_dh
        sty v_wl
        lda #32
        sta v_n
v_u1:     ldx #v_smw - svst
        jsr kss
        lda v_ud
        jsr kout
        lda v_dh
        jsr kout
        lda #32
        jsr kout
        jsr v_src
        jsr kul
        lda v_ud
        clc
        adc #32
        sta v_ud
        bcc v_u5
        inc v_dh
v_u5:     dec v_wl
        bne v_u1
        rts
; v_kme: M-E X:A, the command's tail Y bytes from v_us (0: none): code that runs in the command buffer
v_kme:    sty v_n
        sta v_ud
        stx v_dh
        ldx #v_sme - svst
        jsr kss
        lda v_ud
        jsr kout
        lda v_dh
        jsr kout
        lda v_n
        beq v_k1
        jsr v_src
v_k1:     jmp kul
; knm: the name, UNLSN
knm:    ldy #0
kn1:    kcl gnm
        jsr kout
        iny
        cpy $b7
        bne kn1
        jmp unl
; rderr: the error channel; Z set: "00"
rderr:  lda #0                  ; EOI from what came before
        sta $90
        jsr ktalk
        jsr acp
        sta sv_e0
        jsr acp
        ora sv_e0
        eor #'0'
        sta sv_e0
sv_re1: bit $90
        bvs sv_re2
        jsr acp
        cmp #13
        bne sv_re1
sv_re2: jsr unt
        lda sv_e0
        rts
; CLK $10 and DATA $20 of a nibble's bits 3 and 1 (its bits 2 and 0: the nibble shifted once)
v_tab:
.repeat 16, n
        .byte (n & 8) << 1 | (n & 2) << 4
.endrepeat


.ifndef BENCH
; v_gcr: the 1541's GCR of each nibble, shifted 3 (a symbol's 5 bits at the top of a byte)
v_gcr:  .byte $0a << 3, $0b << 3, $12 << 3, $13 << 3, $0e << 3, $0f << 3, $16 << 3, $17 << 3
        .byte $09 << 3, $19 << 3, $1a << 3, $1b << 3, $0d << 3, $1d << 3, $1e << 3, $15 << 3
.endif
sv0:    ldy #15                 ; no wildcard (the DOS's to refuse)
sg1:    lda pat,y
        cmp #'*'
        beq svp
        cmp #'?'
        beq svp
        dey
        bpl sg1
        lda $c2                 ; the start at $0200 or above (v_enc stages the load address before it)
        cmp #2
        bcc svp
        lda $ae                 ; the length: more than none
        sec
        sbc $c1
        sta rml
        lda $af
        sbc $c2
        sta rmh
        bcc svp
        ora rml
        beq svp
        lda $ae                 ; the end at most $D000
        cmp #1
        lda $af
        sbc #$d0
        bcs svp
        lda hs01                ; the caller's BASIC ROM over $A000-$BFFF: the caller's bytes are not ours
        and #3
        cmp #3
        bne sg3
        lda $ae
        cmp #1
        lda $af
        sbc #$a0
        bcc sg3
        lda $c2
        cmp #$c0
.ifndef BENCH
        bcs sg3                 ; (BENCH: no fast SAVE, v_enc's room is blog's and v_blk takes GCR only)
.endif
svp:    jmp hpass
sg3:    lda #0
        sta $90
        lda #<(v_m0i + v_x)     ; M-E v_m0: drive 1's dead BAM buffer takeable
        sta v_us
        lda #>(v_m0i + v_x)
        sta v_us+1
        ldy #v_m0e - v_m0
        lda #<v_m0
        ldx #>v_m0
        jsr v_kme
        bit $90
        bmi svp                 ; no drive 8
        ldx #v_smr - svst       ; M-R $024F: buffers 0 and 1 ($0300-$04FF) free?
        jsr kss
        lda #$4f
        jsr kout
        lda #2
        jsr kout
        jsr kul
        jsr ktalk
        jsr acp
        pha
        jsr unt
        pla
        and #3
        bne svp                 ; a file of the caller's holds one: the ROM's SAVE
        lda #<(v_wimg + v_io)   ; the writer's first V1P pieces: M-W to $0300
        ldx #>(v_wimg + v_io)
        jsr v_sus
        lda #0
        ldx #3
        ldy #V1P
        jsr v_up
        lda #<(v_m1i + v_x)
        ldx #>(v_m1i + v_x)
        jsr v_sus
        ldy #v_m1e - v_m1
        lda #<v_m1
        ldx #>v_m1
        jsr v_kme               ; M-E v_m1: buffers 0 and 1 the writer's before the OPEN can take them
        ldy #v_mue - v_mu
        lda #<v_mu
        ldx #>v_mu
        jsr v_kme               ; M-E v_mu: the rest of the writer, as the block loop sends
        lda $dd00               ; the bank bits, TXD; ATN, CLK and DATA let go
        and #$07
        sta v_sb
        ora #$10
        sta v_sxi+1               ; v_sby's start: CLK low
        ldx #15                   ; v_sby's symbols with the bank bits: v_ta of a nibble's bits 3/1, v_tb of 2/0
v_sd10:   lda v_tab,x
        ora v_sb
        sta v_ta,x
        txa
        asl
        and #$0f
        tay
        lda v_tab,y
        ora v_sb
        sta v_tb,x
        dex
        bpl v_sd10
        lda #<(v_wimg + V1P * 32 + v_io)
        ldx #>(v_wimg + V1P * 32 + v_io)
        jsr v_sus
        lda #0
        sta v_cx
        sta sv_e0
        jsr v_rdy
        bcs sg7
        lda #<v_fb              ; v_src to v_fb
        sta v_uk+1
        lda #>v_fb
        sta v_uk+2
        lda #255
        jsr v_srn
        lda #v_WN - V1P * 32 + v_SN - 255
        jsr v_srn
        lda v_cx
        jsr v_fb
        lda #<kout
        sta v_uk+1
        lda #>kout
        sta v_uk+2
        lda #<(v_m2i + v_x)     ; the M-E tails from here on, in turn (v_m2, v_m3: nothing else moves v_us)
        ldx #>(v_m2i + v_x)
        jsr v_sus
        lda #$c0                ; both let go: the drive has it all, the XOR good
        tax
        jsr v_wt
        bcs sg7
        lda sv_e0
        bne sg7
        lda #$f1                ; OPEN 1,8,1,"NAME": the ROM SAVE's
        jsr lis
        jsr knm
        jsr rderr               ; TALK 15: no CLOSE, the file stays open
        beq sg4
sg7:    ldy #0                    ; 63, 26, 72: nothing open (or no upload); buffers 0, 1 back, the ROM's SAVE
        lda #<v_wfix
        ldx #>v_wfix
        jsr v_kme
        jmp svp
sg4:    lda #$61                ; the load address, by the DOS's own path
        jsr lis
        lda $c1
        sta $ac
        jsr kout
        lda $c2
        sta $ad
        jsr kout
        jsr kul
.ifndef BENCH
        lda $ae                 ; the first block GCR (more than its 252 bytes, as v_sd0 finds): v_m2's JSR
        sec                     ; $F11E, else BIT
        sbc $ac
        tax
        lda $af
        sbc $ad
        bne sg6                 ; (C set)
        cpx #253
sg6:    lda #$2c
        bcc sg5
        lda #$20
sg5:    sta v_m2j - v_m2 + v_m2i + v_x
.endif
        ldy #v_m2e - v_m2
        lda #<v_m2
        ldx #>v_m2
        jsr v_kme                 ; M-E v_m2: the drive is ours after this UNLISTEN

.ifndef BENCH
        ldx #15                 ; v_enc's tables: a nibble's GCR << 3 shifted r times, TH r its high byte, TL r
v_g1:   lda v_gcr,x             ; its low (written for r 0..3 too, into TH 4..7's slots before them)
        sta $fe
        lda #0
        sta $fb
        txa
        tay
v_g2:   lda $fe
        sta v_TB,y
        lda $fb
        sta v_TB + 64,y
        lsr $fe
        ror $fb
        tya
        clc
        adc #16
        tay
        bpl v_g2
        dex
        bpl v_g1
.endif
        lda #252                ; the first block's room: link, load address
v_sd0:  sta v_wc                ; the setup's code ends here: OUT over it from here on
        sta v_ct
        lda $ae                 ; the bytes left: min(room, end - pointer); more than the room: GCR (v_enc),
        sec                     ; the count 255. The last block plain (the DOS's CLOSE writes it)
        sbc $ac
        tax
        lda $af
        sbc $ad
        bne v_sdg
        cpx v_wc
        beq v_sd1
        bcs v_sdg
        stx v_wc
        stx v_ct
        bcc v_sd1
v_sdg:
.ifndef BENCH
        lda #255                ; (BENCH: v_enc's room is blog's, plain)
        sta v_ct
.endif
v_sd1:  inc v_nch
        lda #v_RT
        sta v_rt
; a block: the drive's ready, the count (0: the end; 255: GCR), the bytes, the XOR of all; then its verdict:
; DATA let go with CLK low (its next ready: taken, written when full), or both let go (bad: our DATA, its CLK
; low, ours let go, the block again, v_RT times at most)
v_sr:   jsr v_rdy
        bcs v_sd9
        lda v_ct
        jsr v_s1
        bcs v_sd9
.ifndef BENCH
        ldx v_ct
        inx
        beq v_sdc
.endif
        lda v_wc                ; plain: the XOR of the count and the bytes, in the drive's block change
        sta v_cx
        beq v_sd6
        ldy v_wc
        dey
        beq v_sd8
v_sd2:  eor ($ac),y
        dey
        bne v_sd2
v_sd8:  eor ($ac),y
        sta v_cx
        jsr v_sdr
        bcs v_sd9
        lda $ac
        ldx $ad
        ldy v_wc
        bne v_sd5x              ; (always)
.ifndef BENCH
v_sdc:  jsr v_enc               ; GCR: groups 1..63 from the C64, in the drive's block change
        jsr v_sdr
        bcs v_sd9
        lda #<(OUT + 65)        ; stream 69..319, b255, x into the buffer's $00-$FC
        ldx #>(OUT + 65)
        ldy #253
        jsr v_sa
        bcs v_sd9
        lda #<OUT               ; b2 and stream 5..68 into $01BF-$01FF
        ldx #>OUT
        ldy #65
.endif
v_sd5x: jsr v_sa
        bcs v_sd9
v_sd6:  lda v_cx
        jsr v_s1
        bcs v_sd9
        lda #$80                ; DATA let go (a good block's comes after its write)
        tax
        jsr v_wt
        bcs v_sd9
        bit $dd00
        bvc v_sd7
        lda #0                    ; bad: our DATA, its ready, ours let go
        jsr v_dl
        bcs v_sd9
        dec v_rt
        bne v_sr
v_sd9:  jmp v_sto               ; no good block in v_RT tries: the drive's error, or 25 (v_se3)
v_sdr:  lda #$80                ; the drive's ready for the first byte: after its block change (v_wt's time)
        tax
        jmp v_wt
v_sd7:  lda v_wc
        beq v_sd4                 ; the end taken
        clc
        adc $ac
        sta $ac
        bcc v_sd3
        inc $ad
v_sd3:  lda #254
        jmp v_sd0
v_sd4:    lda #$40                ; the end: our DATA, its CLK let go (back in its DOS), ours let go
        jsr v_dl
v_sd5:    lda #$e1                ; CLOSE 1: the DOS writes the last block, the entry, the BAM
        jsr lis
        jsr kul
        lda #$61                ; as the ROM's SAVE leaves it
        sta $b9
        lda v_st
        sta $90
        clc
        clv
        jmp hout
; v_src: v_n bytes (1..255) from v_us on (moved past them) to the listener; the images are under I/O: RAM
; there for each read (IRQs off)
v_srn:    sta v_n                 ; (A bytes)
v_src:    ldy #0
v_u3:     lda hb35
        and #$fe
        sta $01
v_u7:     lda $ffff,y
v_us      = v_u7 + 1
        ldx hb35
        stx $01
v_uk:     jsr kout
        iny
        cpy v_n
        bne v_u3
        tya
        clc
        adc v_us
        sta v_us
        bcc v_u4
        inc v_us+1
v_u4:     rts
; v_sus: v_us X:A. v_fb: A to the drive (v_s1) and into v_cx; Y kept
v_sus:    sta v_us
        stx v_us+1
        rts
v_fb:     sty sv_ky
        pha
        eor v_cx
        sta v_cx
        pla
        jsr v_s1
        bcc v_f1
        ror sv_e0               ; (C set) a byte lost: the drive waits for it, both lines let go as when all is well
v_f1:     ldy sv_ky
        rts
; v_rdy: the drive's ready (CLK low, DATA let go), our answer (DATA low), its busy (CLK let go), ours let go.
; C set: none in v_wt's time
v_rdy:    lda #$80
        ldx #$c0
        jsr v_wt
        bcs v_ry1
        lda #$40
; v_dl: our DATA low until ($DD00 & $40) is A (v_wt), then let go. C set: not in time
v_dl:     pha
        lda v_sb
        ora #$20
        sta $dd00
        pla
        ldx #$40
        jsr v_wt
        lda v_sb
        sta $dd00
v_ry1:    rts
; v_wt: until ($DD00 & X) = A, about 6 s (a block change that writes the BAM: 1.6 s from track 17 under DTB,
; more farther off). C set: not in time. Y lost
v_wt:     sta v_wv
        stx v_wm
        ldy #4
        lda #0
        sta v_t0
        sta v_t1
v_wt1:    lda $dd00
        and v_wm
        cmp v_wv
        beq v_wt2
        dec v_t0
        bne v_wt1
        dec v_t1
        bne v_wt1
        dey
        bne v_wt1
        sec
        rts
v_wt2:    clc
        rts
; v_sby: bytes to the drive (v_rx): v_sa Y bytes from X:A (v_sl from Y up to v_sx - 1, C clear), v_s1 A alone. The nibbles first (X
; the high one, v_lo the low), then the drive's ready (both let go; CLK low: out of step, C set, as no ready in
; about 4 ms), then the start (CLK low) and the symbols (v_ta, v_tb of each nibble) 12 cycles apart from it, the
; last at 48, all let go 12 after it: 101 cycles a byte when the drive keeps up. The screen and the sprites are
; off (hm9): no bad line, no sprite DMA. C clear
v_sa:   sta v_sl + 1            ; Y bytes from X:A
        stx v_sl + 2
        sty v_sx
        ldy #0
        beq v_sl
v_s1:   ldy v_sx
        dey
        clc
        bcc v_s2
v_sl:   lda $ffff,y
v_s2:   tax
        and #$0f
        sta v_lo
        txa
        lsr
        lsr
        lsr
        lsr
        tax
        bit $dd00
        bvc v_sq                ; CLK low
        bpl v_sw
v_sg:
v_sxi:  lda #0                  ; the start (v_sd10's)
        sta $dd00               ; 0: the start
        lda v_ta,x
        nop
        nop
        sta $dd00               ; 12
        lda v_tb,x
        ldx v_lo
        sta $dd00               ; 24
        lda v_ta,x
        nop
        nop
        sta $dd00               ; 36
        lda v_tb,x
        nop
        nop
        sta $dd00               ; 48
        iny
v_se:   cpy #0                  ; (v_sx, v_sa's)
        lda v_sb
        sta $dd00               ; 60: let go
        bcc v_sl
        clc
        rts
v_sw:   lda #0                  ; the ready: about 4 ms
        sta v_to
v_sw1:  bit $dd00
        bvc v_sq
        bmi v_sg
        dec v_to
        bne v_sw1
v_sq:   sec
        rts
; kss: LISTEN 8, SECOND 15, svst from X to the byte with bit 7 (kss2: no LISTEN)
kss:    txa
        pha
        jsr lsn
        pla
        tax
kss2:   lda svst,x
        pha
        and #$7f
        jsr kout
        inx
        pla
        bpl kss2
        rts
svst:
v_smw:    .byte "M-", 'W' | $80
v_sme:    .byte "M-", 'E' | $80
v_smr:    .byte "M-", 'R' | $80
; lsn: LISTEN 8, SECOND 15; lis: LISTEN 8, SECOND A; kout: CIOUT A (X, Y kept); kul: UNLSN
lsn:    lda #$6f
lis:    pha
        lda #8
        kcl LISTEN
        pla
        kcl SECOND
        rts
kout:   stx sv_kx
        sty sv_ky
        jsr cio
        ldx sv_kx
        ldy sv_ky
        rts
kul     = unl
v_nto:  .byte 0
v_nch:  .byte 0
v_st:   .byte 0                 ; ST at the end
.ifdef BENCH
v_sto   = v_stoi
        .include "svsto.inc"
.endif
.ifndef BENCH
.assert v_sd0 >= OUT + 318, error, "sv: OUT over the block loop (v_sd0)"
.endif
svend:                          ; the code hsv copies (SVP pages); the drive images stay under I/O (v_up reads them there)
SVN     = svend - svo
SVP     = (SVN + 255) / 256
.assert UT1 + SVP * 256 <= $ff00, error, "sv: hsv's whole-page copy past $FEFF (BENCH's log at $FF00, the vectors at $FFFA; BUFP and REC idle in a SAVE)"

; The writer (drive 8, $0300; fast2-save-plan.md, "Writer A")
v_wimg:
        .org $0300
v_jmp:    jmp v_job               ; job 0's execute ($E0) entry: the buffer's first byte
; The first V1P pieces come by M-W; v_mu takes the rest by v_rx, so what it needs is here
v_wil:    .byte 10
; v_fin: v_mu's end: the XOR; good: the bus let go, back to the DOS. Bad: CLK low until the C64's ATN
v_fin:    jsr v_r1
        ldx v_ck
        beq v_rel
; v_hs: ready (CLK low), the C64's answer (DATA low), then busy (DATA held). v_ck 0, v_p's page 3 (v_mu's)
v_hs:     sei
        lda #$08                ; ready: CLK low
        sta $1800
v_w0:     lda $1800               ; the C64's DATA let go
        bmi v_wat
        lsr
        bcs v_w0
        jsr v_wdl               ; its answer: DATA low
        lda #2                  ; CLK let go, DATA held: busy
        sta $1800
        lda #0
        sta v_ck
        lda #3
        sta v_p+1
        rts
v_wat:    ldx v_sp
        txs
        jmp v_wfix
; v_wdl: the C64's DATA low (ATN: back to the DOS)
v_wdl:    lda $1800
        bmi v_wat
        lsr
        bcc v_wdl
        rts
; v_wfix: the DOS's interleave and the bus back, buffers 0 and 1 free
v_wfix:   lda v_wil               ; the DOS's interleave again (an error in $F11E left ours)
        sta $69
        lda $024f               ; buffers 0 and 1 back
        and #$fc
        sta $024f
v_rel:    lda #0                  ; the bus let go
        sta $1800
        cli
        rts
; v_rx: bytes from the C64 (v_sby) into (v_p),Y up to A (Y on: A there), each into v_ck by XOR; v_r1: one into
; v_t. Per byte: ready (DATA let go), then its start (CLK low) and four bit pairs on CLK and DATA, 12 C64 cycles
; apart; read 14, 26, 38, 50 cycles after the start's poll read (its latency up to 7: PAL's pairs are 12.18
; drive cycles, NTSC's 11.73, the reads at least 1.3 us after a pair's change, 1.6 before the next), then busy
; (DATA held). Each read shifted in as it comes (bits 3, 1 and 4 ours, 0; ATN's bit 7 and the jumpers' leave by
; the shifts but for v_ki). A, X lost
v_r1:     lda #>v_t
        sta v_p+1
        ldy #<v_t
        lda #<v_t + 1
v_rx:     sta v_re+1
        lda #0
        sta v_p
v_r2:     sta $1800               ; ready (A 0)
        lda $1800               ; ATN: back to the DOS
        bmi v_wat
        lda #4
v_r0:     bit $1800
        beq v_r0
        nop
        nop
        nop
        nop
        lda $1800               ; 14: CLK bit 7, DATA bit 5 (2 and 0 here, 5 shifts)
        asl
        nop
        nop
        nop
        eor $1800               ; 26: CLK bit 6, DATA bit 4
        asl
        asl
        asl
        nop
        eor $1800               ; 38: CLK bit 3, DATA bit 1
        asl
        nop
        nop
        nop
        eor $1800               ; 50: CLK bit 2, DATA bit 0
        ldx #2
        stx $1800               ; busy
v_ki:     eor #0                  ; the jumpers' bits the shifts leave (v_m1's)
        sta (v_p),y
        eor v_ck
        sta v_ck
        lda #0
        iny
v_re:     cpy #0
        bne v_r2
        rts
v_w1e:
V1P     = 5
.assert v_w1e <= $0300 + V1P * 32, error, "sv: v_rx past the M-W pieces"
; v_blk: the block change ($D1A3's) with our skew and our write: the full buffer (GCR, v_enc's) written by job 0
; with the link $F11E gave before its bytes came, the channel moved on; then, a GCR block next, its own link
; from $F11E (v_m2 the first's): $F11E may read the BAM (once, at the first track change, buffer 3), and that
; read's GCR overflow ($01BA up) would take the received stream bytes at $01BF. $7F (the drive): the OPEN's. The write is waited for, then the DOS's own
; buffer toggle ($CF1E), as $D1A3: CLOSE of an empty last buffer needs the previous one.
; A DOS error (72 from $F11E, a job's after its retries) leaves through $E645.
v_blk:    lda v_bx
        lsr                     ; (C clear)
        adc #3
        sta v_wb
        lda #0                  ; the C64 sent the stream but for the link's and the checksum's groups: G0
        sta $30                 ; ($07, the link, b2 from $01BF) into $01BB-$01BF by the ROM's $F6D0
        lda $47
        sta $52
        lda $80
        sta $53
        lda $81
        sta $54
        lda $01bf
        sta $55
        lda #1
        sta $31
        ldy #$bb
        sty $34
        jsr $f6d0
        sty $50                 ; Y $C0: the GCR done (v_pre's test; a failed job decodes it back, $F969)
        lda v_wb                ; G64 (b255 at $FB, the checksum: x at $FC with the link, 0, 0) into $FB-$FF (v_g64)
        sta $31
        ldy #$fb
        sty $34
        lda ($30),y
        sta $52
        iny
        lda ($30),y
        eor $80
        eor $81
        sta $53
        jsr v_g64
        ldx v_bx
        lda $06,x               ; this block's track and sector to job 0's header
        sta $06
        lda $07,x
        sta $07
        lda #$e0
        sta $024d
        ldx #0
        jsr $d506
        sei                     ; the job loop now, not at its next IRQ: the block written here when the head is
        jsr $f2b0               ; there; else the IRQs go on with it
        cli
        ldx #0
        jsr $d599               ; waited, the DOS's retries, its error
        ldx $82                 ; the file's block count, as $D0C7's (CLOSE's directory entry, its empty-file test)
        inc $b5,x
        bne v_b1
        inc $bb,x
v_b1:
        jsr $d6d0               ; the channel at the next block
        lda #2
        jsr $d4c8
        ldy v_wn                ; a GCR block next: $80/$81 its link, the next block at our skew ($69, v_m2's),
        iny                     ; used in the BAM
        bne v_b3
; A GCR block next (33 ms to come), on the next track, its zone the same: the head there now, settled while it comes,
; not by the job loop (about 120 ms, a revolution lost). The DOS's half step ($FA2E, $4A's sign), twice
        lda $80
        jsr $f24b               ; its sectors
        cmp $43
        bne v_b4
        lda $80
        sec
        sbc $22
        tax
        inx
        cpx #3                  ; -1, 0, 1
        bcs v_b4
        asl
        beq v_b4
        sta $4a
        jsr $fa2e
        ldx #0                  ; 3.8 ms: Shrydar stepping, as srv5's pst has it (3.4 there)
        ldy #3
v_b5:   dex
        bne v_b5
        dey
        bne v_b5
        jsr $fa2e
        lda $80
        sta $22
v_b4:
; v_nx: the next block ($F11E) v_SK sectors on, past the wrap too. The stock ROM's takes one more sector off there,
; JiffyDOS's does not: $81 goes to the sector before the target, $69 is 1 (v_m2). ($43: the sectors of the head's
; track; another zone's only moves where the ROM wraps)
v_nx:     jsr $de3e             ; ($F11E's start: $80/$81 this block's)
        lda $81
        clc
        adc #v_SK - 1
        cmp $43
        bcc v_n2
        sbc $43
v_n2:     sta $81
        jmp $f121
v_b3:     rts
; v_wnx: a block. Ready (CLK low), the C64's answer (DATA low), then busy (DATA held) and v_rx: the count (0:
; the end), the bytes into the channel's buffer, the XOR of all. Good: the next ready (CLK low) is the
; verdict, or the end's. Bad: both let go until the C64's DATA, then the block again from its start
v_wnx:    jsr $df93               ; the channel's active buffer
        asl
        sta v_bx
        jsr v_hs
        jsr v_r1                ; the count
        lda v_t
        sta v_wn
        beq v_w4                ; (the end: no pointer stored)
        ldx v_bx                ; bytes for a full buffer: its block change first, so a file that ends on a
        lda $99,x               ; block's last byte allocates no block past it (CLOSE writes the full one)
        bne v_w3
        cli
        jsr v_blk
        sei
v_w3:     ldx v_bx                ; the bytes into the buffer
        lda $9a,x
        sta v_p+1
        ldy v_wn
        iny
        bne v_w6
        lda #$fd                ; count 255, GCR (v_enc's): stream 69..319, b255, x into the buffer's $00-$FC,
        jsr v_rx                ; Y 0 (the INY)
        lda #1                  ; then b2 and stream 5..68 into $01BF-$01FF
        sta v_p+1
        ldy #$bf
        lda #0
        jsr v_rx
        beq v_w4                ; Y 0: the buffer full
v_w6:     lda $99,x               ; plain: from its pointer, as the DOS's $CFF1, and past them
        tay
        clc
        adc v_wn
        jsr v_rx
v_w4:     tya                     ; the pointer past them, stored when the XOR is good (a bad block: none moved)
        pha
        jsr v_r1                ; the XOR (into v_ck: 0 when good)
        pla
        ldx v_ck
        bne v_bad
        ldx v_wn
        beq v_we
        ldx v_bx
        sta $99,x
v_wj:     jmp v_wnx
v_bad:    lda #0                  ; bad: both let go until the C64's DATA, then the block again
        .byte $2c               ; BIT abs: over the LDA #8
v_we:     lda #$08                ; the end: ready, the C64's answer, then v_wfix
        sta $1800
        jsr v_wdl
        ldx v_ck
        bne v_wj
        jmp v_wat
; v_pre: the data's checksum ($3A) and GCR ($F78F, $50 set), once: a job's retry finds them done.
; Z set: the disk is protected
v_pre:    lda v_wb
        sta $31
        lda $50
        bne v_p1
        jsr $f5e9
        sta $3a
        jsr $f78f               ; the buffer to GCR (69 bytes at $01BB, the rest in place)
v_p1:     lda $1c00
        and #$10
        rts
v_wend:
v_WN      = v_wend - $0300
        .org v_wimg + v_WN
.assert v_WN <= 512, error, "sv: the writer past buffer 1"
; The stack page between the DOS's stack (SP from $45 down) and its GCR overflow, but for one byte:
; an OPEN for write sets the pointer of the channel's second buffer, none yet ($FF), by STA $0099,Y with Y
; $FE ($DCCB in the stock ROM, $DCCF in the 1541-II's), so $0197 becomes $02. v_wb sits there: v_blk writes
; it before every job. A read's GCR overflow starts at $01BA (a write's at $01BB), so the image ends at $01B9.
v_simg:
        .org $0146
; v_job: job 0's execute ($E0) code: the job loop has the head on $06's track. v_pre,
; the DOS's header search ($F510), v_wr. Status 1, or 8 (26) on a protected disk; $F510's own 20 when no header.
v_job:    jsr v_pre
        beq v_wp
        jsr $f510               ; the header of $06/$07 (none: 20 by $F969, the buffer decoded, $50 clear)
        jsr v_wr
        lda #1
        .byte $2c               ; BIT abs: over the LDA #8
v_wp:     lda #$08
        ldx #0                  ; no decode back (v_blk writes the buffer anew)
        stx $50
        jmp $f969
; v_wr: after the header: the gap, sync and 325 bytes as the format has them (the loop's shape after
; WarpSpeed's, owner's grant 2026-12-09), then read mode. Y 0 at the end
v_wr:     ldx #9                  ; the header gap
v_j2:     bvc v_j2
        clv
        dex
        bne v_j2
        lda #$ff
        sta $1c03
        lda $1c0c
        and #$1f
        ora #$c0
        sta $1c0c               ; write
        lda #$ff
        ldx #5                  ; the sync
        sta $1c01
        clv
v_j3:     bvc v_j3
        clv
        dex
        bne v_j3
        ldy #$bb
v_j4:     lda $0100,y
v_j5:     bvc v_j5
        clv
        sta $1c01
        iny
        bne v_j4
        jmp v_j6                ; over v_wb
.assert * <= $0197, error, "sv: the job's first part past $0197"
        .res $0197 - *
v_wb:     .byte 0                 ; the data buffer's page (v_job's); the OPEN's $02 lands here
v_j6:     lda ($30),y
v_j7:     bvc v_j7
        clv
        sta $1c01
        iny
        bne v_j6
v_j8:     bvc v_j8
        lda $1c0c
        ora #$e0
        sta $1c0c               ; read
        sty $1c03               ; Y 0: port A in
        rts
; v_g64: the checksum's group (b255 in $52, the checksum in $53, 0, 0) by $F6D0, as the stock ROM's $F7D9 tail
; (JiffyDOS's 1541-II ROM has other code there; $F6D0 and $F78F are the same entries in both)
v_g64:    lda #0
        sta $54
        sta $55
        jmp $f6d0
v_send:
v_SN      = v_send - $0146
        .org v_simg + v_SN
.assert $0146 + (v_SN + 31) & $1e0 <= $0200, error, "sv: v_up's last piece past the stack page"
.assert v_send <= $01ba, error, "sv: the job into the GCR overflow (a read's starts at $01BA)"
svall:
SVB     = IMGB + BOOTN + IMGN + FASTN ; stored under I/O right after the drive side, the images with the code
.assert SVB + (svall - svo) <= $e000, error, "sv: the SAVE past the I/O page's RAM"
v_io    = SVB - svo            ; a run address in the block plus v_io: where it is stored
        .org svsrc + (svall - svo)
; The M-E tails: code run in the command buffer ($0205 on; v_m3's arguments there first), sent after the
; M-E's address (v_kme). A command is at most 41 bytes ($0200-$0228). Stored at SVX (hookins.s), right after the
; resident part, below UT1: v_src reads them there
svxsrc:
.ifndef BENCH
v_sto   = v_stoi + v_x
        .include "svsto.inc"
.endif
v_m0i:
        .org $0205
; v_m0: drive 1's BAM buffer ($AD: channel 6's, as $F10F finds it; drive 0's is $B4), idle (bit 7; $FF: none) and
; no job pending there: its job slot 1, so the DOS may take it for the write channel's second buffer ($D339 takes
; an idle buffer only at 0 or 1). A 1541 has no drive 1: the file search tries it, the controller fails the BAM
; read with $0F ($F2CD) and the buffer stays $AD's, never valid. The 1541-II ROM's $FF3B also takes $0F; the
; original 1541 ROM and JiffyDOS's 1541-II ROM do not. Without this, under those, the write channel kept off it,
; the CLOSE read drive 0's BAM into buffer 1 (so the next SAVE was the ROM's) and an OPEN that needed a new
; directory sector got 70 (a block it took left taken in the BAM)
v_m0:     ldx $ad
        bpl v_m0a
        inx
        beq v_m0a
        lda $7f,x               ; (X: $81 + the buffer)
        bmi v_m0a
        lda #1
        sta $7f,x
v_m0a:    rts
v_m0e:
        .org v_m0i + (v_m0e - v_m0)
v_m1i:
        .org $0205
v_m1:     lda $69                 ; the DOS's interleave, for v_wfix
        sta v_wil
        lda $1800               ; v_rx's constant: the jumpers J ($60) end as J ^ J << 1
        and #$60
        sta v_ki+1
        asl
        eor v_ki+1
        sta v_ki+1
        lda $024f               ; buffers 0 and 1 ours (the writer): neither the OPEN nor a write buffer lands there
        ora #3
        sta $024f
        rts
v_m1e:
        .org v_m1i + (v_m1e - v_m1)
v_mui:
        .org $0205
v_mu:     tsx                     ; the rest of the writer by v_rx: $0300 + V1P pieces up to v_wend, then v_job's
        stx v_sp                ; page, then the XOR
        jsr v_hs
        ldy #V1P * 32
        lda #0
        jsr v_rx
        inc v_p+1
        lda #<v_wend
        jsr v_rx
        lda #1
        sta v_p+1
        ldy #$46
        lda #<v_send
        jsr v_rx
        jmp v_fin
v_mue:
        .org v_mui + (v_mue - v_mu)
v_m2i:
        .org $0205
v_m2:     lda #1                  ; v_nx's skew for the save (v_wfix puts the DOS's back)
        sta $69
        lda #$40                ; the BAM to disk at CLOSE, not at each track change: $EFF1 skips it with bit 6
        sta $02f9               ; set, as in the DOS's scratch and validate (the M-E's end, $C194, zeroes it)
        lda $022c               ; SA 1's channel
        and #$0f
        sta $82
        lda #1
        sta $83
v_m2j:    bit v_nx                ; JSR (the C64's, sg4) when the first block is GCR: its link before its bytes (v_blk)
        tsx                     ; v_wat's way back to the DOS from any depth
        stx v_sp
        jmp v_wnx
v_m2e:
        .org v_m2i + (v_m2e - v_m2)
v_m3i:
        .org $0208
; v_m3: v_sto's: v_wfix, then the DOS's error again as it left it ($0205: the error, BCD; its track, sector)
v_m3:     jsr v_wfix
        ldx $0206
        stx $80
        ldx $0207
        stx $81
        ldx #$61                  ; as if SA 1's byte had met it: $E645 frees the file's channel (no entry,
        stx $84                   ; no BAM: the ROM's SAVE's "*" file), CLOSE 1 then finds nothing
        lda $0205
        jmp $e645
v_m3e:
        .org v_m3i + (v_m3e - v_m3)
.assert v_m0e <= $0229 && v_m1e <= $0229 && v_mue <= $0229 && v_m2e <= $0229 && v_m3e <= $0229, error, "sv: an M-E past the command buffer's 41 bytes"
svxend:
SVXN    = svxend - svxsrc
SVX     = rend                 ; right after the resident part (hookins copies it after that part's pages)
v_x     = SVX - svxsrc         ; an image's address in the PRG plus v_x: where it is stored
.ifndef BENCH
VENC    = $ff00
encsrc:
        .org VENC
; v_enc (C64; resident at VENC, $FF00 up: blog's in a BENCH build, no v_enc there): the block's v_wc bytes from ($AC) (the first block's 252 after the load
; address, staged in the two bytes before them and put back) to the GCR of groups 1..63 in OUT: OUT[0] b2,
; OUT[s - 4] the stream's byte s (5..319), OUT[316] b255, OUT[317] x, the XOR of b2..b255 (the drive's groups 0
; and 64, $F6D0's, take the link and the checksum). v_cx: $FF and OUT's XOR. ve_p ($A4, the KERNAL's IEC scratch) is ($AC)
; moved back 256 - v_wc (b i at (ve_p),i). Per group, a b c d to o0..o4: o0 TH0[ah] | TH5[al], o1 TL5[al] | TH2[bh] | TH7[bl],
; o2 TL7[bl] | TH4[ch], o3 TL4[ch] | TH1[cl] | TH6[dh], o4 TL6[dh] | TH3[dl]. $02, $FB-$FE (hm9's) its scratch
ve_t    = $02
ve_o    = $fb
ve_u    = $fe
ve_p    = $a4
v_enc:  lda $ac                 ; ve_p: ($AC) + v_wc - 256
        clc
        adc v_wc
        sta ve_p
        lda $ad
        adc #$ff
        sta ve_p + 1
        ldy #3                  ; b2, b3 kept (the first block's load address over them)
        lda (ve_p),y
        pha
        dey
        lda (ve_p),y
        pha
        ldx v_wc
        inx
        inx
        beq ve1
        lda $c1
        sta (ve_p),y
        iny
        lda $c2
        sta (ve_p),y
ve1:    lda #<(OUT - 2)         ; group g's o j at (ve_o),4g-1+j: ve_o OUT - 2 + g - 1
        sta ve_o
        lda #>(OUT - 2)
        sta ve_o + 1
        lda #$ff
        sta v_cx
        ldy #3
vea:    lda (ve_p),y             ; a
        and #15
        tax
        lda v_TB + 144,x        ; TL5
        sta ve_u
        lda v_TB + 80,x         ; TH5
        sta ve_t
        lda (ve_p),y
        lsr
        lsr
        lsr
        lsr
        tax
        lda v_TB,x              ; TH0
        ora ve_t
        sta (ve_o),y            ; o0
        eor v_cx
        sta v_cx
        iny
        lda (ve_p),y             ; b
        and #15
        tax
        lda v_TB + 176,x        ; TL7
        sta ve_t
        lda v_TB + 112,x        ; TH7
        ora ve_u
        sta ve_u
        lda (ve_p),y
        lsr
        lsr
        lsr
        lsr
        tax
        lda v_TB + 32,x         ; TH2
        ora ve_u
        sta (ve_o),y            ; o1
        eor v_cx
        sta v_cx
        iny
        bne vec                 ; (always: over the loop's way back)
veh:    bne vea
vec:    lda (ve_p),y             ; c
        lsr
        lsr
        lsr
        lsr
        tax
        lda v_TB + 128,x        ; TL4
        sta ve_u
        lda v_TB + 64,x         ; TH4
        ora ve_t
        sta (ve_o),y            ; o2
        eor v_cx
        sta v_cx
        lda (ve_p),y
        and #15
        tax
        lda v_TB + 16,x         ; TH1
        ora ve_u
        sta ve_u
        iny
        lda (ve_p),y             ; d
        and #15
        tax
        lda v_TB + 48,x         ; TH3
        sta ve_t
        lda (ve_p),y
        lsr
        lsr
        lsr
        lsr
        tax
        lda v_TB + 96,x         ; TH6
        ora ve_u
        sta (ve_o),y            ; o3
        eor v_cx
        sta v_cx
        lda v_TB + 160,x        ; TL6
        ora ve_t
        iny
        sta (ve_o),y            ; o4: at the next group's a
        eor v_cx
        sta v_cx
        inc ve_o
        cpy #$ff
        bne veh
        lda (ve_p),y            ; b255
        sta OUT + 316
        dey
ve2:    eor (ve_p),y            ; x: b255 ^ b254 .. b2
        dey
        cpy #1
        bne ve2
        sta OUT + 317
        iny
        eor (ve_p),y            ; v_cx ^ x ^ b2 ^ b255 (b3 .. b254)
        eor OUT + 316
        eor v_cx
        sta v_cx
        lda (ve_p),y            ; b2
        sta OUT
        pla                     ; b2, b3 back
        sta (ve_p),y
        iny
        pla
        sta (ve_p),y
        rts
encend:
.assert >(OUT - 2) = >(OUT - 2 + 62), error, "sv: v_enc's OUT pointer carries"
        .org encsrc + (encend - VENC)
ENCN    = encend - VENC
.assert VENC + ENCN <= $fffa, error, "sv: v_enc into the vectors"
.endif
.assert SVX + SVXN <= UT1, error, "sv: SVX into UT1"
