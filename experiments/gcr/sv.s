; sv.s: the SAVE (fast2-save-plan.md, "Writer B"). Stored under I/O at SVB (hookins.s), copied onto UT1.. by hsv
; and run there, the KERNAL out, IRQs off, the caller's zero page and $FFFA-$FFFF set aside (hm9). The DOS keeps
; the file: OPEN 1 (the ROM SAVE's own: the DOS makes the entry, checks the name, write protect, room), the load
; address by the DOS's own path, then our writer (v_wg2, below) into drive buffers 0 and 1 ($0300-$04FF) and its
; write job into the stack page ($0146) by M-W, started by M-E. The body comes in blocks (v_sd0..: a count, the
; bytes, their XOR): the drive's ready (CLK low), the C64's answer, then per byte four bit pairs on CLK and DATA
; 12 C64 cycles apart from a start edge (v_sby, v_rx), under a raster guard with sprites off. A bad XOR: both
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
v_wn    = $0205                 ; v_wnx: the bytes to come
v_ck    = $0206                 ; v_rx: the XOR
v_k     = $0207                 ; v_rx: the jumpers' bits its shifts leave (v_wg2)
v_t     = $0208                 ; v_r1: the byte
v_p     = $52                   ; v_rx: the page's pointer (the GCR's scratch: not in use while receiving)
v_bx    = $0209                 ; v_wnx: the channel's buffer, times 2
v_bp    = $020a                 ; v_wnx: its pointer at the block's start
v_sp    = $020b                 ; v_wat: SP in v_wg2
.ifndef v_RT
v_RT    = 4                     ; a block's tries
.endif
.ifndef v_SK
v_SK    = 10                    ; the next block this many sectors on ($F11E: one fewer past the wrap). DTB PAL
                                ; (VICE, a96b518): 8 1,561 B/s, 9 and 10 2,007, 11 1,873: 10 a sector of margin
.endif
; Our zero page: the caller's $02 and $FB-$FE are set aside with the rest (hm9) and put back on every way out
sv_e0   = $02                   ; rderr: the error's two digits
v_to    = $fb                   ; v_sby: the ready's wait
v_wc    = $fc                   ; the block's count
v_cx    = $fd                   ; the block's XOR
v_n1    = $fe                   ; v_sto: the number being read
svsrc:
        .org UT1
svo:    ldy #15                 ; no wildcard (the DOS's to refuse)
sg1:    lda pat,y
        cmp #'*'
        beq svp
        cmp #'?'
        beq svp
        dey
        bpl sg1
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
        bcc svp
        jmp sg3
svp:    jmp hpass
sg3:    lda #0
        sta $90
        jsr lsn                 ; M-R $024F: buffers 0 and 1 ($0300-$04FF) free?
        bit $90
        bmi svp                 ; no drive 8
        ldx #v_smr - svst
        jsr kss2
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
        lda #<(v_wimg + v_io)   ; the writer: M-W to $0300, then its job to $0146
        sta v_us
        lda #>(v_wimg + v_io)
        sta v_us+1
        lda #0
        ldx #3
        ldy #(v_WN + 31) / 32
        jsr v_up
        lda #<(v_simg + v_io)   ; v_up left v_us at the writer's last whole piece, past its end
        sta v_us
        lda #>(v_simg + v_io)
        sta v_us+1
        lda #$46
        ldx #1
        ldy #(v_SN + 31) / 32
        jsr v_up
        lda #<(v_m1i + v_x)     ; the M-E tails from SVX, in turn (v_m1, v_m2, v_m3: nothing else moves v_us)
        sta v_us
        lda #>(v_m1i + v_x)
        sta v_us+1
        ldy #v_m1e - v_m1
        lda #<v_m1
        ldx #>v_m1
        jsr v_kme               ; M-E v_m1: buffers 0 and 1 the writer's before the OPEN can take them
        lda #$f1                ; OPEN 1,8,1,"NAME": the ROM SAVE's
        jsr lsa
        jsr knm
        jsr rderr               ; TALK 15: no CLOSE, the file stays open
        beq sg4
        ldy #0                    ; 63, 26, 72: nothing open; buffer 0 back, the ROM's SAVE again
        lda #<v_wfix
        ldx #>v_wfix
        jsr v_kme
        jmp svp
