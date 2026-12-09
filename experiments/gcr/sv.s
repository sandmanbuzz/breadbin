; sv.s: the SAVE (fast2-save-plan.md, "Writer A"). Stored under I/O at SVB (hookins.s), copied onto UT1.. by hsv
; and run there, the KERNAL out, IRQs off, the caller's zero page and $FFFA-$FFFF set aside (hm9). The DOS keeps
; the file: OPEN 1 (the ROM SAVE's own: the DOS makes the entry, checks the name, write protect, room), the load
; address by the DOS's own path, then our writer (v_wgo, below) into drive buffer 0 ($0300) by M-W and M-E. It
; takes the body over CLK and DATA (v_wrx: CLK the strobe, one bit an edge, no timing on the C64: badlines and
; sprites only slow it) straight into the channel's buffer, and each full block goes through the DOS's own block
; change ($D1A3: the next block allocated in the BAM, this one linked, written and verified), so the result is
; the stock SAVE's, block for block. CLOSE 1 (the DOS's) writes the last block, the entry and the BAM. Job 0
; stays idle: before the OPEN, M-R finds buffer 0 free (bufuse $024F bit 0), the writer goes in and v_wcl marks
; it used, so neither the OPEN (it takes buffer 0 when it must start a directory block) nor the second write
; buffer lands on it; v_wfix gives it back on every way out (a DOS error inside the block change never returns:
; the C64 times out and runs v_wfix by M-E). Not for us (V, the original ISAVE, as if we had not been there): a
; wildcard in the name, an empty or backward range, one past $CFFF, one the caller's BASIC ROM hides, a drive
; that does not answer, buffer 0 held by a file of the caller's, a DOS error on OPEN.
.macro kcl t                    ; kcall (hookres.s), defined here first: X lost
        ldx #<t
        stx kj + 1
        ldx #>t
        stx kj + 2
        jsr kc
.endmacro
.ifndef v_SK
v_SK    = 6                     ; Writer B's skew: the next block this many sectors on
.endif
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
        jsr lsn                 ; M-R $024F: buffer 0 ($0300) free?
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
        lsr
        bcs svp                 ; a file of the caller's holds it: the ROM's SAVE
        lda #<v_wimg            ; the writer: M-W to $0300, then its job to $0146
        sta v_us
        lda #>v_wimg
        sta v_us+1
        lda #0
        ldx #3
        ldy #v_WN
        jsr v_up
        lda #$46
        ldx #1
        ldy #v_SN
        jsr v_up
        lda #<v_wcl
        jsr v_kme                 ; M-E v_wcl: buffer 0 the writer's before the OPEN can take it
        lda #$f1                ; OPEN 1,8,1,"NAME": the ROM SAVE's
        jsr lsa
        jsr knm
        jsr rderr               ; TALK 15: no CLOSE, the file stays open
        beq sg4
        lda #<v_wfix              ; 63, 26, 72: nothing open; buffer 0 back, the ROM's SAVE again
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
        lda #<v_wgo
        jsr v_kme                 ; M-E v_wgo: the drive is ours after this UNLISTEN
        lda $dd00               ; the bank bits, TXD; ATN, CLK and DATA let go
        and #$07
        sta v_sb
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
        jsr v_rdy
        bcs v_sto
        lda v_wc
        beq v_sd4                 ; none: the end told
        jsr v_sby
        ldy #0
v_sd2:    lda ($ac),y
        jsr v_sby
        iny
        cpy v_wc
        bne v_sd2
        lda v_sb
        sta $dd00
        tya
        clc
        adc $ac
        sta $ac
        bcc v_sd3
        inc $ad
v_sd3:    lda #254
        bne v_sd0
v_sd4:    jsr v_sby
        lda v_sb
        sta $dd00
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
        lda v_er
        beq v_se5
        lda #$83                  ; the ROM's SAVE after a DOS error: its bytes and the CLOSE met no listener
        sta v_st
v_se5:    ldx #v_smw - svst         ; M-W v_wer: the error, its track and sector
        jsr kss
        lda #<v_wer
        jsr kout
        lda #>v_wer
        jsr kout
        lda #3
        jsr kout
        ldy #0
v_se4:    lda v_er,y
        jsr kout
        iny
        cpy #3
        bne v_se4
        jsr kul
        lda #<v_wfix
        jsr v_kme
        jmp v_sd5
