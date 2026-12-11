; hwkit.s: the self-driving hardware test of the resident LOAD hook (fast2.md, "Hardware test kit"). Built and
; read back by tools/hw/loadkit.py, which writes hwcfg.inc. Nothing outside the C64 may touch it while it runs
; (a REST memory read halts the 6510 mid-byte), so it drives itself, times each LOAD with CIA 2, checks every
; byte, prints a line a step and keeps one 32-byte record a step at RES for one read after the run.
;
; Start: a PRG at $0801 (SYS 2061). It moves itself to $9000, LOADs "H" by the ROM (checked: end and Fletcher
; sums), installs it, moves the main part to $0900 and runs the steps: COLD, WARM (SA 0 and 1), ROM (the
; original ILOAD), AFTROM (SA 0 and 1), MISSING, AFTMISS, then SOAK times SOAK (SA 1, 0, 1, ...). SA 0 loads
; to $1F00, SA 1 to the file's $2000; before each LOAD $1F00-$CFFF holds each page's number. A LOAD with a
; wrong result, wrong bytes or a damaged fill ends the run after one CONTROL step (the ROM's LOAD of X: is it
; the disk or the loader). A fallback with right bytes fails its step and the run goes on.
; The error channel read after a LOAD takes drive 8 back for the DOS, so the next LOAD uploads again. COLD and
; each SOAK with an even offset (SA 1) skip that read when another step follows: that next LOAD must find the
; drive side resident (hrs 1); every other hook LOAD must not.
.setcpu "6502"
.include "hwcfg.inc"            ; RUNID SOAK FLEN NBLK SEED HEND HSUM1 HSUM2 RST NACC NCMD NREJ NRES HRS ORIG

SETMSG = $ff90
SETLFS = $ffba
SETNAM = $ffbd
OPEN   = $ffc0
CLOSE  = $ffc3
CHKIN  = $ffc6
CLRCHN = $ffcc
CHRIN  = $ffcf
CHROUT = $ffd2
LOAD   = $ffd5
SETTIM = $ffdb
CLALL  = $ffe7

RES    = $1000                  ; header (32 bytes), then the records
REC0   = RES + 32
BASE0  = $1f00                  ; SA 0's address
BASE1  = $2000                  ; the file's own
TOP    = $d000
NFIX   = 8                      ; the fixed steps
.assert SOAK <= 100, error, "hwkit: SOAK past the record area"
.assert REC0 + 32 * (NFIX + SOAK + 1) <= BASE0, error, "hwkit: the records run into SA 0's area"

; header offsets
H_STATE = 4                     ; $0D when the run is over
H_NREC  = 5
H_FAILS = 6
H_VIDEO = 7                     ; $02A6: 1 PAL
H_INST  = 8                     ; 0 ok, 1 the ROM's LOAD of H, 2 H's bytes, 3 ILOAD not hooked
H_INSTA = 9                     ; the KERNAL's error code for 1
H_SOAK  = 10
H_PASS  = 11                    ; 'P' or 'F'
H_RUNID = 12                    ; (2) this build of the program: an older run's results are not taken for it

; steps
K_COLD   = 1
K_WARM   = 2
K_ROM    = 3
K_AFTROM = 4
K_MISS   = 5
K_AFTMIS = 6
K_SOAK   = 7
K_CTRL   = 8

; a record's verdict bits
V_KERNAL = 1                    ; carry, A, X/Y, $AE/$AF or ST
V_DATA   = 2                    ; a byte of the file
V_FILL   = 4                    ; a byte outside it
V_PATH   = 8                    ; rst: a fallback (or a ROM step that ran the hook)
V_ERRCH  = 16                   ; the error channel
V_COUNT  = 32                   ; blocks accepted
V_HARD   = V_KERNAL | V_DATA | V_FILL

ptr    = $fb                    ; (the hook saves and restores $FB-$FE)
rp     = $fd

        .org $07ff
        .word $0801
        .word bl1, 10
        .byte $9e, "2061", 0
bl1:    .word 0
.assert * = 2061, error, "hwkit: the SYS address"
ent:    lda #<payload
        sta ptr
        lda #>payload
        sta ptr + 1
        lda #$00
        sta rp
        lda #$90
        sta rp + 1
        ldx #PAYPG
        ldy #0