sg4:    lda #$61                ; the load address, by the DOS's own path
        jsr lsa
        lda $c1
        sta $ac
        jsr kout
        lda $c2
        sta $ad
        jsr kout
        jsr kul
        ldy #v_m2e - v_m2
        lda #<v_m2
        ldx #>v_m2
        jsr v_kme                 ; M-E v_m2: the drive is ours after this UNLISTEN
        lda $dd00               ; the bank bits, TXD; ATN, CLK and DATA let go
        and #$07
        sta v_sb
        ora #$10
        sta v_sxi+1               ; v_sby's start: CLK low
        ldx #15                   ; v_sby's symbols with the bank bits: v_ta of a nibble's bits 3/1, v_tb of 2/0
v_sd9:    lda v_tab,x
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
        bpl v_sd9
        lda $d011                 ; v_sby's guard: (line + 1 - YSCROLL) & 6 not 0
        and #7
        eor #7
        clc
        adc #2
        sta v_sk+1
        lda #0                    ; no sprite DMA in v_sby's stores (hout puts them back); the screen stays on
        sta $d015
        lda #252                ; the first block's room: link, load address
v_sd0:    sta v_wc
        lda $ae                 ; the bytes left: min(room, end - pointer)
        sec
        sbc $ac
        tax
        lda $af
        sbc $ad
        bne v_sd1
        cpx v_wc
        bcs v_sd1
        stx v_wc
v_sd1:  inc v_nch
        lda #v_RT
        sta v_rt
; a block: the drive's ready, the count (0: the end), the bytes, the XOR of all; then its verdict: DATA let go
; with CLK low (its next ready: taken, written when full), or both let go (bad: our DATA, its CLK low, ours let
; go, the block again, v_RT times at most)
v_sr:     jsr v_rdy
        bcs v_sto
        lda v_wc
        jsr v_s1
        bcs v_sto
        lda v_wc                ; the XOR of the count and the bytes, in the drive's block change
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
        lda #$80                ; the drive's ready for the first byte: after its block change (v_wt's time)
        tax
        jsr v_wt
        bcs v_sto
        ldy #0                  ; C clear (v_wt)
        jsr v_sl
        bcs v_sto
v_sd6:    lda v_cx
        jsr v_s1
        bcs v_sto
        lda #$80                ; DATA let go (a good block's comes after its write)
        tax
        jsr v_wt
        bcs v_sto
        bit $dd00
        bvc v_sd7
        lda #0                    ; bad: our DATA, its ready, ours let go
        jsr v_dl
        bcs v_sto
        dec v_rt
        bne v_sr
        beq v_sto               ; no good block in v_RT tries: the drive's error, or 25 (v_se3)
v_sd7:    lda v_wc
        beq v_sd4                 ; the end taken
        clc
        adc $ac
        sta $ac
        bcc v_sd3
        inc $ad
v_sd3:    lda #254
        bne v_sd0
v_sd4:    lda #$40                ; the end: our DATA, its CLK let go (back in its DOS), ours let go
        jsr v_dl
v_sd5:    lda #$e1                ; CLOSE 1: the DOS writes the last block, the entry, the BAM
        jsr lsa
        jsr kul
        lda #$61                ; as the ROM's SAVE leaves it
        sta $b9
        lda v_st
        sta $90
        clc
        clv
        jmp hout