; v_up: M-W Y bytes from v_us on (moved on) to the drive's X:A, 32 at a time
v_up:     sta v_ud
        stx v_dh
        sty v_wl
v_u1:     ldx #v_smw - svst
        jsr kss
        lda v_ud
        jsr kout
        lda v_dh
        jsr kout
        lda v_wl
        cmp #33
        bcc v_u2
        lda #32
v_u2:     sta v_wc
        jsr kout
        ldy #0
v_u3:     lda $ffff,y
v_us      = v_u3 + 1
        jsr kout
        iny
        cpy v_wc
        bne v_u3
        jsr kul
        tya
        clc
        adc v_us
        sta v_us
        bcc v_u4
        inc v_us+1
v_u4:     tya
        clc
        adc v_ud
        sta v_ud
        lda v_wl
        sec
        sbc v_wc
        sta v_wl
        bne v_u1
        rts
; v_kme: M-E $03xx (A the low byte)
v_kme:    pha
        ldx #v_sme - svst
        jsr kss
        pla
        jsr kout
        lda #3
        jsr kout
        jmp kul
; v_rdy: the drive's ready (CLK low, DATA high), our answer (DATA low), its CLK let go, our start (CLK low).
; C set: no ready in about 5 s
v_rdy:    lda #0
        sta v_t0
        sta v_t1
        lda #5
        sta v_t2
v_ry1:    lda $dd00
        and #$c0
        cmp #$80
        beq v_ry2
        dec v_t0
        bne v_ry1
        dec v_t1
        bne v_ry1
        dec v_t2
        bne v_ry1
        sec
        rts
v_ry2:    lda v_sb
        ora #$20
        sta $dd00
v_ry3:    bit $dd00
        bvc v_ry3
        lda v_sb
        ora #$10
        sta $dd00
        clc
        rts