mv1:    lda (ptr),y
        sta (rp),y
        iny
        bne mv1
        inc ptr + 1
        inc rp + 1
        dex
        bne mv1
        jmp s1
payload:

; ---- stage 1, at $9000: the install ----
        .org $9000
s1:     ldx #$ff
        txs
        cld
        lda #0
        jsr SETMSG              ; no KERNAL messages
        lda #147
        jsr CHROUT
        lda $dd0e               ; CIA 2's TOD from 0: wall time per step (50 Hz on PAL)
        and #$7f
        ldx $02a6
        beq s1t
        ora #$80
s1t:    sta $dd0e
        lda $dd0f
        and #$7f
        sta $dd0f
        lda #0
        sta $dd0b
        sta $dd0a
        sta $dd09
        sta $dd08
        ldx #<title
        ldy #>title
        jsr s1pr
        lda #0                  ; about 3 s: the drive's reset after the C64's
        tax
        tay
        jsr SETTIM
s1w:    lda $a2
        cmp #180
        bcc s1w
        jsr CLALL
        lda #1
        ldx #<hname
        ldy #>hname
        jsr SETNAM
        lda #1
        ldx #8
        ldy #1
        jsr SETLFS
        lda #0
        jsr LOAD
        bcc s1l
        sta insta
        lda #1
        jmp ifail
s1l:    lda $ae
        cmp #<HEND
        bne s1bad
        lda $af
        cmp #>HEND
        bne s1bad
        lda #<$0801             ; Fletcher's sums over H as loaded
        sta ptr
        lda #>$0801
        sta ptr + 1
        lda #0
        sta f1
        sta f2
        tay
s1f:    lda (ptr),y
        clc
        adc f1
        sta f1
        clc
        adc f2
        sta f2
        inc ptr
        bne s1f2
        inc ptr + 1
s1f2:   lda ptr
        cmp #<HEND
        bne s1f
        lda ptr + 1
        cmp #>HEND
        bne s1f
        lda f1
        cmp #HSUM1
        bne s1bad
        lda f2
        cmp #HSUM2
        beq s1i
s1bad:  lda #2
        jmp ifail
s1i:    jsr $080d               ; the installer: returns with ILOAD hooked
        lda $0330
        cmp #$a7
        bne s1nh
        lda $0331
        cmp #$02
        beq s1go
s1nh:   lda #3
        jmp ifail
s1go:   jsr hinit
        lda #<mainsrc
        sta ptr
        lda #>mainsrc
        sta ptr + 1
        lda #$00
        sta rp
        lda #$09
        sta rp + 1
        ldx #>(MAINN + 255)
        ldy #0
s1v:    lda (ptr),y
        sta (rp),y
        iny
        bne s1v
        inc ptr + 1
        inc rp + 1
        dex
        bne s1v
        jmp main
ifail:  pha
        jsr hinit
        pla
        sta RES + H_INST
        lda insta
        sta RES + H_INSTA
        lda #'F'
        sta RES + H_PASS
        lda #$0d
        sta RES + H_STATE
        ldx #<tinst
        ldy #>tinst
        jsr s1pr
        lda #2
        sta $d020
ihang:  jmp ihang
; hinit: the header and the records. Not before H is in and gone: H's PRG spans $0801-$2522.
hinit:  lda #>RES
        sta s1c + 2
        lda #0
        tax
s1c:    sta RES,x
        inx
        bne s1c
        inc s1c + 2
        ldy s1c + 2
        cpy #>BASE0
        bne s1c
        ldx #3
s1m:    lda magic,x
        sta RES,x
        dex
        bpl s1m
        lda $02a6
        sta RES + H_VIDEO
        lda #SOAK
        sta RES + H_SOAK
        lda #<RUNID
        sta RES + H_RUNID
        lda #>RUNID
        sta RES + H_RUNID + 1
        rts
s1pr:   stx s1p + 1
        sty s1p + 2
        ldx #0
s1p:    lda $ffff,x
        beq s1pe
        jsr CHROUT
        inx
        bne s1p
s1pe:   rts
f1:     .byte 0
f2:     .byte 0
insta:  .byte 0
magic:  .byte "HWK1"
hname:  .byte "H"
title:  .byte "LOADKIT: INSTALL H, THEN LOAD AND CHECK", 13, 0
tinst:  .byte "INSTALL FAILED", 13, 0
mainsrc:

; ---- the main part, at $0900 (below SA 0's area; H's transient part is done with) ----
        .org $0900
mstart:
main:   jsr todhz               ; the installer's frame clock wrote CRA
        lda #0
        sta idx
        sta quiet
next:   ldx idx
        cpx #NFIX
        bcs soak
        lda ksteps,x
        sta kind
        lda ssteps,x
        sta sa
        jmp go
soak:   txa
        sec
        sbc #NFIX
        cmp #SOAK
        bcs finish
        and #1
        eor #1
        sta sa
        lda #K_SOAK
        sta kind
go:     lda quiet               ; the step before left the drive side in
        sta wres
        lda #0
        sta quiet
        lda idx
        beq gq1                 ; COLD
        cmp #NFIX
        bcc gq2
        sbc #NFIX
        lsr
        bcs gq2                 ; an odd SOAK offset
gq1:    lda idx
        cmp #NFIX + SOAK - 1
        bcs gq2                 ; the last step reads the channel
        inc quiet
gq2:    jsr dostep
        lda cur + 3
        and #V_HARD
        beq go2
        lda #K_CTRL             ; the disk or the loader: the ROM's LOAD of X, then stop
        sta kind
        lda #0
        sta quiet
        sta wres
        lda #1
        sta sa
        jsr dostep
        jmp finish
go2:    inc idx
        jmp next
finish: lda #'P'
        ldy RES + H_FAILS
        beq fin1
        lda #'F'
fin1:   sta RES + H_PASS
        lda #$0d
        sta RES + H_STATE
        lda #5
        ldx RES + H_PASS
        cpx #'P'
        beq fin2
        lda #2
fin2:   sta $d020
        ldx #<tpass
        ldy #>tpass
        lda RES + H_PASS
        cmp #'P'
        beq fin3
        ldx #<tfail
        ldy #>tfail
fin3:   jsr pr
        lda RES + H_FAILS
        jsr pdec
        lda #13
        jsr CHROUT
done:   jmp done

; ---- one step ----
dostep: ldx #31
        lda #0
ds0:    sta cur,x
        dex
        bpl ds0
        lda kind
        sta cur
        lda sa
        sta cur + 1
        lda #1
        sta cur + 2
        lda $dd0b               ; TOD (reading the hours latches it)
        sta cur + 27
        lda $dd0a
        sta cur + 26
        lda $dd09
        sta cur + 25
        lda $dd08
        sta cur + 24
        inc RES + H_NREC
        jsr commit
        jsr label
        jsr fill
        lda #$ee                ; the hook's results (RAM under the KERNAL: writes go there)
        sta RST
        lda #0
        sta NACC
        sta NCMD
        sta NREJ
        sta NRES
        sta HRS
        lda $0330
        sta vsave
        lda $0331
        sta vsave + 1
        lda kind
        cmp #K_ROM
        beq ds1
        cmp #K_CTRL
        bne ds2
ds1:    lda ORIG
        sta $0330
        lda ORIG + 1
        sta $0331
ds2:    lda #1
        ldx #<xname
        ldy #>xname
        pha
        lda kind
        cmp #K_MISS
        bne ds3
        pla
        lda #4
        ldx #<nname
        ldy #>nname
        pha
ds3:    pla
        jsr SETNAM
        lda #1
        ldx #8
        ldy sa
        jsr SETLFS
        lda #$37                ; as BASIC's RUN leaves it
        sta $01
        lda #$7f
        sta $dd0d
        lda #$ff
        sta $dd04
        sta $dd05
        sta $dd06
        sta $dd07
        lda $dd0f
        and #$80
        ora #$51                ; timer B counts A's underflows
        sta $dd0f
        lda $dd0e
        and #$80                ; keep TOD's 50/60 Hz
        ora #$11
        sta $dd0e
        ldx #<BASE0             ; SA 0: here; SA 1: ignored (an address no check expects)
        ldy #>BASE0
        lda sa
        beq ds4
        ldx #<$3000
        ldy #>$3000
ds4:    lda #0
        jsr LOAD
        php
        sta cur + 5
        lda $dd0e
        and #$80
        sta $dd0e               ; A first: no underflow into B between the two
        lda #0
        sta $dd0f
        stx cur + 6
        sty cur + 7
        pla
        and #1
        sta cur + 4
        cld
        cli
        ldx #3