; v_sto: the drive gone from the session (a DOS error in its block change, 72, 25, ...: the DOS left for its
; idle loop, buffer 0 still ours). The message read ("nn,text,tt,ss": the error and the last two numbers), then
; v_wfix by M-E with them (the M-E's own parse set "00, OK"): buffer 0 back and the same error raised again
; ($E645 with A and $80/$81, as the DOS's own), then CLOSE as the ROM's SAVE does
v_sto:    inc v_nto
        lda v_sb
        sta $dd00
        lda #0
        sta $90
        jsr ktalk
        jsr acp
        asl
        asl
        asl
        asl
        sta v_er
        jsr acp
        and #$0f
        ora v_er
        sta v_er
v_se1:    bit $90
        bvs v_se3
        jsr acp
        cmp #13
        beq v_se3
        cmp #','
        bne v_se2
        lda v_n1                  ; a field ends: the last two numbers kept
        sta v_n0
        lda #0
        sta v_n1
        beq v_se1
v_se2:    and #$0f                ; n1 = 10 n1 + digit (garbage in the text field, dropped at its comma)
        sta v_tm
        lda v_n1
        asl
        asl
        adc v_n1
        asl
        adc v_tm
        sta v_n1
        jmp v_se1
v_se3:    jsr unt
        lda v_er                  ; "00, OK" (given up, or the drive late): 25, WRITE ERROR, never a success
        bne v_se6
        lda #$25
        sta v_er
v_se6:    lda #$83                  ; the ROM's SAVE after a DOS error: its bytes and the CLOSE met no listener
        sta v_st
        ldx #v_sme - svst         ; M-E v_m3: the error, its track and sector ($0205-$0207), then v_m3
        jsr kss
        lda #<v_m3
        jsr kout
        lda #>v_m3
        jsr kout
        lda v_er
        jsr kout
        lda v_n0
        jsr kout
        lda v_n1
        jsr kout
        lda #v_m3e - v_m3
        sta v_n
        jsr v_src
        jsr kul
        jmp v_sd5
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
; v_src: v_n bytes (1..255) from v_us on (moved past them) to the listener; the images are under I/O: RAM
; there for each read (IRQs off)
v_src:    ldy #0
v_u3:     lda hb35
        and #$fe
        sta $01
v_u7:     lda $ffff,y
v_us      = v_u7 + 1
        ldx hb35
        stx $01
        jsr kout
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
; v_sby: bytes to the drive (v_rx): v_sl ($AC),Y.. up to v_wc - 1 (C clear), v_s1 A alone. The nibbles first (X
; the high one, v_lo the low), then the drive's ready (both let go; CLK low: out of step, C set, as no ready in
; about 4 ms), then a raster line with no bad line in the next 63 cycles ((line - YSCROLL) & 7 in 1..6 at the
; read), then the start (CLK low) 12 cycles after the read and the symbols (v_ta, v_tb of each nibble) 12 apart,
; the last at 60, all let go 12 after it. C clear
v_s1:   ldy v_wc
        dey
        clc
        .byte $2c               ; over the LDA
v_sl:   lda ($ac),y
        tax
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
v_sg:   lda $d012               ; C clear
v_sk:   adc #0                  ; 1 - YSCROLL (v_sd9's)
        and #6
        beq v_sz
v_sxi:  lda #0                  ; the start (v_sd9's)
        sta $dd00               ; 12: the start
        lda v_ta,x
        nop
        nop
        sta $dd00               ; 24
        lda v_tb,x
        ldx v_lo
        sta $dd00               ; 36
        lda v_ta,x
        nop
        nop
        sta $dd00               ; 48
        lda v_tb,x
        nop
        nop
        sta $dd00               ; 60
        lda v_sb
        nop
        nop
        sta $dd00               ; 72: let go
        iny
        cpy v_wc
        bne v_sl
        clc
        rts
v_sz:   clc
        bcc v_sg
v_sw:   lda #0                  ; the ready: about 4 ms
        sta v_to
v_sw1:  bit $dd00
        bvc v_sq
        bmi v_sg
        dec v_to
        bne v_sw1
v_sq:   sec
        rts
.assert >v_sxi = >(v_sxi + 50), error, "sv: v_sby's timed part across a page"
; CLK $10 and DATA $20 of a nibble's bits 3 and 1 (its bits 2 and 0: the nibble shifted once)
v_tab:
.repeat 16, n
        .byte (n & 8) << 1 | (n & 2) << 4
.endrepeat


; kss: LISTEN 8, SECOND 15, svst from X to the byte with bit 7 (kss2: no LISTEN); knm: the name, UNLSN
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
knm:    ldy #0
kn1:    kcl gnm
        jsr kout
        iny
        cpy $b7
        bne kn1
        jmp unl
svst:
v_smw:    .byte "M-", 'W' | $80
v_sme:    .byte "M-", 'E' | $80
v_smr:    .byte "M-", 'R' | $80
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
; lsn: LISTEN 8, SECOND 15; lsa: LISTEN 8, SECOND A; kout: CIOUT A (X, Y kept); kul: UNLSN
lsn:    lda #$6f
lsa:    pha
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
v_er:   .byte 0                 ; v_sto: the error, its track and sector (v_m3's order)
v_n0:   .byte 0
v_tm:   .byte 0
v_st:   .byte 0                 ; ST at the end
rml:    .byte 0                 ; the length (the gate's)
rmh:    .byte 0
v_sb:     .byte 0                 ; $DD00's bank bits and TXD (absolute: v_sby's timed ORAs)
v_lo:     .byte 0                 ; v_sby: the low nibble (absolute: its timed LDX)
        .res (- *) & 15           ; v_ta and v_tb on 16: neither across a page
v_ta:     .res 16                 ; v_sby: the symbols with the bank bits (v_sd9)
v_tb:     .res 16
.assert >v_ta = >(v_ta + 15) && >v_tb = >(v_tb + 15), error, "sv: a v_sby table across a page (a cycle more in its timed LDAs)"
v_rt:     .byte 0                 ; the block's tries left
v_wv:     .byte 0                 ; v_wt: the value, the mask
v_wm:     .byte 0
v_ud:     .byte 0
v_dh:     .byte 0
v_wl:     .byte 0
v_n:      .byte 0
v_t0:     .byte 0
v_t1:     .byte 0
sv_kx:  .byte 0
sv_ky:  .byte 0
svend:                          ; the code hsv copies (SVP pages); the drive images stay under I/O (v_up reads them there)
SVN     = svend - svo
SVP     = (SVN + 255) / 256
.assert UT1 + SVP * 256 <= $ff00, error, "sv: hsv's whole-page copy past $FEFF (BENCH's log at $FF00, the vectors at $FFFA; BUFP and REC idle in a SAVE)"

; The writer (drive 8, $0300; fast2-save-plan.md, "Writer A")
v_wimg:
        .org $0300
v_jmp:    jmp v_job               ; job 0's execute ($E0) entry: the buffer's first byte
; v_blk: the block change ($D1A3's) with our skew and our write: the next block from the BAM, its link,
; the full buffer written by job 0, the channel moved on. The write is waited for, then the DOS's own
; buffer toggle ($CF1E), as $D1A3: CLOSE of an empty last buffer needs the previous one.
; A DOS error (72 from $F11E, a job's after its retries) leaves through $E645.
v_blk:    jsr $df93
        pha
        clc
        adc #3
        sta v_wb
        jsr $d1d3
        jsr $f11e               ; $80/$81: the next block at our skew ($69, v_m2's), used in the BAM
        lda #0
        jsr $d4c8
        lda $80
        jsr $cff1
        lda $81
        jsr $cff1
        pla
        asl
        tax
        lda $06,x               ; this block's track and sector to job 0's header
        sta $06
        lda $07,x
        sta $07
.ifndef v_NODIR
        jsr v_dir               ; written now when the head is there: no job
        bcs v_b2
.endif
        lda #$e0
        sta $024d
        ldx #0
        jsr $d506               ; X kept
        jsr $d599               ; waited, the DOS's retries, its error
v_b2:     ldx $82                 ; the file's block count, as $D0C7's (CLOSE's directory entry, its empty-file test)
        inc $b5,x
        bne v_b1
        inc $bb,x
v_b1:
        jsr $d6d0               ; the channel at the next block
        lda #2
        jmp $d4c8
; v_wfix: the DOS's interleave and the bus back, buffers 0 and 1 free
v_wfix:   lda v_wil               ; the DOS's interleave again (an error in $F11E left ours)
        sta $69
        lda #0                  ; the bus let go, buffers 0 and 1 back
        sta $1800
        lda $024f
        and #$fc
        sta $024f
        cli
        rts
v_wg2:    tsx                     ; (from v_m2) v_wat's way back to the DOS from any depth
        stx v_sp
        lda $1800               ; v_rx's constant: the jumpers J ($60) end as J ^ J << 1
        and #$60
        sta v_k
        asl
        eor v_k
        sta v_k
; v_wnx: a block. Ready (CLK low), the C64's answer (DATA low), then busy (DATA held) and v_rx: the count (0:
; the end), the bytes into the channel's buffer, the XOR of all. Good: the next ready (CLK low) is the
; verdict, or the end's. Bad: both let go until the C64's DATA, then the block again from its start
v_wnx:    sei
        jsr $df93               ; the channel's active buffer
        asl
        tax
        stx v_bx
        lda $99,x
        sta v_bp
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
        jsr v_r1                ; the count
        lda v_t
        pha
        sta v_wn
        tay
        beq v_w4
        ldx v_bx                ; bytes for a full buffer: its block change first, so a file that ends on a
        lda $99,x               ; block's last byte allocates no block past it (CLOSE writes the full one)
        bne v_w3
        cli
        jsr v_blk
        sei
        lda #2                  ; the pointer v_blk left (a bad XOR puts it back)
        sta v_bp
v_w3:     ldx v_bx                ; the bytes into the buffer from its pointer, as the DOS's $CFF1, and past them
        lda $9a,x
        sta v_p+1
        lda $99,x
        tay
        clc
        adc v_wn
        jsr v_rx
        ldx v_bx
        sty $99,x
v_w4:     jsr v_r1                ; the XOR (into v_ck: 0 when good)
        pla
        ldy v_ck
        bne v_bad
        tay
        bne v_wnx
v_we:     lda #$08                ; the end: ready, the C64's answer, then v_wfix
        sta $1800
        jsr v_wdl
v_wat:    ldx v_sp
        txs
        jmp v_wfix
v_bad:    lda #0                  ; both let go
        sta $1800
        jsr v_wdl
        ldx v_bx
        lda v_bp
        sta $99,x
        jmp v_wnx
; v_wdl: the C64's DATA low (ATN: back to the DOS)
v_wdl:    lda $1800
        bmi v_wat
        lsr
        bcc v_wdl
        rts
; v_rx: bytes from the C64 (v_sby) into (v_p),Y up to A (Y on: A there), each into v_ck by XOR; v_r1: one into
; v_t. Per byte: ready (DATA let go), then its start (CLK low) and four bit pairs on CLK and DATA, 12 C64 cycles
; apart; read 14, 26, 38, 50 cycles after the start's poll read (its latency up to 7: PAL's pairs are 12.18
; drive cycles, NTSC's 11.73, the reads at least 1.3 us after a pair's change, 1.6 before the next), then busy
; (DATA held). Each read shifted in as it comes (bits 3, 1 and 4 ours, 0; ATN's bit 7 and the jumpers' leave by
; the shifts but for v_k). A, X lost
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
        eor v_k
        sta (v_p),y
        eor v_ck
        sta v_ck
        lda #0
        iny
v_re:     cpy #0
        bne v_r2
        rts
; v_dir: job 0's write without the job loop, when the head is on $06's track, the motor up and no step under
; way ($20: bit 4, the motor-off countdown, may be set). The header from $06/$07 and the disk's ID, our search
; (as $F510's: X tries of a sync and 8 bytes), then v_wr. Carry set: written. Clear: the job then does it (a
; protected disk, no header in X tries: the DOS's retries and errors), with the GCR already done ($50 set)
v_dir:    sei                     ; the IRQ's job loop changes $20 and $22
        lda $20                 ; motor on ($3E 0 with it), not spinning up, no step
        and #$e0
        cmp #$20
        bne v_d8
        lda $22
        cmp $06
        bne v_d8
        lda #$ee                ; byte ready to V (SOE): the job loop sets it for a job, clears it leaving ($FABE)
        sta $1c0c
        lda #0
        sta $30
        jsr v_pre
        beq v_d8
        ldx #1                  ; $16-$19: the ID, the track and sector; $1A their XOR
v_d0:     lda $12,x
        sta $16,x
        lda $06,x
        sta $18,x
        dex
        bpl v_d0
        eor $19
        eor $16
        eor $17
        sta $1a
        jsr $f934               ; the header's GCR at $24
        ldx #$5a
v_d1:     lda #$d0                ; a sync within the timeout ($F556's)
        sta $1805
v_d2:     bit $1805
        bpl v_d8
        bit $1c00
        bmi v_d2
        lda $1c01
        clv
        ldy #0
v_d3:     bvc v_d3
        clv
        lda $1c01
        cmp $24,y
        bne v_d4
        iny
        cpy #8
        bne v_d3
        jsr v_wr
        sty $50                 ; Y 0: no decode back (v_blk writes the buffer anew)
        jsr $f98f               ; the motor's countdown again, as a job's end
        cli
        sec
        rts
v_d4:     dex
        bne v_d1
v_d8:     cli
        clc
        rts
; v_pre: the data's checksum ($3A) and GCR ($F78F, $50 set), once: a job after v_dir's try finds them done.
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
; v_job: job 0's execute ($E0) code, when v_dir could not: the job loop has the head on $06's track. v_pre,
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
v_wil:    .byte 10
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
v_m1i:
        .org $0205
v_m1:     lda $69                 ; the DOS's interleave, for v_wfix
        sta v_wil
        lda $024f               ; buffers 0 and 1 ours (the writer): neither the OPEN nor a write buffer lands there
        ora #3
        sta $024f
        rts
v_m1e:
        .org v_m1i + (v_m1e - v_m1)
v_m2i:
        .org $0205
v_m2:     lda #v_SK               ; our skew for the save (v_wfix puts the DOS's back)
        sta $69
        lda #$40                ; the BAM to disk at CLOSE, not at each track change: $EFF1 skips it with bit 6
        sta $02f9               ; set, as in the DOS's scratch and validate (the M-E's end, $C194, zeroes it)
        lda $022c               ; SA 1's channel
        and #$0f
        sta $82
        lda #1
        sta $83
        jmp v_wg2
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
.assert v_m1e <= $0229 && v_m2e <= $0229 && v_m3e <= $0229, error, "sv: an M-E past the command buffer's 41 bytes"
svxend:
SVXN    = svxend - svxsrc
SVX     = rend                 ; right after the resident part (hookins copies it after that part's pages)
v_x     = SVX - svxsrc         ; an image's address in the PRG plus v_x: where it is stored
.assert SVX + SVXN <= UT1, error, "sv: SVX into UT1"