; v_sby: A to the drive, bit 7 first: each bit's DATA (low: 1) with a CLK edge (let go, then low), the edges at
; least 30 cycles apart and 60 between bytes (v_wrx's worst). Y kept
v_sby:    sta v_sv
        ldx #12
v_sy0:    dex
        bne v_sy0
        ldx #4
v_sy1:    asl v_sv
        lda v_sb
        bcc v_sy2
        ora #$20
v_sy2:    sta $dd00
        nop
        nop
        nop
        nop
        nop
        nop
        asl v_sv
        lda v_sb
        ora #$10
        bcc v_sy3
        ora #$20
v_sy3:    sta $dd00
        nop
        nop
        nop
        nop
        nop
        dex
        bne v_sy1
        rts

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
        jsr $f11e               ; $80/$81: the next block at our skew ($69, v_wgo's), used in the BAM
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
        lda #$e0
        sta $024d
        ldx #0
        jsr $d506               ; X kept
        jsr $d599               ; waited, the DOS's retries, its error
        ldx $82                 ; the file's block count, as $D0C7's (CLOSE's directory entry, its empty-file test)
        inc $b5,x
        bne v_b1
        inc $bb,x
v_b1:
        jsr $cf1e               ; the DOS's double buffer: CLOSE goes back to this one if the next stays empty
        jsr $d6d0               ; the channel at the next block
        lda #2
        jmp $d4c8
v_wcl:    lda $69                 ; the DOS's interleave, for v_wfix
        sta v_wil
        lda $024f               ; buffer 0 ours (this code): neither the OPEN nor the second write buffer lands here
        ora #1
        sta $024f
        rts
v_wgo:    lda #v_SK               ; our skew for the save (v_wfix puts the DOS's back)
        sta $69
        lda $022c               ; SA 1's channel
        and #$0f
        sta $82
        lda #1
        sta $83
v_wnx:    sei
        jsr $df93               ; the channel's active buffer
        asl
        tax
        lda #$08                ; ready: CLK low
        sta $1800
v_w0:     lda $1800               ; the C64's DATA let go (its last bit may have been a 1)
        bmi v_wat
        lsr
        bcs v_w0
v_w1:     lda $1800               ; its answer: DATA low
        bmi v_wat
        lsr
        bcc v_w1
        lda #0
        sta $1800
v_w2:     lda $1800               ; its start: CLK low
        and #4
        beq v_w2
        jsr v_wrx                 ; the count: 0 the end
        beq v_wfix
        sta v_wn
v_w3:     jsr v_wrx
        sta ($99,x)             ; as the DOS's $CFF1
        inc $99,x
        dec v_wn
        bne v_w3
        lda $99,x
        bne v_wnx
        cli
        jsr v_blk
        jmp v_wnx
v_wat:
v_wfix:   lda v_wil               ; the DOS's interleave again (an error in $F11E left ours)
        sta $69
        lda #0                  ; the bus let go, buffer 0 back
        sta $1800
        lda $024f
        and #$fe
        sta $024f
        cli
        lda v_wer                 ; v_sto's: the DOS's error again, as it left it
        beq v_wf1
        ldx v_wtk
        stx $80
        ldx v_wsc
        stx $81
        ldx #$61                  ; as if SA 1's byte had met it: $E645 frees the file's channel (no entry,
        stx $84                   ; no BAM: the ROM's SAVE's "*" file), CLOSE 1 then finds nothing
        jmp $e645
v_wf1:    rts
; v_wrx: a byte from the C64 (v_sby): 4 times a CLK let go and a CLK low, DATA read after each. X kept
v_wrx:    ldy #4
v_wr1:    lda $1800
        and #4
        bne v_wr1
        lda $1800
        lsr
        rol v_wv
v_wr2:    lda $1800
        and #4
        beq v_wr2
        lda $1800
        lsr
        rol v_wv
        dey
        bne v_wr1
        lda v_wv
        rts
v_wend:
v_WN      = v_wend - $0300
        .org v_wimg + v_WN
.assert v_WN < 256, error, "sv: the writer past buffer 0"
; The stack page between the DOS's stack (SP from $45 down) and its GCR overflow, but for one byte:
; an OPEN for write sets the pointer of the channel's second buffer, none yet ($FF), by STA $0099,Y with Y
; $FE ($DCCB in the stock ROM, $DCCF in the 1541-II's), so $0197 becomes $02. v_wb sits there: v_blk writes
; it before every job. A read's GCR overflow starts at $01BA (a write's at $01BB), so the image ends at $01B9.
v_simg:
        .org $0146
; v_job: job 0's execute ($E0) code. The job loop has the head on $06's track; write the data buffer
; (v_wb's page) to $07's sector with no verify pass: the checksum, the DOS's GCR ($F78F), its header
; search ($F510), then the gap, sync and 325 bytes as the format has them (the loop's shape after
; WarpSpeed's, owner's grant 2026-12-09). Status 1, or 8 (26) on a protected disk; $F510's own 20 when no header.
v_job:    lda v_wb
        sta $31
        jsr $f5e9               ; the data checksum
        sta $3a
        lda $1c00
        and #$10
        beq v_wp
        jsr $f78f               ; the buffer to GCR (69 bytes at $01BB, the rest in place)
        jsr $f510               ; the header of $06/$07
        ldx #9                  ; the header gap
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
v_wer:    .byte 0                 ; v_sto's M-W: the error (BCD), track, sector
v_wtk:    .byte 0
v_wsc:    .byte 0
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
        lda #1
        .byte $2c               ; BIT abs: over the LDA #8
v_wp:     lda #$08
        jmp $f969
v_wn:     .byte 0
v_wv:     .byte 0
v_send:
v_SN      = v_send - $0146
        .org v_simg + v_SN
.assert v_send <= $01ba, error, "sv: the job into the GCR overflow (a read's starts at $01BA)"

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
v_er:   .byte 0                 ; v_sto: the error, its track and sector (v_wer's order)
v_n0:   .byte 0
v_n1:   .byte 0
v_tm:   .byte 0
v_st:   .byte 0                 ; ST at the end
rml:    .byte 0                 ; the length (the gate's)
rmh:    .byte 0
v_sb:     .byte 0                 ; $DD00's bank bits and TXD
v_sv:     .byte 0
v_ud:     .byte 0
v_dh:     .byte 0
v_wl:     .byte 0
v_wc:     .byte 0
v_t0:     .byte 0
v_t1:     .byte 0
v_t2:     .byte 0
sv_e0:  .byte 0
sv_kx:  .byte 0
sv_ky:  .byte 0
svend:
SVN     = svend - svo
SVP     = (SVN + 255) / 256
SVB     = $e000 - SVP * 256
        .org svsrc + SVN
.assert svend <= BUFP, error, "sv: runs into BUFP"