ds5:    lda $dd04,x
        eor #$ff                ; cycles since the start, low byte first
        sta cur + 20,x
        dex
        bpl ds5
        jsr todhz
        lda $90
        sta cur + 8
        lda $ae
        sta cur + 28
        lda $af
        sta cur + 29
        lda vsave
        sta $0330
        lda vsave + 1
        sta $0331
        sei                     ; the hook's results from under the KERNAL
        lda $01
        pha
        lda #$35
        sta $01
        lda RST
        sta cur + 9
        lda NACC
        sta cur + 10
        lda NCMD
        sta cur + 11
        lda NREJ
        sta cur + 12
        lda NRES
        sta cur + 13
        lda HRS
        sta cur + 30
        pla
        sta $01
        cli
        jsr commit              ; the LOAD's answer is kept even if what follows hangs
        ldx #'-'                ; quiet: nothing on the bus before the next LOAD
        ldy #'-'
        lda quiet
        bne ds55
        jsr errch
ds55:   stx cur + 14
        sty cur + 15
        lda kind
        cmp #K_MISS
        bne ds6
        jsr errch
        stx cur + 16
        sty cur + 17
ds6:    jsr judge
        jsr verify
        lda #2
        sta cur + 2
        lda cur + 3
        beq ds7
        inc RES + H_FAILS
ds7:    jsr commit
        jmp report

; todhz: CIA 2's TOD input is 50 Hz on PAL (CRA bit 7; the hook's own writes of $DD0E clear it)
todhz:  lda $dd0e
        and #$7f
        ldx $02a6
        beq th1
        ora #$80
th1:    sta $dd0e
        rts

; commit: cur to record H_NREC - 1
commit: lda RES + H_NREC
        sec
        sbc #1
        sta rp
        lda #0
        sta rp + 1
        ldx #5
cm1:    asl rp
        rol rp + 1
        dex
        bne cm1
        clc
        lda rp
        adc #<REC0
        sta rp
        lda rp + 1
        adc #>REC0
        sta rp + 1
        ldy #31
cm2:    lda cur,y
        sta (rp),y
        dey
        bpl cm2
        rts

; errch: the whole message of drive 8's error channel; X, Y its first two characters (0, 0: none)
errch:  lda #0
        sta e1
        sta e2
        sta $90
        jsr SETNAM
        lda #15
        ldx #8
        ldy #15
        jsr SETLFS
        jsr OPEN
        bcs ec9
        ldx #15
        jsr CHKIN
        bcs ec9
        jsr CHRIN
        sta e1
        jsr CHRIN
        sta e2
        lda #60
        sta ecn
ec1:    lda $90
        bne ec9                 ; EOI or a timeout
        jsr CHRIN
        cmp #13
        beq ec9
        dec ecn
        bne ec1
ec9:    jsr CLRCHN
        lda #15
        jsr CLOSE
        ldx e1
        ldy e2
        rts

; judge: the KERNAL's answer, the path and the error channel into cur + 3
judge:  lda kind
        cmp #K_MISS
        bne jg2
        lda cur + 4             ; FILE NOT FOUND
        cmp #1
        bne jg0
        lda cur + 5
        cmp #4
        beq jg1
jg0:    jsr bkern
jg1:    lda cur + 9             ; by the fallback for the directory
        cmp #6
        beq jg11
        jsr bpath
jg11:   lda cur + 14
        cmp #'6'
        bne jg12
        lda cur + 15
        cmp #'2'
        bne jg12
        lda cur + 16            ; read away: 00
        cmp #'0'
        bne jg12
        lda cur + 17
        cmp #'0'
        beq jg19
jg12:   jsr berr
jg19:   rts
jg2:    jsr endad               ; endl/h
        lda cur + 4
        bne jg3
        lda cur + 6
        cmp endl
        bne jg3
        lda cur + 28
        cmp endl
        bne jg3
        lda cur + 7
        cmp endh
        bne jg3
        lda cur + 29
        cmp endh
        bne jg3
        lda cur + 8
        and #$bf
        beq jg4
jg3:    jsr bkern
jg4:    lda cur + 14
        cmp #'-'
        beq jg6
        cmp #'0'
        bne jg5
        lda cur + 15
        cmp #'0'
        beq jg6
