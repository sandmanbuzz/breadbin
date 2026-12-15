; hookres.s: the hook's resident glue (ld.s with HOOK; fast2.md, "Resident LOAD (loader lane F)"). hmain is
; ILOAD for a LOAD from device 8 (the stub, hookins.s, called it: the KERNAL and BASIC out, IRQs off). It
; takes the job of the ROM's ILOAD from its start ($93, $90, SEARCHING FOR) and either answers as the ROM
; would (C clear, X/Y and $AE/$AF the end, $90 $40, $B9 $60; or C set with A 0 BREAK or 5 DEVICE NOT PRESENT)
; or returns V set, its state put back, $B9 as it was: the stub runs the original ILOAD (the reasons below).
; Per LOAD: M-R $22 (I0 first only when the DOS does not know the head's track); boot.s by M-W, M-E; srv5
; streamed; the core (ld.s: the disk's ID from 18/0, the directory, the chain); QUIT (quit5); the DOS back
; (dwait). Kept between LOADs: the head's track ($22), nothing else on the drive.
LISTEN = $ffb1
SECOND = $ff93
CIOUT  = $ffa8
UNLSN  = $ffae
TALK   = $ffb4
TKSA   = $ff96
ACPTR  = $ffa5
UNTLK  = $ffab
SRCHNG = $f5af                  ; ILOAD's SEARCHING FOR (direct mode)
LDING  = $f5d2                  ; ILOAD's LOADING / VERIFYING (direct mode)

.macro kcall t                  ; a KERNAL call through the stub's kc (X lost; A in, A and C out)
        ldx #<t
        stx kj + 1
        ldx #>t
        stx kj + 2
        jsr kc
.endmacro

; hmain: (the stub sent a load, X 0, or a save, X $80)
hmain:  lda $01                 ; kc's banks for the way back
        sta hb35
        stx hmd
        txa
        bne hm0                 ; a save: neither $93 nor $90 (ISAVE's own)
        sta $93                 ; ILOAD's own start
        sta $90
hm0:    tsx
        stx hsp
        ldy $b7                 ; not for us: no name, a long one, a file open on device 8 (QUIT resets the drive)
        beq hpv
        cpy #17
        bcs hpv
        ldx $98
hm1:    dex
        bmi hm2
        lda $0263,x
        cmp #8
        bne hm1
hpv:    ldx rst                 ; TEMP debug
        stx $dbe7
        ldx hmd                 ; V: the original ILOAD or ISAVE (X the mode)
        bit hv
        rts
hm2:    ldy #0                  ; the name into pat ($A0 after it): no drive, no type or mode (':' ','), no
hm3:    kcall gnm                ; directory ('$'), no '@', no "*" alone (the DOS's last file). A SAVE may
        cmp #','                ; name a drive and replace ("@0:", "0:": its OPEN's to read; sv.s checks for
        beq hpv                 ; wildcards), not a type or mode
        bit hmd
        bmi hm3s
        cmp #':'
        beq hpv
hm3s:   sta pat,y
        iny
        cpy $b7
        bne hm3
        lda #$a0
hm4:    cpy #16
        beq hm5
        sta pat,y
        iny
        bne hm4
hm5:    bit hmd
        bmi hm6
        lda pat
        cmp #'$'
        beq hpv
        cmp #'@'
        beq hpv
        cmp #'*'
        bne hm6
        lda pat + 1
        cmp #$a0
        beq hpv
hm6:
.ifdef RES
        lda #0                  ; RES: srv5 still in drive 8 from the last LOAD? Asked before any ATN (any
        sta hrs                 ; ATN hands it back): it answers the probe, then ignores ATN for about 5 ms,
        ldy #2                  ; the bus scan's time
        jsr hprb
        bcc hm6a
        jsr hbus
        bcc hm6b                ; another device: srv5's deaf time out, then the original ILOAD's ATN hands
        inc hrs                 ; drive 8 back
        bne hm9
hm6a:
.endif
        jsr hbus                ; another device on the bus would answer the up-link's ATN edges: rst 11, the
        bcs hm9                 ; original ILOAD before drive 8 leaves its DOS
hm6b:
.ifdef RES
        jsr hdef
.endif
        lda #11
        sta rst
        bne hpv
hm9:
.ifdef RES
        lda hrs                 ; srv5 resident: drive 8 is a 1541 (it ran srv5)
        bne hm9z
.endif
.ifdef H81
        bit hmd                 ; the 1581 build: no SAVE (the 1541's would run on a 1581), and a 1581 only
        bmi hm9n
.endif
        jsr hty                 ; not a 1541 (a 1581 would run boot.s as 6502 code from its buffer RAM): the
        bcc hm9z                ; original ILOAD or ISAVE, rst 12
hm9n:
        lda #12
        sta rst
        jmp hpv
hm9z:   lda $d015               ; ours from here: the screen and the sprites off for the LOAD or SAVE (no bad
        ldx #$7f                ; (the keyboard's RUN/STOP row, whatever the caller left there: hstop, sv's v_sdg)
        stx $dc00
        sta hd15                ; lines, no sprite DMA: zone 3 reads in 3 revolutions, not 4); hout puts them
        lda $d011               ; back. KERNAL loader only: not approved for breadbin's own kernel
        and #$7f
        sta hd11
        and #$6f
        sta $d011
        lda #0
        sta $d015
        lda $b9                 ; the state that is put back on every way out
        sta hsa
        lda $02
        sta hz
        ldx #3
hm7:    lda $fb,x
        sta hz + 1,x
        dex
        bpl hm7
        lda $dd00
        sta sdd00
        lda $dd02
        sta sdd02
        lda $dc0e
        sta hcra
        and #$80                ; the TOD clock's 50/60 Hz bit stays as the caller left it for the whole LOAD
        sta cra2 + 1            ; (DTB times with that clock): into h4's CRA values, RAM under the KERNAL
        sta cra4 + 1
        ora #$11
        sta cra1 + 1
        sta cra3 + 1
        lda $dc0f
        sta hcrb
        ldx #5                  ; RAM $FFFA-$FFFF (the caller's, its NMI and IRQ while the KERNAL is out): ours
hm8:    lda $fffa,x             ; for the load, an RTI each
        sta hvec,x
        lda hvx,x
        sta $fffa,x
        dex
        bpl hm8
        lda #0
        sta rst
        sta ncmd
        sta nacc
        sta nplc
        sta nrej
        sta nres
        sta sesf
.ifdef BENCH
        sta logn
.endif
        bit hmd
        bpl hm9l
        jmp hsv
hm9l:   kcall SRCHNG
        lda #$60                ; as ILOAD (its OPEN's secondary address)
        sta $b9
.ifdef RES
        lda hrs
        beq hm10
        ldx #12
        jsr snap                ; tk: none (srv5 resident: no M-R, M-W, M-E, stream)
        jsr mkut
        jmp hb5
hm10:
.endif
.ifdef H81
        jmp h81m
.else
        lda #<IMGB              ; boot.s to BUFP for the M-W
        ldx #>IMGB
        ldy #>BUFP
        jsr hcp1
        jsr kboot
        bcc hb1
        lda #1                  ; rst 1: a KERNAL call, the error channel or the ID
        sta rst
        jmp hpass               ; the DOS untouched (I0 aside): the original ILOAD
hb1:    ldx #12
        jsr snap                ; tk: the I0, the M-W and the M-E
        lda #<(IMGB + BOOTN)
        ldx #>(IMGB + BOOTN)
        jsr hcp4
        lda #<IMGA
        sta cnt
        lda #>IMGA
        sta cnt + 1
        jsr pboot
        lda res
        bne hb2
.if IMGN > 1024
        lda #<(IMGB + BOOTN + 1024)
        ldx #>(IMGB + BOOTN + 1024)
        jsr hcp4
        lda #<(IMGN - 1024)
        sta cnt
        lda #>(IMGN - 1024)
        sta cnt + 1
        jsr pstr
.endif
        jsr mkut                ; (UT1 was the stream's stage)
        jsr hfst
hb5:    inc sesf                ; srv5 may run from here on: every way out QUITs first
.ifdef RES
        lda #5                  ; RES: init's check (about 55 ms) before idle; a try is about 27 ms
.else
        lda #3
.endif
        sta tries
hb3:    jsr pss
        lda res
        beq hb4
        dec tries
        bne hb3
        lda #3                  ; no session
        jmp fback
hb2:    lda #2                  ; no "up" from boot.s
        jmp fback
hb4:    ldx #0
        jsr snap                ; tb: srv5 in a session
        jmp rmain
.endif
; hsv: a SAVE (sv.s): srv5's deaf time out if it was resident (its next ATN hands drive 8 back), then the
; SAVE's code from SVB (under I/O) onto UT1.. (the next LOAD's mkut rebuilds them), and on there
hsv:
.ifdef RES
        lda hrs
        beq hsv1
        jsr hdef
hsv1:
.endif
        ldy #>UT1
        sty zp + 1
        lda #<SVB
        ldx #>SVB
        ldy #SVP
        jsr hc0
        jmp svo
IMGA    = IMGN - (IMGN > 1024) * (IMGN - 1024)
.assert IMGN <= 2048, error, "hook: the stream in two stages"

; hfst: srv5's fast stage (fs5.s, the drive's: fast2.md, lane G): NFC chunks from IMGB + BOOTN + IMGN, each
; its count (0: 256) and bytes, copied to BUFP (all RAM), then the preamble as scmd's and sn. The copy keeps
; each preamble well behind fs5's setup for it; mkut before the first is longer than fs5's start.
hfst:   lda #<(IMGB + BOOTN + IMGN)
        sta zp
        lda #>(IMGB + BOOTN + IMGN)
        sta zp + 1
        lda #NFC
        sta bn
hf1:    lda hb35
        and #$fe
        sta $01
        ldy #0
        lda (zp),y
        sta sn_n
        inc zp
        bne hf2
        inc zp + 1
hf2:    lda (zp),y
        sta BUFP,y
        iny
        cpy sn_n
        bne hf2
        tya                     ; the count (0: 256, the high byte's)
        clc
        adc zp
        sta zp
        bcc hf3
        inc zp + 1
hf3:    tya
        bne hf4
        inc zp + 1
hf4:    lda hb35
        sta $01
        lda #ASR
        sta DDRA                ; the preamble
        ldy #30
hf5:    dey
        bne hf5
        lda #REL
        sta DDRA
        ldy #18
hf6:    dey
        bne hf6
        lda #<BUFP
        sta ip
        lda #>BUFP
        sta ip + 1
        jsr sn
        dec bn
        bne hf1
        rts
.ifndef H81
.assert FASTN > 0, error, "hook: no fast stage"
.endif

; hcp4: 4 pages (RES: the stream's) from A/X (under I/O) to UT1; hcp1: one page from A/X to page Y. All
; RAM while copying; ip, zp
hcp4:   ldy #>UT1
        sty zp + 1
.ifdef RES
        ldy #>(IMGA + 255)      ; the stream's pages only
.else
        ldy #4
.endif
        bne hc0
hcp1:   sty zp + 1
        ldy #1
hc0:    sta ip
        stx ip + 1
        sty bn
        lda #0
        sta zp
        lda hb35
        and #$fe
        sta $01
        ldy #0
hc1:    lda (ip),y
        sta (zp),y
        iny
        bne hc1
        inc ip + 1
        inc zp + 1
        dec bn
        bne hc1
        lda hb35
        sta $01
        lda #<UT1               ; h4's stream source
        sta ip
        lda #>UT1
        sta ip + 1
        rts

        .include "bus.inc"      ; hbus

; kboot: by the KERNAL's serial calls (no OPEN: no file table entry, no CLALL): M-R $22, 1 (the DOS's track
; for drive 0: srv5 starts from it, fast2.md lane G; quit5 parks and sets it). 0 (the DOS reset and never
; read since: by the stock reset, a guard that refused, another loader's): I0 first, the error channel's
; first two bytes "00", so that the DOS finds the track from a header. No ID here: ld.s takes it from 18/0.
; Then M-W boot.s (from BUFP) into $0500 in 32-byte pieces; M-E. Carry set on a failure (the DOS in its DOS).
kboot:  lda #0
        sta kst
        ldx #cmr - ctab
        ldy #6
        jsr kcmd
        bcs kf0
        jsr ktalk
        jsr acp
        sta hid
        jsr unt
        lda $90
        and #$bf                ; EOI on the byte
        bne kf0
        lda hid
        bne kb0                 ; the DOS knows the track: no I0
        ldx #ci0 - ctab
        ldy #2
        jsr kcmd
        bcs kf0
        jsr ktalk
        jsr acp
        sta hid
        jsr acp
        sta hid + 1
        jsr unt
        lda $90
        bne kf0
        lda hid
        cmp #'0'
        bne kf0
        cmp hid + 1
        beq kb0
kf0:    lda $90
        sta kst + 1
        sec
        rts
kb0:
.ifdef BENCH
        ldx #20
        jsr snap                ; ti: the M-R (and the I0) answered
.endif
        lda #0
        sta bo
kb2:    lda bo                  ; M-W bo, $05, n: then n bytes of boot.s
        sta cmw + 3
        lda #BOOTN
        sec
        sbc bo
        cmp #33
        bcc kb3
        lda #32
kb3:    sta cmw + 5
        sta bn
        ldx #cmw - ctab
        ldy #6
        jsr kcmd2               ; LISTEN, the command, no UNLISTEN
        bcs kbf
kb4:    ldy bo
        lda BUFP,y
        jsr cio
        inc bo
        dec bn
        bne kb4
        jsr unl
        lda bo
        cmp #BOOTN
        bne kb2
        ldx #cme - ctab
        ldy #5
        jsr kcmd                ; the M-E runs after this UNLISTEN; no ATN from here to the session
        bcs kbf
        lda $90
        bne kbf
        clc
        rts
kbf:    lda $90
        sta kst + 1
        sec
        rts
; hty: M-R $E5C6, 1 (the DOS ROM's version digit: '4' on the 1541 family, hardware-notes busscan). C set: drive 8
; is not a 1541, or did not answer
hty:    ldx #cmt - ctab
        ldy #6
        jsr kcmd
        bcs hty1
        jsr ktalk
        jsr acp
        sta hid
        jsr unt
        lda $90
        and #$bf
        bne hty1
        lda hid
.ifdef H81
        cmp #'8'                ; the 1581's ROM: '8' at $A6E9
.else
        cmp #'4'
.endif
        clc                     ; (not the flags the cmp set)
        beq hty2                ; C clear: a 1541
hty1:   sec
hty2:   rts
.ifdef H81
; h81m: the 1581 LOAD (srv81.s op 3: the drive reads the directory and the chain itself and sends every block).
; srv81's image (S81C 32-byte pieces of code for $0300, then LO and HI for $0900, $0A00) by M-W from S81B (under
; I/O), M-E $0300; then a session, the command (op 3, the name from pat), the stream (acc81 stores the blocks),
; and rok's tail (QUIT: the drive's reset, the state back, the DOS back). rst: 1 the upload, 3 no session, 4 the
; stream stuck, 6 not found, 7 past the resident part, 8 a broken chain or a bad block.
h81m:   lda #<S81B
        sta zp
        lda #>S81B
        sta zp + 1
        lda #0
        sta k8s
k81a:   ldx k8s
        lda s8d,x
        sta cmw + 4
        lda #0
        sta cmw + 3
        lda s8n,x
        sta k8n
k81b:   lda hb35
        and #$fe
        sta $01
        ldy #31
k81c:   lda (zp),y
        sta BUFP,y
        dey
        bpl k81c
        lda hb35
        sta $01
        lda #32
        sta cmw + 5
        sta bn
        ldx #cmw - ctab
        ldy #6
        jsr kcmd2
        bcs k81f
        lda #0
        sta bo
k81d:   ldy bo
        lda BUFP,y
        jsr cio
        inc bo
        dec bn
        bne k81d
        jsr unl
        lda zp
        clc
        adc #32
        sta zp
        bcc k81e
        inc zp + 1
k81e:   lda cmw + 3
        clc
        adc #32
        sta cmw + 3
        bcc k81g
        inc cmw + 4
k81g:   dec k8n
        bne k81b
        inc k8s
        lda k8s
        cmp #1
        bne k81a
        lda #9                  ; M-E $0900: boot81
        sta cme + 4
        ldx #cme - ctab
        ldy #5
        jsr kcmd
        bcs k81f
        lda $90
        beq k81h
k81f:   lda #1
        jmp fback
k81h:   lda #<(S81B + S81C * 32)  ; srv81 by boot81's stream: 1024 bytes through UT1, the rest after
        ldx #>(S81B + S81C * 32)
        jsr hcp4
S81A    = S81R - (S81R > 1024) * (S81R - 1024)
        lda #<S81A
        sta cnt
        lda #>S81A
        sta cnt + 1
        jsr pboot
        lda res
        beq k81m
        lda #2                  ; no "up" from boot81
        jmp fback
k81m:
.if S81R > 1024
        lda #<(S81B + S81C * 32 + 1024)
        ldx #>(S81B + S81C * 32 + 1024)
        jsr hcp4
        lda #<(S81R - 1024)
        sta cnt
        lda #>(S81R - 1024)
        sta cnt + 1
        jsr pstr
.endif
        jsr mkut
        inc sesf
        lda #40
        sta tries
k81i:   jsr pss
        lda res
        beq k81j
        dec tries
        bne k81i
        lda #3
        jmp fback
k81j:   ldx #0
        jsr snap                ; tb: srv81 in a session
        lda #3                  ; op 3, track 0, the name (nwant its length, the want bytes)
        sta cmdb
        lda #0
        sta cmdb + 1
        sta cmdb + 2
        lda $b7
        sta cmdb + 3
        tax
k81k:   lda pat - 1,x
        sta cmdb + 3,x
        dex
        bne k81k
        lda $b7
        clc
        adc #4
        tay
        lda #0
        jsr mc4
        lda #255
        sta nblk
        lda #0
        sta f81
        sta b81
        sta fhk
        sta lst81
        jsr prd
        ldx #4
        jsr snap                ; tr: the stream in
        lda #4
        ldx res
        bne k81z
        lda b81
        bne k81z
        lda #6
        ldx fhk
        cpx #2
        beq k81z
        lda #8
        cpx #0
        bne k81z
        ldx lst81
        beq k81z
        lda zp
        sta $ae
        lda zp + 1
        sta $af
        jmp rq81
k81z:   pha                     ; TEMP debug
        lda fhk
        sta dbv
        lda lst81
        sta dbv + 1
        lda b81
        sta dbv + 2
        lda res
        sta dbv + 3
        lda f81
        sta dbv + 4
        lda nblk
        sta dbv + 5
        pla
        jmp fback
dbv = $03d0
; the upload's pieces: code ($0300); the tables LO/HI the drive makes
s8d:    .byte 9
s8n:    .byte S81C
.endif

; kcmd: LISTEN 8, SECOND 15, Y bytes of ctab from X, UNLISTEN (kcmd2: no UNLISTEN). Carry set: no device.
kcmd:   jsr kcmd2
        bcs kc9
        jsr unl
        clc
kc9:    rts
kcmd2:  inc kst
        stx bo + 1
        sty bn + 1
        lda #8
        kcall LISTEN
        lda #$6f
        kcall SECOND
        lda $90
        bmi kc8
kc1:    ldy bo + 1
        lda ctab,y
        jsr cio
        inc bo + 1
        dec bn + 1
        bne kc1
        clc
        rts
kc8:    sec
        rts
ktalk:  lda #0                  ; EOI from what came before
        sta $90
        lda #8
        kcall TALK
        bit $90                 ; no drive 8 (gone in a SAVE): the ROM's TKSA waits for its CLK for ever
        bmi ktk1
        lda #$6f
        kcall TKSA
ktk1:   rts
acp:    inc kst
        kcall ACPTR
        rts
unt:    kcall UNTLK
        rts
cio:    kcall CIOUT
        rts
unl:    kcall UNLSN
        rts
ctab:
ci0:    .byte "I0"
cmr:    .byte "M-R", $22, $00, 1
cmw:    .byte "M-W", $00, $05, $00
cme:    .byte "M-E", $00, $05
.ifdef H81
cmt:    .byte "M-R", $e9, $a6, 1
.else
cmt:    .byte "M-R", $c6, $e5, 1
.endif
bo:     .byte 0, 0
bn:     .byte 0, 0
kst:    .byte 0, 0

; hstop (cmd's): RUN/STOP between commands, read from the keyboard (IRQs are off): QUIT, the state back,
; the DOS back, and BREAK as the ROM's ILOAD answers it (C set, A 0; the keyboard buffer emptied)
hstop:  lda $dc01
        bpl hst1
        rts
hst1:    ldx hsp
        txs
        lda #9                  ; rst 9: RUN/STOP
        sta rst
        jsr quit
        jsr hrest
        jsr dwait
        lda #0
        sta $c6
        lda #0
        sec
        clv
        jmp hout

; rok: every block in: the end, QUIT, the state back, the DOS back, LOADING, and the ROM's answer
rok:    ldx #4
        jsr snap                ; tr: every block read
        lda eb                  ; the end: base(eb - 1) + el + 1
        sec
        sbc #1
        jsr jbase
        jsr stcp
        lda w0
        sec
        adc el
        sta $ae
        lda w1
        adc #0
        sta $af
.ifdef RES
        ldy #8                  ; RES: srv5 stays if it answers the probe (its init's guard knows the ROM):
        jsr hprb                ; any foreign ATN hands the drive back to the DOS (srv5.s hand), which then
        bcc rq                  ; serves that ATN. No answer: QUIT, as without RES
        jsr hrest
        jsr hdef
        jmp rk1
rq:
.endif
rq81:   jsr quit
        jsr hrest
        jsr dwait
        bcc rk0
        lda #5                  ; the DOS did not come back: the file is in all the same (the next LOAD finds out)
        sta rst
        bne rk1
rk0:    jsr ktalk               ; the error channel read to its end: the reset's 73 goes, 00 as after the ROM's
        ldy #40                 ; LOAD (DTB reads it and wants 00)
rk2:    sty bn
        jsr acp
        lda $90
        bne rk3                 ; EOI (or a timeout)
        ldy bn
        dey
        bne rk2
rk3:    jsr unt
rk1:    ldx #8
        jsr snap                ; tq: QUIT and the DOS back
        lda #$40                ; EOI, as the ROM's last byte leaves it
        sta $90
        kcall LDING
        ldx $ae
        ldy $af
        clc
        clv
        jmp hout

; fback: A the reason (rst): QUIT if a session ran, the state back, the DOS back. Then the original ILOAD
; loads the file (V; SEARCHING FOR appears twice in direct mode), or, with no DOS, DEVICE NOT PRESENT.
fback:  sta rst
        ldx hsp
        txs
        lda sesf
        beq hfb1
        jsr quit
hfb1:    jsr hrest
        jsr dwait
        bcc hpass
        lda #5
        sec
        clv
        jmp hout
hpass:  lda $01                 ; TEMP debug
        pha
        lda #$35
        sta $01
        lda rst
        sta $dbe7
        ldx #5
hpdb:   lda dbv,x
        sta $dbd0,x
        dex
        bpl hpdb
        pla
        sta $01
        lda hsa                 ; the original ILOAD reads the secondary address again
        sta $b9
        lda #0
        sta $90
        ldx hmd                 ; X the mode
        bit hv
; hout: the screen, the sprites, zero page and RAM $FFFA-$FFFF back (A, X, Y and the flags kept), to the stub
hout:   php
        pha
        stx bo
        sty bn
        lda rst                 ; TEMP debug
        sta $dbe7
        ldx #5
hodb:   lda dbv,x
        sta $dbd0,x
        dex
        bpl hodb
        lda hd11
        sta $d011
        lda hd15
        sta $d015
        lda hz
        sta $02
        ldx #3
ho1:    lda hz + 1,x
        sta $fb,x
        dex
        bpl ho1
        ldx #5
ho2:    lda hvec,x
        sta $fffa,x
        dex
        bpl ho2
        ldx bo
        ldy bn
        pla
        plp
        rts

; hrest: the KERNAL's state back: CIA 1 timer A (the jiffy IRQ; h4 ran both timers from $FFFF) from the latch
; IOINIT sets and the control registers as they were (force load), the bus port, IRQs still off
hrest:  sei
        lda $02a6
        beq hr1
        lda #$25                ; PAL: $4025
        ldx #$40
        bne hr2
hr1:    lda #$95                ; NTSC: $4295
        ldx #$42
hr2:    sta $dc04
        stx $dc05
        lda hcra
        ora #$10
        sta $dc0e
        lda hcrb
        and #$ef
        sta $dc0f
        lda $dc0d
        lda sdd00
        sta $dd00
        lda sdd02
        sta $dd02
        rts

.ifdef RES
; hprb: srv5 there? DATA held alone; srv5 (idle, or out after a quiet bus) holds CLK within a poll, then
; DATA released; CLK released when srv5 saw that (deaf now: ATN ignored for 128 quiet polls, about 4.6 ms).
; Y: the wait for CLK, 2.8 ms units. C set: srv5 answered. X, Y lost; the bus lines released.
hprb:   lda $dd00
        and #$c7
        sta hpr0
        ora #$20
        ldx #0
        sta $dd00               ; DATA held
hp1:    bit $dd00
        bvc hp2                 ; CLK held
        dex
        bne hp1
        dey
        bne hp1
        lda hpr0
        sta $dd00
        clc
        rts
hp2:    lda hpr0
        sta $dd00               ; DATA released
        ldx #0
hp3:    bit $dd00
        bvs hp4                 ; CLK released: srv5 deaf
        dex
        bne hp3
        clc                     ; CLK still held after 2.8 ms: not srv5
        rts
hp4:    sec
        rts
; hdef: 8 ms, srv5's deaf time out: the next ATN (an original ILOAD, the caller's own) hands drive 8 back
hdef:   ldx #8
        jmp dms
hpr0:   .byte 0
hrs:    .byte 0                 ; 1: this LOAD found srv5 resident (no upload)
.endif
.ifdef H81
hprb:   clc                     ; (the test driver's probe: no srv5 here)
        rts
.endif
hrti:
.ifdef BST                      ; RESTORE in a LOAD: h4's burst cannot wait for it, and it pushes into the block
        inc nmf                 ; (the block is taken as bad: ld.s xck)
.endif
.ifdef NMIT
        bit $dd0d
.endif
        rti
.ifdef BST
nmf:    .byte 0
.endif
hvx:    .word hrti, $fce2, hrti ; NMI, (reset: the ROM's), IRQ
hv:     .byte $40
hsp:    .byte 0
hsa:    .byte 0
hz:     .res 5
hcra:   .byte 0
hcrb:   .byte 0
hmd:    .byte 0                 ; 0 a load, $80 a save (the stub's X)
hd11:   .byte 0
hd15:   .byte 0
hvec:   .res 6
