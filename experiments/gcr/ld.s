; ld.s: the standalone loader, milestone M1a (fast2.md, "Standalone loader (lane B, 2026-12-06)"). A PRG
; for a stock C64 KERNAL and a stock 1541: LOAD"LD",8,1 and RUN, and it loads FILE with srv5 and runs it.
; Built by ldtool.py, which writes ldcfg.inc (the file's T/S chain, its load address, the name; RBASE).
;   1 the transient part (at $0801, overwritten by the file later): relocate the resident part to RBASE;
;     measure cycles a frame (RG 14 PAL, else RG 15: h4's four receive reads patched); build h4's UT
;     tables; by the KERNAL: OPEN 15, M-R the disk ID the DOS read from the headers, M-W boot.s to $0500
;     and M-E it (no CLOSE: no ATN until the session); stream srv5 and its tables (h4 pboot); a session.
;   2 the resident part (RBASE up to $CFFF, BASIC banked out while it runs): one READ a track, the
;     wanted set from the chain (nxw); each block checked and stored as it arrives (acc, h4's BHOOK);
;     QUIT; the KERNAL's timer, the bus lines and its file table put back; wait for the DOS; RUN.
;   Any failure falls back to the KERNAL's LOAD of the same file (QUIT first if a session ran).
; Contracts (fast2.md): the up-link is ATN, so every other device on the bus must be silenced or off (the
; VICE test has drive 8 alone; a silencer is not built in); screen on; interrupts off from the boot to QUIT.
.setcpu "6502"
.include "ldcfg.inc"            ; ldtool.py: RBASE, FILE_N/L/E/LB, NAMEN, SEED, BENCH
LDR   = 1                       ; h4: no org, rts from the entries
W2    = 1
KRS   = 1
BHOOK = acc
UT1   = $ca00                   ; h4 sn's tables, built at run time (mkut)
UT2   = $cb00
UT3   = $cc00
UT4   = $cd00
REC   = $ce80                   ; h4's records, 5 a block, 21 at most a command
DEST  = $cf                     ; the block's page (acc puts pg back after each block)
BUFP  = DEST * 256
MAXT  = 8                       ; commands a track before the fallback

SETLFS = $ffba
SETNAM = $ffbd
OPEN   = $ffc0
CHKIN  = $ffc6
CHKOUT = $ffc9
CLRCHN = $ffcc
CHRIN  = $ffcf
CHROUT = $ffd2
LOAD   = $ffd5
CLALL  = $ffe7
STATUS = $90
xs     = $02                    ; acc's running XOR
src    = $fb                    ; h4's ip
zp     = $fd                    ; a pointer

; ---- the transient part ----
        .org $07ff
        .word $0801
        .word bl1, 10
        .byte $9e, "2061", 0
bl1:    .word 0
.assert * = 2061, error, "ld: the SYS address"
ent:    lda #<resld
        sta src
        lda #>resld
        sta src + 1
        lda #<RBASE
        sta zp
        lda #>RBASE
        sta zp + 1
        ldx #>(rend - RBASE + 255)
        ldy #0
rl:     lda (src),y
        sta (zp),y
        iny
        bne rl
        inc src + 1
        inc zp + 1
        dex
        bne rl
        lda $01                 ; (after the copy: s01 is in it)
        sta s01
        and #$fe                ; BASIC out: the resident part sits partly under it
        sta $01
        lda #0
        sta $03fc               ; the test file's program sets it to $A5 when it runs
        lda $dd00
        sta sdd00
        lda $dd02
        sta sdd02
        jsr clock
        jsr mkut
        jsr t0go
        jsr kboot
        bcc kb1
        lda #1                  ; a KERNAL call or the ID failed: the drive is still in its DOS
        jmp fback
kb1:    lda #<img
        sta src
        lda #>img
        sta src + 1
        lda #<IMGN
        sta cnt
        lda #>IMGN
        sta cnt + 1
        jsr pboot
        lda res
        beq kb2
        lda #2                  ; no "up" from boot.s: the M-E may not have run
        jmp fback
kb2:    inc sesf                ; srv5 may run from here on: every way out QUITs first
        lda #3
        sta tries               ; in memory: pss leaves X at 0
kb3:    jsr pss
        lda res
        beq kb4
        dec tries
        bne kb3
        lda #3                  ; no session
        jmp fback
kb4:    ldx #0
        jsr snap                ; tb: the drive booted
        jmp rmain

; clock: cycles a frame by CIA 2 timer A from raster line 48 to line 48 (the low byte first, then bit 8:
; fast2.md review item 5). PAL (19,656) takes RG 14; PAL-N (20,280), NTSC (17,095), old NTSC (16,768) RG 15.
clock:  sei
c1:     lda $d012
        cmp #$30
        bne c1
        lda $d011
        bmi c1
        lda #$ff
        sta $dd04
        sta $dd05
        lda #$19                ; force load, one-shot, start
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
        sta $dd0e               ; stopped
        cli
        lda $dd04
        eor #$ff
        sta frm
        lda $dd05
        eor #$ff
        sta frm + 1             ; cycles a frame, about
        cmp #$4b
        bcc ntsc
        cmp #$4e
        bcs ntsc
        rts                     ; 19,200 to 19,967: the PAL clock, RG 14 as built
ntsc:   inc rg15
        ldx #3                  ; each read: abs -> abs,x that crosses a page (h4's rdp at RG 15)
nt1:    ldy rgo,x
        lda rgb,y
        ora #$10                ; lda abs $AD -> abs,x $BD; eor abs $4D -> abs,x $5D
        sta rgb,y
        lda rgl,x
        sta rgb + 1,y
        lda #>(PORT - ASR)
        sta rgb + 2,y
        dex
        bpl nt1
        rts
rgb     = rg1                   ; the sites, by offset from rg1 (one page: h4 asserts the loop's)
rgo:    .byte rg1 - rgb, rg2 - rgb, rg3 - rgb, rg4 - rgb
rgl:    .byte <(PORT - ASR), <(PORT - REL), <(PORT - ASR), <(PORT - REL)
.assert >(PORT - ASR) = >(PORT - REL), error, "ld: the RG 15 operands' high bytes"

; mkut: h4's UT1..UT4 (test_gcr_write.Srv5.up_tables): flip f of byte b is base_f, | $10 when bit c_f of b
; is 0 (CLK), | $20 when bit d_f is 0 (DATA); base $07 asserts ATN (flips 1, 3), $0F releases it.
mkut:   ldy #3
mu0:    lda uhi,y
        sta mu3 + 2
        ldx #0
mu1:    lda ubs,y
        sta ut
        txa
        and umc,y
        bne mu2
        lda ut
        ora #$10
        sta ut
mu2:    txa
        and umd,y
        bne mu4
        lda ut
        ora #$20
        sta ut
mu4:    lda ut
mu3:    sta $ff00,x
        inx
        bne mu1
        dey
        bpl mu0
        rts
uhi:    .byte >UT1, >UT2, >UT3, >UT4
ubs:    .byte $07, $0f, $07, $0f
umc:    .byte $40, $80, $04, $08
umd:    .byte $10, $20, $01, $02

kf:     jsr CLRCHN
        sec
        rts
ko:     ldx #15
        jmp CHKOUT
; kboot: OPEN 15,8,15; M-R $12, 6 (the ID the DOS learnt and the last header's: they must agree); M-W
; boot.s into $0500 in 32-byte pieces; M-E. Carry set on a failure.
kboot:  lda #0
        jsr SETNAM
        lda #15
        ldx #8
        ldy #15
        jsr SETLFS
        jsr OPEN
        bcs kf
        jsr ko
        bcs kf
        ldx #0
kr1:    lda mrc,x
        jsr CHROUT
        inx
        cpx #6
        bne kr1
        jsr CLRCHN
        ldx #15
        jsr CHKIN
        bcs kf
        ldx #0
kr2:    jsr CHRIN
        sta hid,x
        inx
        cpx #6
        bne kr2
        jsr CLRCHN
        lda STATUS
        and #$bf                ; EOI on the last byte
        bne kf
        lda hid
        cmp hid + 4
        bne kf
        lda hid + 1
        cmp hid + 5
        bne kf
        eor hid + 4
        sta idx
        lda #0
        sta bo
kw1:    jsr ko
        bcs kf
        lda #'M'
        jsr CHROUT
        lda #'-'
        jsr CHROUT
        lda #'W'
        jsr CHROUT
        lda bo
        jsr CHROUT
        lda #$05
        jsr CHROUT
        lda #BOOTN
        sec
        sbc bo
        cmp #33
        bcc kw2
        lda #32
kw2:    sta bn
        jsr CHROUT
        ldx bo
kw3:    lda boot,x
        jsr CHROUT
        inx
        dec bn
        bne kw3
        stx bo
        jsr CLRCHN
        lda bo
        cmp #BOOTN
        bne kw1
        jsr ko
        bcs kf2
        ldx #0
ke1:    lda mec,x
        jsr CHROUT
        inx
        cpx #5
        bne ke1
        jsr CLRCHN              ; the M-E runs after this UNLISTEN; no ATN from here to the session
        lda STATUS
        bne kf2
        clc
        rts
kf2:    jmp kf
mrc:    .byte "M-R", $12, $00, 6
mec:    .byte "M-E", $00, $05
bo:     .byte 0
bn:     .byte 0
ut:     .byte 0
boot:   .incbin "ld_boot.bin"
BOOTN   = * - boot
.assert BOOTN < 256, error, "ld: boot.s"
img:    .incbin "ld_img.bin"    ; srv5's records (test_gcr_write.Srv5.build: imga, then imgb)
IMGN    = * - img
resld:

; ---- the resident part ----
        .org RBASE
        .include "h4.s"
; nxw (lane A's interface, M1a's stub): the wanted set of track trk is every chain entry on trk not yet
; read: smap[s] = its block number k, or $FF; wcnt the count. acc takes the blocks (BHOOK).
nxw:    ldx #20
        lda #$ff
nw1:    sta smap,x
        dex
        bpl nw1
        inx
        stx wcnt
nw2:    lda ct,x
        cmp trk                 ; bit 7 (read) never matches
        bne nw3
        ldy cs,x
        txa
        sta smap,y
        inc wcnt
nw3:    inx
        cpx #FILE_N
        bne nw2
        rts

rmain:  lda #0
        sta ci
rm1:    ldx ci                  ; the next track: the first block not read yet
rm2:    cpx #FILE_N
        beq rm4
        lda ct,x
        bpl rm3
        inx
        jmp rm2
rm3:    stx ci
        sta trk
        jsr track
        bcc rm1
        lda #4                  ; a track failed MAXT commands
        jmp fback
rm4:    ldx #4
        jsr snap                ; tr: every block read
        jsr quit
        jsr rest
        jsr dwait
        bcc rm5
        lda #5                  ; the DOS did not come back: the file is in; READY with its pointers, no RUN
        sta rst
        lda #<FILE_E
        ldx #>FILE_E
        jsr ptrs
        jmp ready
rm5:    ldx #8
        jsr snap                ; tq: QUIT and the DOS back
.ifdef BENCH
        jsr bench
.endif
        lda #<FILE_E
        ldx #>FILE_E
        jmp run

; track: READs of trk until every wanted block is in (carry clear), MAXT commands at most (carry set)
track:  jsr nxw
        lda #0
        sta tries
tk1:    jsr mkcmd
        lda wcnt
        sta nblk
        lda #$80                ; no sector: no rescue on a first record
        sta lsec
        jsr prd
        inc ncmd
.ifdef BENCH
        jsr blog
.endif
        lda wcnt
        beq tk2
        inc tries
        lda tries
        cmp #MAXT
        bcc tk1
        rts                     ; carry set
tk2:    clc
        rts

; mkcmd: a READ for trk (srv4's frame, test_gcr_write.Srv4.cmd): op $1F with the density, trk (the drive's
; count: no offset, the head never recalibrates here), rd_perm(trk), nwant, want[21] in rd_perm, the XOR
mkcmd:  lda trk
        ldx #$60
        cmp #18
        bcc mc1
        ldx #$40
        cmp #25
        bcc mc1
        ldx #$20
        cmp #31
        bcc mc1
        ldx #0
mc1:    txa
        ora #$1f
        sta cmdb
        ldx ci                  ; srv5's pre-step (pst) after the track: op bit 4 clear, bit 3 the direction,
mn:     inx                     ; when the chain's next track (the first entry not read and not trk, as
        cpx #FILE_N             ; rmain picks it) is adjacent; else none (a normal seek)
        bcs mc1b
        lda ct,x
        bmi mn                  ; read
        cmp trk
        beq mn
        sec
        sbc trk                 ; next - trk
        cmp #1
        beq mi
        cmp #$ff
        bne mc1b
        lda #$e7                ; out (never from track 1: the next track is a real one)
        .byte $2c               ; bit abs: skips the lda
mi:     lda #$ef                ; in
        and cmdb
        sta cmdb
mc1b:
        lda trk
        sta cmdb + 1
        tax
        lda perm,x
        sta cmdb + 2
        lda wcnt
        sta cmdb + 3
        ldy #4
        ldx #0
mc2:    lda smap,x
        cmp #$ff
        beq mc3
        lda perm,x
        sta cmdb,y
        iny
mc3:    inx
        cpx #21
        bne mc2
        lda #0
mc4:    cpy #CMDN - 1
        beq mc5
        sta cmdb,y
        iny
        bne mc4
mc5:    lda #SEED
        ldx #CMDN - 2
mc6:    eor cmdb,x
        dex
        bpl mc6
        sta cmdb + CMDN - 1
        rts

; acc (h4's BHOOK): the record just stored; the block raw at BUFP. A plain record: the header checksum
; (s ^ trk ^ the disk ID) must hold. A rescued one (sector | $40, srv5's late block) counts only as the
; drive makes it: the previous record sector - 3 with the same header checksum (Srv4.parse). Then the
; sector must be wanted, its link (d0, d1) the chain's next block (or 0, the last byte), block 0's load
; address the file's, the XOR of the 256 bytes the drive's checksum. The data goes to its place as it is
; decoded (the dest of a rejected block is rewritten when the block comes again: it stays wanted).
acc:    dec pg                  ; one buffer page
        lda #0
        sta rsf
        lda secw
        cmp #FFSEC
        bne ac0
        rts
ac0:    sta lnew
        cmp #$40
        bcc ac1
        cmp #$40 + 21
        bcc ac0a
        jmp arj
ac0a:   and #$3f
        sta s
        sec
        sbc #3
        cmp lsec
        bne arj
        lda hkw
        cmp lhk
        bne arj
        lda s
        sta lnew                ; the mark as the drive makes it
        inc rsf
        jmp ac2
ac1:    sta s
        eor trk
        eor idx
        cmp hkw
        bne arj
ac2:    ldx s
        cpx #21
        bcs arj
        lda smap,x
        cmp #$ff
        beq arj                 ; not wanted, or in already
        sta k
        lda #0
        sta xs
        ldy #2
        lda k
        bne ac3
        ldy #4
ac3:    sty off
        ldy #0
ac4:    ldx BUFP,y              ; the link (and block 0's load address): decoded in place
        lda U2,x
        sta BUFP,y
        eor xs
        sta xs
        iny
        cpy off
        bne ac4
        ldx k
        inx
        cpx #FILE_N
        beq ac5
        lda ct,x
        and #$7f
        cmp BUFP
        bne arj
        lda cs,x
        cmp BUFP + 1
        bne arj
        jmp ac6
arj:    inc nrej
        jmp aex
ac5:    lda BUFP
        bne arj
        lda BUFP + 1
        cmp #FILE_LB
        bne arj
ac6:    lda k
        bne ac7
        lda BUFP + 2
        cmp #<FILE_L
        bne arj
        lda BUFP + 3
        cmp #>FILE_L
        bne arj
ac7:    lda k                   ; the page's base: FILE_L - 4 + 254 k
        asl
        sta w0
        lda #0
        rol
        sta w1
        lda #<(FILE_L - 4)
        sec
        sbc w0
        sta ad1 + 1
        sta ad2 + 1
        lda #>(FILE_L - 4)
        sbc w1
        clc
        adc k
        sta ad1 + 2
        sta ad2 + 2
        ldy off
        ldx k
        inx
        cpx #FILE_N
        beq ac9
ac8:    ldx BUFP,y              ; 24 cycles a byte
        lda U2,x
ad1:    sta $ffff,y
        eor xs
        sta xs
        iny
        bne ac8
        beq acx
ac9:    ldx BUFP,y              ; the last block: up to FILE_LB
        lda U2,x
ad2:    sta $ffff,y
        eor xs
        sta xs
        iny
.if FILE_LB < 255
        cpy #FILE_LB + 1
        bne ac9
aca:    ldx BUFP,y              ; the rest only counts in the XOR
        lda U2,x
        eor xs
        sta xs
        iny
        bne aca
.else
        bne ac9
.endif
acx:    lda xs
        cmp ckw
        beq acy
        jmp arj
acy:
        ldx s
        lda #$ff
        sta smap,x
        ldx k
        lda ct,x
        ora #$80
        sta ct,x
        dec wcnt
        inc nacc
        lda rsf
        beq aex
        inc nres
aex:    lda lnew
        sta lsec
        lda hkw
        sta lhk
        lda secw
        rts

quit:   ldx #CMDN - 1
qu1:    lda qframe,x
        sta cmdb,x
        dex
        bpl qu1
        lda #0
        sta nblk
        jmp prd

; rest: the KERNAL's state back: CIA 1 timer A (the jiffy IRQ: h4 ran it from $FFFF and stopped it), the
; bus port as the KERNAL left it, the file table (lfn 15 was never closed: the drive reset it), IRQs on
rest:   sei
        lda $02a6
        beq re1
        lda #$25                ; PAL: $4025
        ldx #$40
        bne re2
re1:    lda #$95                ; NTSC: $4295
        ldx #$42
re2:    sta $dc04
        stx $dc05
        lda #$11
        sta $dc0e
        lda $dc0d
        lda sdd00
        sta $dd00
        lda sdd02
        sta $dd02
        cli
        jmp CLALL

; dwait: the DOS back after QUIT (its reset). Not the KERNAL's LISTEN: an ATN that falls while the drive
; resets is an edge its DOS never sees, the 1541's ATN acknowledge holds DATA in hardware, and the KERNAL waits
; for DATA with no timeout (seen under VICE). So: ATN and CLK held 1 ms, DATA must be held; CLK released, the
; DOS's ATN service releases DATA within about 6 ms; ATN released either way (a fresh edge each try, and a DOS
; that served it sees an ATN sequence with no byte). 250 tries, about 7 s.
dwait:  lda #250
        sta tries
dw1:    lda $dd00
        ora #$18                ; ATN and CLK held
        sta $dd00
        ldx #1
        jsr dms
        bit $dd00
        bmi dw4                 ; DATA released: no acknowledge
        lda $dd00
        and #$ef                ; CLK released
        sta $dd00
        ldx #0
        ldy #2
dw2:    bit $dd00
        bmi dw5                 ; DATA released: the DOS serves ATN
        dex
        bne dw2
        dey
        bne dw2
dw4:    jsr dw6
        ldx #20
        jsr dms
        dec tries
        bne dw1
        sec
        rts
dw5:    jsr dw6
        ldx #10
        jsr dms
        clc
        rts
dw6:    lda $dd00
        and #$e7                ; ATN and CLK released
        sta $dd00
        rts

; fback: the fallback, A the reason: QUIT if a session ran, the KERNAL back, LOAD"FILE",8,1 by the ROM
fback:  sta rst
        lda sesf
        beq fb1
        jsr quit
fb1:    jsr rest
        jsr dwait
        bcs fb3                 ; no DOS: the KERNAL's handshake would wait for ever, so no LOAD
        jsr kload
        bcc fb2
fb3:    lda #0                  ; the LOAD failed or never ran: NEW (LD's stub at $0801 is gone), READY
        sta $0801
        sta $0802
        lda #<$0803
        ldx #>$0803
        jsr ptrs
        jmp ready               ; rst says why
fb2:    txa
        pha
        tya
        tax
        pla
        jmp run                 ; A/X the end

; kload: the KERNAL's LOAD"FILE",8,1; carry set on an error, else X/Y the end
kload:  lda #1
        ldx #8
        ldy #1
        jsr SETLFS
        lda #NAMEN
        ldx #<name
        ldy #>name
        jsr SETNAM
        lda #0
        jmp LOAD


; snap: the 32-bit cycle count (CIA 2's timers, t0go) into tms + X (X 0, 4, 8, 12), little-endian, counting
; down from $FFFFFFFF; stopped while it is read, a few cycles lost a snap
snap:   lda #$00
        sta $dd0e
        lda $dd04
        sta tms,x
        lda $dd05
        sta tms + 1,x
        lda $dd06
        sta tms + 2,x
        lda $dd07
        sta tms + 3,x
        lda #$01
        sta $dd0e
        rts
t0go:   lda #$7f
        sta $dd0d               ; no NMIs from CIA 2
        lda #$ff
        sta $dd04
        sta $dd05
        sta $dd06
        sta $dd07
        lda #$51                ; B: A's underflows, loaded, started; then A: cycles
        sta $dd0f
        lda #$11
        sta $dd0e
        rts

.ifdef BENCH
; bench: the test reads the file's memory (bst 1), pokes bgo 1; the KERNAL's LOAD of the same file, timed
; (tk, its end at kend); bst 2; the test compares again and pokes bgo 2; then RUN as usual
bench:  inc bst
bn1:    lda bgo
        beq bn1
        jsr t0go
        jsr kload
        stx kend
        sty kend + 1
        rol lerr                ; the carry: an error
        ldx #12
        jsr snap
        inc bst
bn2:    lda bgo
        cmp #2
        bne bn2
        rts
; blog: a command's record, 7 bytes: trk, n, h4's res, the first and the last record's end (REC + 2, + 3)
blog:   ldx logn
        cpx #LOGMAX * 7
        bcs bl9
        lda trk
        sta log,x
        lda n
        sta log + 1,x
        lda res
        sta log + 2,x
        lda REC + 2
        sta log + 3,x
        lda REC + 3
        sta log + 4,x
        ldy n
        beq bl8
        lda #0
bl2:    clc
        adc #5
        dey
        bne bl2
        tay                     ; 5n
        lda REC - 3,y
        sta log + 5,x
        lda REC - 2,y
        sta log + 6,x
bl8:    txa
        clc
        adc #7
        sta logn
bl9:    rts
LOGMAX  = 32
bst:    .byte 0
bgo:    .byte 0
kend:   .word 0
lerr:   .byte 0
logn:   .byte 0
log:    .res LOGMAX * 7
.endif

; the results (the test reads them by label)
rst:    .byte 0                 ; 0 fast; else the fallback's reason (1 KERNAL/ID, 2 boot, 3 session, 4 a track, 5 the DOS)
rg15:   .byte 0
frm:    .word 0
tms:    .res 16                 ; tb, tr, tq, tk (BENCH)
ncmd:   .byte 0
nacc:   .byte 0
nrej:   .byte 0
nres:   .byte 0
sesf:   .byte 0
s01:    .byte 0
sdd00:  .byte 0
sdd02:  .byte 0
hid:    .res 6
idx:    .byte 0
trk:    .byte 0
ci:     .byte 0
wcnt:   .byte 0
tries:  .byte 0
smap:   .res 21
lsec:   .byte 0
lhk:    .byte 0
lnew:   .byte 0
rsf:    .byte 0
s:      .byte 0
k:      .byte 0
off:    .byte 0
w0:     .byte 0
w1:     .byte 0
        .include "ldres.inc"    ; ldtool.py: ct, cs (the chain: block k's track, sector), perm, qframe, name
; run: A/X the end; BASIC's pointers as LOAD sets them, BASIC back in, RUN (or READY for a file not at $0801).
; Last, above $C000: the store to $01 puts BASIC's ROM back over RBASE..$BFFF
run:    jsr ptrs
        lda s01
        sta $01
.if FILE_L = $0801
        jsr $a659               ; CLR and the text pointer to the start
        jmp $a7ae               ; NEWSTT: RUN
.else
        jmp ($a002)
.endif
ptrs:   sta $2d                 ; BASIC's end pointers as LOAD sets them, A/X the end
        sta $ae
        stx $2e
        stx $af
        rts
ready:  lda s01
        sta $01
        jmp ($a002)             ; READY
rend:
.assert ip = src, error, "ld: h4's ip"
.assert run >= $c000, error, "ld: run under BASIC's ROM"
.ifndef SIZE                    ; ldtool's first pass, for the size
.assert rend <= UT1, error, "ld: the resident part runs into UT1"
.assert (RBASE & $ff) = 0 .and RBASE + ((rend - RBASE + 255) & $ff00) <= UT1, error, "ld: relocation's pages"
.endif
.assert FILE_N > 0 .and FILE_N < 256, error, "ld: the file's blocks"