jg5:    jsr berr
jg6:    lda kind
        cmp #K_ROM
        beq jgr
        cmp #K_CTRL
        beq jgr
        lda cur + 30
        cmp wres
        bne bpath
        lda cur + 9
        bne bpath
        lda cur + 10
        cmp #NBLK
        beq jg19
        lda #V_COUNT
        bne borv
jgr:    lda cur + 9
        cmp #$ee
        beq jg19
bpath:  lda #V_PATH
        bne borv
bkern:  lda #V_KERNAL
        bne borv
berr:   lda #V_ERRCH
borv:   ora cur + 3
        sta cur + 3
        rts

; endad: endl/h = the load address + FLEN
endad:  lda sa
        beq ea0
        lda #<(BASE1 + FLEN)
        sta endl
        lda #>(BASE1 + FLEN)
        sta endh
        rts
ea0:    lda #<(BASE0 + FLEN)
        sta endl
        lda #>(BASE0 + FLEN)
        sta endh
        rts

; fill: $1F00-$CFFF, each page its number
fill:   lda #0
        sta ptr
        lda #>BASE0
        sta ptr + 1
        ldy #0
fl1:    lda ptr + 1
fl2:    sta (ptr),y
        iny
        bne fl2
        inc ptr + 1
        lda ptr + 1
        cmp #>TOP
        bne fl1
        rts

; verify: [$1F00, base) the fill, [base, base + FLEN) the file (the generator of loadkit.py, run again),
; [base + FLEN, $D000) the fill; a missing file: all fill. BASIC out. The first bad address in cur + 18.
verify: lda #$36
        sta $01
        lda #0
        sta ptr
        lda #>BASE0
        sta ptr + 1
        lda kind
        cmp #K_MISS
        bne vf1
        jmp vtail
vf1:    lda sa
        beq vf2
        lda #<(BASE1 - BASE0)   ; the page below $2000
        sta cnt
        lda #>(BASE1 - BASE0)
        sta cnt + 1
        jsr vfill
vf2:    lda #<SEED
        sta seed
        lda #>SEED
        sta seed + 1
        lda #<FLEN
        sta cnt
        lda #>FLEN
        sta cnt + 1
        ldy #0
vd1:    lda seed + 1            ; xorshift16 (7, 9, 8); A the byte
        lsr
        lda seed
        ror
        eor seed + 1
        sta seed + 1
        ror
        eor seed
        sta seed
        eor seed + 1
        sta seed + 1
        cmp (ptr),y
        beq vd2
        lda #V_DATA
        jsr vbad
vd2:    inc ptr
        bne vd3
        inc ptr + 1
vd3:    lda cnt
        bne vd4
        dec cnt + 1
vd4:    dec cnt
        bne vd1
        lda cnt + 1
        bne vd1
vtail:  sec                     ; to $D000
        lda #<TOP
        sbc ptr
        sta cnt
        lda #>TOP
        sbc ptr + 1
        sta cnt + 1
        jsr vfill
        lda #$37
        sta $01
        rts
; vfill: cnt bytes (not 0) from ptr must hold their page's number
vfill:  ldy #0
vl1:    lda ptr + 1
        cmp (ptr),y
        beq vl2
        lda #V_FILL
        jsr vbad
vl2:    inc ptr
        bne vl3
        inc ptr + 1
vl3:    lda cnt
        bne vl4
        dec cnt + 1
vl4:    dec cnt
        bne vl1
        lda cnt + 1
        bne vl1
        rts
vbad:   ora cur + 3
        sta cur + 3
        lda cur + 18
        ora cur + 19
        bne vb1
        lda ptr
        sta cur + 18
        lda ptr + 1
        sta cur + 19
vb1:    rts

; ---- the screen ----
label:  lda RES + H_NREC
        jsr pdec
        jsr space
        ldx kind
        lda nlo - 1,x
        ldy nhi - 1,x
        tax
        jsr pr
        lda sa
        ora #'0'
        jsr CHROUT
        jsr space
        lda cur + 26            ; mm:ss since the start (BCD)
        jsr phex
        lda #':'
        jsr CHROUT
        lda cur + 25
        jsr phex
        jmp space

report: ldx #3                  ; tenths of a second: cycles / (clock / 10)
rp0:    lda cur + 20,x
        sta rem,x
        dex
        bpl rp0
        lda #0
        sta tens
        sta tens + 1
        ldx #0
        lda $02a6
        bne rp1
        ldx #4
rp1:    sec
        lda rem
        sbc hz10,x
        sta tmp
        lda rem + 1
        sbc hz10 + 1,x
        sta tmp + 1
        lda rem + 2
        sbc hz10 + 2,x
        sta tmp + 2
        lda rem + 3
        sbc hz10 + 3,x
        bcc rp2
        sta rem + 3
        lda tmp
        sta rem
        lda tmp + 1
        sta rem + 1
        lda tmp + 2
        sta rem + 2
        sed
        lda tens
        clc
        adc #1
        sta tens
        lda tens + 1
        adc #0
        sta tens + 1
        cld
        jmp rp1
rp2:    lda tens + 1            ; sss.t
        jsr phex
        lda tens
        lsr
        lsr
        lsr
        lsr
        jsr pnib
        lda #'.'
        jsr CHROUT
        lda tens
        jsr pnib
        lda #'S'
        jsr CHROUT
        jsr space
        lda #'R'                ; the fallback's reason ("--": the hook not run)
        jsr CHROUT
        lda cur + 9
        cmp #$ee
        bne rp3
        lda #'-'
        jsr CHROUT
        lda #'-'
        jsr CHROUT
        jmp rp4
rp3:    jsr pdec
rp4:    jsr space
        lda #'E'
        jsr CHROUT
        lda cur + 14
        jsr pchr
        lda cur + 15
        jsr pchr
        jsr space
        lda cur + 3
        bne rp5
        lda #'O'
        jsr CHROUT
        lda #'K'
        jsr CHROUT
        lda #13
        jmp CHROUT
rp5:    lda #'F'
        jsr CHROUT
        lda cur + 3
        jsr phex
        lda #13
        jmp CHROUT
space:  lda #' '
        jmp CHROUT
pchr:   cmp #' '
        bcs pc1
        lda #'?'
pc1:    jmp CHROUT
pr:     stx pr1 + 1
        sty pr1 + 2
        ldx #0
pr1:    lda $ffff,x
        beq pr2
        jsr CHROUT
        inx
        bne pr1
pr2:    rts
phex:   pha
        lsr
        lsr
        lsr
        lsr
        jsr pnib
        pla
pnib:   and #$0f
        ora #'0'
        cmp #'9' + 1
        bcc pn1
        adc #6
pn1:    jmp CHROUT
pdec:   cmp #100                ; A, 0-199, two or three digits
        bcc pd0
        sbc #100
        pha
        lda #'1'
        jsr CHROUT
        pla
pd0:    ldx #'0' - 1
        sec
pd1:    inx
        sbc #10
        bcs pd1
        adc #10 + '0'
        pha
        txa
        jsr CHROUT
        pla
        jmp CHROUT

ksteps: .byte K_COLD, K_WARM, K_WARM, K_ROM, K_AFTROM, K_AFTROM, K_MISS, K_AFTMIS
ssteps: .byte 1,      0,      1,      1,     0,        1,        1,      0
nlo:    .byte <n1, <n2, <n3, <n4, <n5, <n6, <n7, <n8
nhi:    .byte >n1, >n2, >n3, >n4, >n5, >n6, >n7, >n8
n1:     .byte "COLD    ", 0
n2:     .byte "WARM    ", 0
n3:     .byte "ROM     ", 0
n4:     .byte "AFTROM  ", 0
n5:     .byte "MISSING ", 0
n6:     .byte "AFTMISS ", 0
n7:     .byte "SOAK    ", 0
n8:     .byte "CONTROL ", 0
tpass:  .byte "PASS, FAILED STEPS ", 0
tfail:  .byte "FAIL, FAILED STEPS ", 0
xname:  .byte "X"
nname:  .byte "NOPE"
hz10:   .dword 98525, 102273    ; PAL, NTSC
idx:    .byte 0
quiet:  .byte 0
wres:   .byte 0
kind:   .byte 0
sa:     .byte 0
vsave:  .word 0
e1:     .byte 0
e2:     .byte 0
ecn:    .byte 0
endl:   .byte 0
endh:   .byte 0
seed:   .word 0
cnt:    .word 0
rem:    .res 4
tmp:    .res 3
tens:   .word 0
cur:    .res 32
mend:
MAINN   = mend - mstart
.assert mend <= RES, error, "hwkit: the main part runs into the records"
PAYPG   = >((mainsrc - $9000) + MAINN + 255)
