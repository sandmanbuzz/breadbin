; ld.s: the standalone loader (fast2.md, "Standalone loader (lane B, 2026-12-06)" and "Chain loader (lane
; C)"). A PRG for a stock C64 KERNAL and a stock 1541: LOAD"LD",8,1 and RUN, and it loads NAME with srv5 and
; runs it. Built by ldtool.py, which writes ldcfg.inc (RBASE, the name's length), ldname.inc and ldres.inc.
;   1 the transient part (at $0801, overwritten by the file later): relocate the resident part to RBASE;
;     measure cycles a frame (RG 14 PAL, else RG 15: h4's four receive reads patched); build h4's UT
;     tables; by the KERNAL: OPEN 15, M-R the disk ID the DOS read from the headers, M-W boot.s to $0500
;     and M-E it (no CLOSE: no ATN until the session); stream srv5 and its tables (h4 pboot); a session.
;   2 the resident part (RBASE up to $CFFF, BASIC banked out while it runs): the name in the directory
;     (track 18), then the file along its T/S chain by prediction (lane A's chainload.py), each block
;     checked and stored as it arrives (acc, h4's BHOOK); QUIT; the KERNAL's timer, the bus lines and its
;     file table put back; wait for the DOS; RUN.
;   Any failure falls back to the KERNAL's LOAD of the same name (QUIT first if a session ran).
; Contracts (fast2.md): the up-link is ATN, so every other device on the bus must be silenced or off (the
; VICE test has drive 8 alone; a silencer is not built in); screen on; interrupts off from the boot to QUIT.
.setcpu "6502"
.include "ldcfg.inc"            ; ldtool.py: RBASE, NAMEN, SEED, BENCH, BADT/BADS (a test's fault)
LDR   = 1                       ; h4: no org, rts from the entries
W2    = 1
KRS   = 1
.ifdef H81                      ; the 1581 hook: srv81's plain bytes (RAW), a stream of up to 255 records (LONGN)
BHOOK = acc81
RAW   = 1
LONGN = 1
.else
BHOOK = acc
.endif
.ifdef BST                      ; h4's burst: the block in the stack page, acc a JMP both ways, no JSR under it
BLK   = $0100
.else
BLK   = BUFP
.endif
.ifdef HOOK                     ; hook.s: the resident ILOAD hook (fast2.md, "Resident LOAD (loader lane F)")
        .include "hookcfg.inc"
.else
LIMIT = RBASE                   ; a fast load ends below this
UT1   = $ca00                   ; h4 sn's tables, built at run time (mkut)
UT2   = $cb00
UT3   = $cc00
UT4   = $cd00
REC   = $ce80                   ; h4's records, 5 a block, 21 at most a command
DEST  = $cf                     ; the block's page (acc puts pg back after each block)
BUFP  = DEST * 256
.endif
.ifdef NMIT
MAXJ  = 255                     ; the test's NMIs spoil many
.else
MAXJ  = 24                      ; blocks rejected in a LOAD before the fallback
.endif
MAXT  = 6                       ; commands without progress (a track, the directory) before the fallback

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
w0     = zp                     ; jbase's page base (the directory's pointer is done by then)
w1     = zp + 1

; ---- the transient part ----
.ifdef HOOK
        .include "hookins.s"
.else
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
        jsr hbus
        bcs kb0
        lda #11                 ; another device on the bus: drive 8 still in its DOS
        jmp fback
kb0:    jsr kboot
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

LISTEN = $ffb1
UNLSN  = $ffae
.macro kcall t
        jsr t
.endmacro
        .include "bus.inc"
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
boot:   .incbin "ld_boot.bin"
BOOTN   = * - boot
.assert BOOTN < 256, error, "ld: boot.s"
img:    .incbin "ld_img.bin"    ; srv5's records (test_gcr_write.Srv5.build: imga, then imgb)
IMGN    = * - img
.endif
resld:

; ---- the resident part ----
        .org RBASE
.ifdef HOOK
hsig:   .byte SIG0, SIG1        ; the stub checks these before it jumps in
        jmp hmain
.endif
.ifdef H81
PBD = 10                        ; boot81's receive is a 2 MHz loop of about 17 us a bit
.elseif .defined(RES)
PBD = 4                         ; pstr: 53 or 54 cycles a bit (52 us at NTSC's clock) against boot.s's 29
.endif
        .include "h4.s"

; Lane C: the file is found by name in the directory and read along its T/S chain by prediction (lane A's
; chainload.py, ported). The directory: READ 18/1 alone, then every sector of 18 not yet read, until the walk
; from 18/1 along the links reaches a block whose entries hold the first match (dacc scans each block as it
; comes). The file: the first command asks for its first block alone (the load address); then each command
; asks for the blocks the DOS's rule predicts on the track from the anchor (the chain's next block, known by a
; link) at interleave kil (6, SAVE's, then learnt from the first pair on one track). Each block goes straight to its
; predicted index's place (facc); its link (d0, d1) is set aside in l0/l1, never stored. walk accepts along
; the chain only (a block counts when the one before it names it), from the anchor; what it does not reach is
; predicted and asked again. Per track (the arrays, by sector): pos the predicted index (from jb) or $FF;
; own[i] the sector whose bytes sit at index jb + i, $FF none; us bit 0 accepted, bit 1 another file's (the
; DOS skipped it); tu dos_next's used set. In the directory phase pos is the match's track ($FF a match that is
; not a closed PRG), own its sector, tu its block count, us read.

nsec:   ldx #21                 ; X: the sectors of track A
        cmp #18
        bcc nsx
        ldx #19
        cmp #25
        bcc nsx
        ldx #18
        cmp #31
        bcc nsx
        ldx #17
nsx:    rts

; newtrk: track A, its anchor X (index jj)
newtrk: sta trk
        stx an
        jsr nsec
        stx nsc
        lda jj
        sta jb
        ldx #20
nt0:    lda #0
        sta us,x
        lda #$ff
        sta own,x
        dex
        bpl nt0
        inx
        stx ncm
        stx kkn                 ; the interleave learnt again on every track (a full track hides it)
        rts

; dnx: the DOS's next sector after A at interleave kv over the used set tu (d64lay.dos_next); carry set: none
dnx:    clc
        adc kv
        cmp nsc
        bcc dx4
        sbc nsc
        beq dx3
        sbc kw                  ; (carry set) the wrap rule: the stock DOS takes 1 off, JiffyDOS's 1541 none
dx3:    cmp nsc                 ; an interleave learnt on a longer track
        bcc dx4
        sbc nsc
        jmp dx3
dx4:    tax
        ldy nsc
dx5:    lda tu,x
        beq dx6
        inx
        cpx nsc
        bcc dx7
        ldx #0
dx7:    dey
        bne dx5
        sec                     ; full
        rts
dx6:    txa
        clc
        rts

; tuc: tu = us AND A (bit 0: the accepted; 3: the accepted and another file's)
tuc:    sta dsv
        ldx #20
tc0:    lda us,x
        and dsv
        sta tu,x
        dex
        bpl tc0
        rts

wclr:   ldx #20                 ; nothing predicted, then (wcs) nothing wanted; the directory phase keeps pos
        lda #$ff
wc0:    sta pos,x
        dex
        bpl wc0
wcs:    ldx #20
        lda #$ff
wc1:    sta smap,x
        dex
        bpl wc1
        inx
        stx wcnt
        rts

; plan (chainload.plan): smap the sectors to ask (wcnt), pos every predicted sector's index
plan:   jsr wclr
        lda ldk
        bne pl1
        ldx an                  ; the first command: block 0 alone
        lda #0
        sta pos,x
        sta smap,x
        inc wcnt
        rts
pl1:    lda #3
        jsr tuc
        ldx #0
        ldy #0
pl3:    lda tu,x
        beq pl4
        iny
pl4:    inx
        cpx nsc
        bne pl3
        sty mcnt                ; min(the free sectors, N - J): block N - 1 goes to the stash (facc) until the
        lda nsc                 ; walk proves it
        sec
        sbc mcnt
        sta mcnt
        lda nn
        sec
        sbc jj                  ; N - J, 1 at least
        cmp mcnt
        beq pl6s
        bcc pl6s
        ror pstf                ; carry set: the file goes on past this track (mkcmd's pre-step)
        bmi pl7                 ; always
pl6s:   sta mcnt
pl7:    lda jj
        sec
        sbc jb
        sta pix
        lda an
        sta psx
pl8:    ldx psx
        lda pix
        sta pos,x
        tay
        lda own,y
        cmp psx
        beq pl9                 ; in its place already
        lda pix
        sta smap,x
        inc wcnt
pl9:    lda #1
        sta tu,x
        inc pix
        dec mcnt
        beq plx
        lda kil
        sta kv
        lda psx
        jsr dnx
        bcs plx
        sta psx
        jmp pl8
plx:    rts

; walk (chainload.walk): A 0 more, 1 a new track, 2 done (eb blocks, el the last one's d1); carry set: broken
walk:   lda #3                  ; tu = us here and at each turn (a block costs a few hundred cycles: the drive waits)
        jsr tuc
wkl:    lda jj
        sec
        sbc jb
        cmp nsc
        bcs wkf                 ; more blocks on the track than sectors
        tax
        lda own,x
        cmp an
        bne wkm
        ldx an
        lda l0,x
        sta lkt
        lda l1,x
        sta lks
        lda us,x
        ora #1
        sta us,x
        sta tu,x
        inc jj
        beq wkf
        inc nacc
        lda #0
        sta ncm                 ; progress
        lda lkt
        bne wk0
        lda jj
        cmp nn
        bne wkf                 ; the chain ends before the directory's count: not ours, or damaged
        sta eb
        lda lks
        sta el
        lda #2
        clc
        rts
wk0:    ldx jj
        cpx nn
        beq wkf                 ; longer than the directory's count
wk1:    cmp trk
        beq wk2
        cmp #1                  ; another track
        bcc wkf
        cmp #36
        bcs wkf
        jsr nsec
        cpx lks
        bcc wkf
        beq wkf
        lda lkt
        ldx lks
        jsr newtrk
        lda #1
        clc
        rts
wkm:    lda #0
        clc
        rts
wkf:    sec
        rts
wk2:    ldx lks                 ; the same track: no loop, on the track
        cpx nsc
        bcs wkf
        lda us,x
        lsr
        bcs wkf
        lda kkn
        bne wk4
        lda #1                  ; the track's first pair: the last interleave if it fits; else SAVE's and JiffyDOS's
        jsr tuc                 ; 1541's (6, its wrap rule 0), the stock DOS's (10, 1); else the smallest
        lda kil
        sta kv
        jsr dnx2
        beq wk3s
        lda #6
        ldx #0
        jsr dnxk
        beq wk3y
        lda #10
        ldx #1
        jsr dnxk
        beq wk3y
        lda #1                  ; (kw 1: dnx2 puts it back)
        sta kv
wk3:    lda an
        jsr dnx
        bcs wk3n
        cmp lks
        beq wk3y
wk3n:   inc kv
        lda kv
        cmp nsc
        bcc wk3
        bcs wk3w
wk3y:   lda kv
        sta kil
wk3s:   inc kkn
wk3w:   lda #3
        jsr tuc
        bmi wk6                 ; always
wk4:    lda us,x                ; what the DOS skipped from an to lks is another file's
        and #$fd
        sta us,x                ; (0: not accepted)
        sta tu,x
        lda kil
        sta kv
        jsr dnx2
        beq wk6                 ; predicted: nothing skipped (every block's path: one dnx)
        lda an
        jsr dnx                 ; again, under the rule kept: the walk below starts from the prediction
        bcs wk6
        ldy nsc
wk5:    cmp lks
        beq wk6
        tax
        lda us,x
        lsr
        bcs wk5a
        lda #2
        sta us,x
        sta tu,x
wk5a:   inx
        cpx nsc
        bcc wk5b
        ldx #0
wk5b:   txa
        dey
        bne wk5
wk6:    lda lks
        sta an
        jmp wkl

; dnx2: dnx from an under the wrap rule kw, else under the other one, which is then kept. Z set: lks it is
; (dnxk: at interleave A, kw X)
dnxk:   sta kv
        stx kw
dnx2:   jsr d2a
        beq d2x
        jsr d2f
        jsr d2a
        beq d2x
        jsr d2f                 ; neither: the rule as it was
d2n:    lda #1                  ; Z clear
d2x:    rts
d2f:    lda kw
        eor #1
        sta kw
        rts
d2a:    lda an
        jsr dnx
        bcs d2n                 ; the track is full
        cmp lks
        rts

; ust: before anything goes out by UT1: a block N - 1 stashed there, not proven, is dropped and UT1 built again
ust:    ldx stf
        beq usx
        lda #$ff
        sta own - 1,x
        lda #0
        sta stf
        tay                     ; UT1 alone (about 9 ms)
        .byte $2c               ; bit abs: over the ldy
; mkut: h4's UT1..UT4 (test_gcr_write.Srv5.up_tables): flip f of byte b is base_f, | $10 when bit c_f of b
; is 0 (CLK), | $20 when bit d_f is 0 (DATA); base $07 asserts ATN (flips 1, 3), $0F releases it.
mkut:   ldy #3
mu0:    lda uhi,y
        sta mu3 + 2
        ldx #0
mu1:    lda ubs,y
        sta dsv
        txa
        and umc,y
        bne mu2
        lda dsv
        ora #$10
        sta dsv
mu2:    txa
        and umd,y
        bne mu4
        lda dsv
        ora #$20
        sta dsv
mu4:    lda dsv
mu3:    sta $ff00,x
        inx
        bne mu1
        dey
        bpl mu0
usx:    rts
uhi:    .byte >UT1, >UT2, >UT3, >UT4
ubs:    .byte $07, $0f, $07, $0f
umc:    .byte $40, $80, $04, $08
umd:    .byte $10, $20, $01, $02

; stcp: the walk is done; jbase has been for block N - 1: its bytes from the stash to their place. Z, A, Y
stcp:   lda stf
        beq usx                 ; a file of one block
        ldy el
st1:    cpy #2
        bcc usx
        lda UT1,y
        sta (w0),y
        dey
        bne st1                 ; always

; jbase: A the block index j; w0/w1 its page base LOAD - 4 + 254 j (byte y of the block goes to base + y)
.macro xck fail                 ; A the XOR of a block: not its checksum, or an NMI since h4's blk
.ifdef BST
        eor ckw
        ora nmf
.else
        cmp ckw
.endif
        bne fail
.endmacro
.macro jbm
        sta w1
        asl
        sta w0
        lda #0
        rol
        sta dsv
        lda lm4l
        sec
        sbc w0
        sta w0
        lda lm4h
        sbc dsv
        clc
        adc w1
        sta w1
.endmacro
jbase:  jbm
        rts

.ifndef H81                      ; (the 1581 hook has none of the 1541 core: directory, chain, rescue)
; cmd: one READ of trk for the smap set; ncmd counts
cmd:
.ifdef HOOK
        jsr hstop               ; RUN/STOP between commands: QUIT and BREAK
.endif
        jsr ust
        jsr mkcmd
        lsr pstf                ; one command's flag
        lda wcnt
        sta nblk
        lda #$80                ; no sector: no rescue on a first record
        sta lsec
        jsr prd
        inc ncmd
.ifdef BENCH
        jsr blog
.endif
        rts

rmain:  lda #0
.ifndef HOOK
        sta $0801               ; RUN only if a program lands at $0801 (run)
        sta $0802
.endif
        sta jj
        sta tries
        sta pstf
        sta stf
.ifdef HOOK
        sta idk
.endif
        lda #$80
        sta mode
        lda #18
        ldx #1
        jsr newtrk
rd1:    jsr wcs                 ; the directory: 18/1 alone first, then every sector not yet read
.ifdef HOOK
        lda idk                 ; and 18/0 (the BAM: the disk's ID, hdir) until it is in
        bne rd1a
        stx smap                ; (X 0)
        inc wcnt
rd1a:
.endif
        ldx #1
rd2:    lda us,x
        bne rd3
        lda #0
        sta smap,x
        inc wcnt
        lda tries
        beq rd4
rd3:    inx
        cpx #19
        bne rd2
rd4:    jsr cmd
.ifdef HOOK
        jsr idck
        bcs rid
.endif
        jsr dwk
        bcs rdf
        bne rf0
        inc tries
        lda tries
        cmp #MAXT
        bcc rd1
rdf:    lda #6                  ; not found, not a closed PRG, a broken directory
.ifdef HOOK
        ldx idk
        bne rd9
rid:    lda #10                 ; the disk's ID: 18/0 never read, or not the headers' (hdir, idck)
rd9:
.endif
        jmp fback
rf0:    ldx #16
        jsr snap                ; td: the directory read
        lda #0                  ; the file
        sta mode
        sta ldk
        sta kkn
        sta lbad
        sta kw
        lda #6
        sta kil
        lda ftk
        beq rdf
        cmp #36
        bcs rdf
        jsr nsec
        cpx fsc
        bcc rdf
        beq rdf
        lda ftk
        ldx fsc
        jsr newtrk
rf1:    lda lbad
        bne r7
        lda ldk
        beq rf2
        lda jmx
        cmp nn
        bcc r7                  ; the directory's count does not fit below the resident part
rf2:    jsr plan
        lda wcnt
        beq r8
        lda nrej                ; too many bad blocks: no trust in one byte of checksum each
        cmp #MAXJ
        bcs r4
        inc ncm
        lda ncm
        cmp #MAXT + 1
        bcs r4
        jsr cmd
        jsr walk
        bcs r8
        cmp #2
        bne rf1
        jmp rok
r4:     lda #4                  ; MAXT commands on a track without the walk moving
        jmp fback
r7:     lda #7                  ; the load address or the size: not for the fast path
        jmp fback
r8:     lda #8                  ; the chain is broken (a loop, a link off the disk), or nothing to ask
        jmp fback

.ifdef HOOK
; hdir: a directory record (HOOK: no I0, no M-R; fast2.md lane G). The disk's ID comes in the same command
; as the first directory block: 18/0, decoded and its XOR checked, must link to 18/1 and carry in $A2, $A3
; the ID its own header gives (hk ^ 0 ^ 18): then idx, idk 1; a different one: idk $80 (idck falls back).
; Any other sector: its header's checksum kept (dhk), checked by idck once idx is known; then dacc.
hdir:   lda s
        bne hd5
        lda idk
        bne hdr
        lda smap
        cmp #$ff
        beq hdr
        ldy #0
        sty xs
hd1:    ldx BLK,y
        lda U2,x
        sta BLK,y
        eor xs
        sta xs
        iny
        bne hd1
        xck hdr
        lda BLK
        cmp #18
        bne hd8
        lda BLK + 1
        cmp #1
        bne hd8
        lda hkw
        eor trk
.ifdef BADID
        eor #1                  ; lab: a BAM whose ID is not the headers'
.endif
        sta xs
        lda BLK + $a2
        eor BLK + $a3
        cmp xs
        bne hd8
        sta idx
        inc idk
        jmp aex
hd8:    lda #$80
        sta idk
hdr:    jmp arj
hd5:    cmp #19
        bcs hdr
        tax
        lda hkw
        sta dhk,x
        jmp dacc

; idck: after each directory command. No ID yet: no block read counts (us cleared, read again with 18/0).
; Else every block read must have had the header s ^ 18 ^ idx. Carry set: fall back (idk $80, or a header
; that is not the disk's).
idck:   lda idk
        bmi qicf
        bne qic1
        ldx #18
qic0:    sta us,x
        dex
        bne qic0
        clc
        rts
qic1:    ldx #18
qic2:    lda us,x
        beq qic3
        txa
        eor trk
        eor idx
        cmp dhk,x
        bne qicf
qic3:    dex
        bne qic2
        clc
        rts
qicf:    sec
        rts
.endif

.ifndef HOOK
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
        sta fend
        lda w1
        adc #0
        sta fend + 1
        jsr quit
        jsr rest
        jsr dwait
        bcc rm5
        lda #5                  ; the DOS did not come back: the file is in, its pointers set, no RUN: ?DEVICE NOT PRESENT
        sta rst
        lda fend
        ldx fend + 1
        jsr ptrs
        jmp dnp
rm5:    ldx #8
        jsr snap                ; tq: QUIT and the DOS back
.ifdef BENCH
        jsr bench
.endif
        lda fend
        ldx fend + 1
        jmp run
.endif

; dwk: the directory walk from 18/1: A 0 more (a block not read yet), 1 found (ftk, fsc, nn); carry set: not
; found or the directory broken
dwk:    lda #1
        sta dcs
        lda #20
        sta dcnt
dk0:    ldx dcs
        lda us,x
        beq dkm
        lda pos,x
        beq dk1
        cmp #$ff
        beq dkf
        sta ftk
        lda own,x
        sta fsc
        lda tu,x
        sta nn
        lda #1
dkm:    clc                     ; (A 0)
        rts
dk1:    lda l0,x
        cmp #18
        bne dkf                 ; the end (0): not found; another track: broken
        lda l1,x
        beq dkf
        cmp #19
        bcs dkf
        sta dcs
        dec dcnt
        bne dk0
dkf:    sec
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
        bit pstf                ; srv5's pre-step (pst) after the track, only when plan saw the file go on past
        bpl mc1b                ; it (the next track is not known yet: the DOS's rule, away from 18, a wrong
        ldy trk                 ; guess costs a step back): op bit 4 clear, bit 3 the direction; none on 18,
        cpy #18                 ; 1 (the stop) and 35 up
        beq mc1b
        bcc mco
        cpy #35
        bcs mc1b
        and #$ef                ; in
        bne mc1b                ; always
mco:    cpy #2
        bcc mc1b
        and #$e7                ; out
mc1b:   sta cmdb
        lda trk
        sta cmdb + 1
        tax
        lda perm,x
        sta cmdb + 2
        lda wcnt
        sta cmdb + 3
        ldy #4
        sty mps
        ldx #0
mc2:    lda smap,x
        cmp #$ff
        beq mc3
        cpx psx                 ; the last predicted: want[0] below (srv5 rescues it too; fa3 proves it by
        bne mc2a                ; the link of the block before it)
        sty mps
mc2a:   lda perm,x
        sta cmdb,y
        iny
mc3:    inx
        cpx #21
        bne mc2
        ldx mps                 ; swap it with the first
        lda cmdb,x
        pha
        lda cmdb + 4
        sta cmdb,x
        pla
        sta cmdb + 4
        lda #0
.endif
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

.ifdef H81
; BST: the block is the stack page's raw wire words (h4 urel: plain = raw xor iob; the XOR over 256 of them is the plain
; one's, iob cancelling), and acc81 returns by JMP bret with SP inside the block: no JSR here.
.macro r81
.ifdef BST
        jmp bret
.else
        rts
.endif
.endmacro
.macro x81
.ifdef BST
        eor iob
.endif
.endmacro
; acc81 (h4's BHOOK, RAW: the block as the 1581 sent it, d0 .. d255 at BLK, ck, hk and the sector plain): op 3's
; records (srv81.s ld3) are stored as they come. The block's XOR must be ck and hk 0; the first block's bytes 2/3
; are the load address (SA 0: $C3/$C4), then its bytes from 4 and every later block's from 2 go to (zp): a last
; block (link track 0) to its link sector, the others whole. Past LIMIT is rst 7, a bad block rst 8 (b81: the
; first, the rest of the stream ignored); the $FF record's hk is fhk. Returns A = secw (h4 compares it with FFSEC).
acc81:
.ifndef BST
        dec pg                  ; one buffer page
.endif
        lda secw
        cmp #FFSEC
        bne a81a
        ldx hkw
        stx fhk
        r81
a817:   lda #7
        sta b81
        jmp a819
a818:   jmp dbgx                ; TEMP debug
a819:   lda secw
        r81
a81a:   lda b81
        bne a819
.ifdef BST
        lda nmf                 ; a RESTORE inside the burst: the block is spoilt
        bne a818
.endif
        ldy #0
        tya
a81b:   eor BLK,y
        iny
        bne a81b
        cmp ckw
        bne a818
        lda hkw
        bne a818
        ldx #2
        lda f81
        bne a81d
        ldx #4
        lda hsa
        bne a81c
        lda $c3
        x81
        sta BLK + 2
        lda $c4
        x81
        sta BLK + 3
a81c:   lda BLK + 3
        x81
        cmp #4
        bcc a817                ; below $0400
        cmp #>LIMIT
        bcs a817                ; at or past the resident part
        sta zp + 1
        lda BLK + 2
        x81
        sta zp
        inc f81
a81d:   inc $03de
        stx st81
        lda BLK
        x81
        beq a81e
        lda #0                  ; a whole block: to byte 255
        beq a81f
a81e:   inc lst81              ; the last: to its link sector
        lda BLK + 1
        x81
        clc
        adc #1
        bcs a81f                ; 255: all of it
        cmp st81
        bcs a81f
        jmp a818
a81f:   sta e81
        sec
        sbc st81
        bne a81k
        jmp a819                ; no bytes
a81k:
        clc
        adc zp
        tax
        lda zp + 1
        adc #0
        cmp #>LIMIT
        bcc a81g
        bne a81j
        cpx #0
        beq a81g
a81j:   jmp a817
a81g:   ldx st81
        ldy #0
a81h:   lda BLK,x
        x81
        sta (zp),y
        iny
        inx
        cpx e81
        bne a81h
        tya
        clc
        adc zp
        sta zp
        bcc a81r
        inc zp + 1
a81r:   lda secw
        r81
dbn:    sta $03d8,x             ; TEMP debug: A into RAM $03D8+X
        inx
        rts
dbgx:   ldy #0                  ; TEMP debug
        tya
a81x:   eor BLK,y
        iny
        bne a81x
        ldx #0
        jsr dbn
        lda ckw
        jsr dbn
        lda hkw
        jsr dbn
        lda secw
        jsr dbn
        lda zp + 1
        jsr dbn
        lda nmf
        jsr dbn
        ldy #63
dbc1:   lda BLK,y
        sta $0380,y
        dey
        bpl dbc1
        ldy #15
dbc2:   lda BLK + 240,y
        sta $03c0,y
        dey
        bpl dbc2
        inc $03df
        jmp a819
.endif

.ifndef H81
; acc (h4's BHOOK): the record just stored; the block raw at BLK. With BST every record is a plain one, acc
; is jumped to with SP inside the block, so nothing from here to bret may JSR. A plain record: the header checksum
; (s ^ trk ^ the disk ID) must hold. A rescued one (sector | $40, srv5's late block) counts only as the
; drive makes it: the previous record sector - 3 with the same header checksum (Srv4.parse); the directory
; takes no rescued block. Then the directory's (dacc) or the file's (facc).
acc:
.ifdef BST
        lda secw
        cmp #FFSEC
        bne ac0
        jmp bret
ac0:
.else
        dec pg                  ; one buffer page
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
        bcs arj
        and #$3f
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
        bit mode
        bmi arj
        jmp facc
.endif
ac1:    sta s
.ifdef HOOK
        bit mode
        bpl ac2
        jmp hdir                ; the directory: its headers checked after the command (idck)
ac2:
.endif
        eor trk
        eor idx
        cmp hkw
        bne arj
.ifndef HOOK
        bit mode
        bmi dacc
.endif
        jmp facc
arj:    inc nrej
aex:
.ifdef BST
        lda secw
        jmp bret
.else
        lda lnew
        sta lsec
        lda hkw
        sta lhk
        lda secw
        rts
.endif

; dacc: a directory block, wanted: decoded in place, the XOR checked; its link; the first entry (not
; scratched) whose name matches pat ('?' one character, '*' the rest) into pos/own/tu
dacc:   ldx s
        cpx #19
        bcs arj
        lda smap,x
        cmp #$ff
        beq arj
        ldy #0
        sty xs
da0:    ldx BLK,y
        lda U2,x
        sta BLK,y
        eor xs
        sta xs
        iny
        bne da0
        xck arj
        ldx s
        lda BLK
        sta l0,x
        lda BLK + 1
        sta l1,x
        lda #1
        sta us,x
        lda #0
        sta pos,x
        sta zp
        lda #>BLK
        sta zp + 1
de0:    ldy #2
        lda (zp),y
        beq de8                 ; scratched
        ldx #0
        ldy #5
de1:    lda pat,x
        cmp #'*'
        beq de5
        cmp #'?'
        beq de2
        cmp (zp),y
        bne de8
        cmp #$a0                ; the pattern's end matched by the name's: the DOS looks no further
        beq de5                 ; ("X", $A0, ",8,1" is LOAD"X")
de2:    iny
        inx
        cpx #16
        bne de1
de5:    ldx s                   ; the first match: the DOS decides anything but a closed PRG
        ldy #2
        lda (zp),y
        and #$bf
        cmp #$82
        bne de6
        iny
        lda (zp),y
        beq de6
        sta pos,x
        iny
        lda (zp),y
        sta own,x
        ldy #31
        lda (zp),y
        beq de7
        lda #$ff                ; 256 blocks or more: past any fast load (jmx)
        bne de9
de7:    dey
        lda (zp),y
de9:    sta tu,x
        jmp aex
de6:    lda #$ff
        sta pos,x
        jmp aex
de8:    lda zp
        clc
        adc #32
        sta zp
        bne de0
        jmp aex

; facc (chainload.take): a file block. Its sector predicted (pos: index i, j = jb + i); the link d0, d1 set
; aside (l0/l1, never stored: at its place it would be the previous block's last two bytes); only the file's
; last block goes at N - 1, and only as the walk's anchor (header-proven), none past it; a
; rescued block only when its link agrees with the prediction; block 0 checked whole before its load address
; is believed. Then the bytes go to their place as they are decoded (24 cycles a byte), the last block's up
; to its d1; own[i] is $FF while they are written and s once the XOR holds.
arj1:   jmp arj
facc:
.ifdef RSCT
        lda trk                 ; a test's fault on track RSCT: every other record marked rescued (srv5's
        cmp #RSCT               ; late block, which VICE never sends), and once, sector MISS labelled MISSL
        bne fai                 ; (the drive's window off)
        lda #1
        sta rsf
        lda s
        cmp #MISS
        bne fat
        lda mso
        bne fat
        inc mso
        lda #MISSL
        sta s
        bne fai
fat:    lda rtg
        eor #1
        sta rtg
        sta rsf
fai:
.endif
.ifdef BADT
        lda trk                 ; the fallback's test: one sector never accepted
        cmp #BADT
        bne fa0
        lda s
        cmp #BADS
        beq arj1
fa0:
.endif
        ldx s
        cpx nsc
        bcs arj1
        lda pos,x
        cmp #$ff
        beq arj1
        sta ii
        clc
        adc jb
        bcs arj2
        sta k
        ldy #2
        cmp #0
        bne fa1
        ldy #4
fa1:    sty off
        ldy #0
        sty xs
fa2:    ldx BLK,y               ; the link (and block 0's load address): decoded in place
        lda U2,x
        sta BLK,y
        eor xs
        sta xs
        iny
        cpy off
        bne fa2
        ldx k                   ; the overrun guard: k < N - 1 with a link, or N - 1, the end
        inx
        cpx nn
        beq fal
        bcs arj2                ; past N - 1
        lda BLK
        beq arj2                ; an end before N - 1
.ifdef BST
        bne fa8                 ; always: no rescued block
.else
        ldx rsf
        beq fa8
        cmp trk                 ; a rescued block: inside a track, its link the sector predicted next
        beq fa3i
        ldx s                   ; or its link leaves the track: only the track's last predicted sector, whose block
        cpx psx                 ; before it (walk) must name it; the rest is walk's chain check
        bne arj2
        beq fa8
fa3i:   ldx BLK + 1
        cpx nsc
        bcs arj2
        ldy ii
        iny
        tya
        cmp pos,x
        beq fa8
.endif
arj2:   jmp arj
fal:    lda BLK                 ; N - 1: not the end, or a rescued one (the walk could not tell a wrong
        .ifndef BST
        ora rsf                 ; file's end from ours): not it
        .endif
        bne arj2
        lda k
        beq fa8                 ; block 0 (an end too): asked alone, by the directory
        ldx ii                  ; else into UT1's page, whatever file it is of (an unproven one's d1 may be past
        lda #$ff                ; ours): stcp copies it once the walk has come to it; ust drops it
        sta own,x
        inx
        stx stf
        ldy #0
        lda #>UT1
        jmp fb1b
fa8:    lda k
        beq fb0
        cmp jmx
        bcs arj2                ; past the resident part
        jmp fb1
fb0:    ldy #4                  ; block 0: the whole XOR first, then the load address
        lda xs
fa9:    ldx BLK,y
        eor U2,x
        iny
        bne fa9
        xck arj2
.ifdef HOOK
        lda hsa                 ; SA 0: the caller's address ($C3/$C4) replaces the file's, as the ROM's ILOAD
        bne lf1
        lda $c3
        sta BLK + 2
        lda $c4
        sta BLK + 3
lf1:
.endif
        lda BLK + 3
        cmp #$04
        bcc fbad                ; below $0400: the KERNAL's tables, the stack, zero page
        lda BLK + 2
        clc
        adc #<252
        tax
        lda BLK + 3
        adc #0
        cmp #>LIMIT
        bcs fbad                ; block 0 must fit below the resident part
        lda BLK + 2
        sta ldl
        sec
        sbc #4
        sta lm4l
        lda BLK + 3
        sta ldh
        sbc #0
        sta lm4h
        lda #<(LIMIT + 2)       ; jmx: blocks j < jmx fit whole (LOAD - 2 + 254 (j + 1) <= LIMIT)
        sec
        sbc ldl
        sta w0
        lda #>(LIMIT + 2)
        sbc ldh
        sta w1
        ldx #0
fa10:   lda w0
        sec
        sbc #254
        sta w0
        lda w1
        sbc #0
        sta w1
        bcc fa11
        inx
        bne fa10
fa11:   stx jmx
        inc ldk
        bne fb1
fbad:   lda #1
        sta lbad
arjc:   jmp arj
fb1:    ldx ii
        lda #$ff
        sta own,x
        lda k
.ifdef BST
        jbm
.else
        jsr jbase
.endif
        ldy w0                  ; (A w1)
fb1b:   sty ad1 + 1
        sty ad2 + 1
        sta ad1 + 2
        sta ad2 + 2
        ldy off
        lda BLK
        beq fb3
fb2:    ldx BLK,y               ; 24 cycles a byte
        lda U2,x
ad1:    sta $ffff,y
        eor xs
        sta xs
        iny
        bne fb2
        beq fb6
fb3:    ldx BLK + 1             ; the last block: up to d1
        inx
        stx dsv
        beq fb4                 ; d1 255: all of it
        cpx off
        bcc fb5
        beq fb5
fb4:    ldx BLK,y
        lda U2,x
ad2:    sta $ffff,y
        eor xs
        sta xs
        iny
        cpy dsv
        bne fb4
        tya
        beq fb6
fb5:    ldx BLK,y               ; the rest only counts in the XOR
        lda U2,x
        eor xs
        sta xs
        iny
        bne fb5
fb6:    lda xs
.ifdef BST
        eor ckw
        ora nmf
.else
        cmp ckw
.endif
        beq fb6a
        jmp arj
fb6a:   ldx s
        lda BLK
        sta l0,x
        lda BLK + 1
        sta l1,x
        txa
        ldx ii
        sta own,x
        inc nplc
.ifndef BST
        lda rsf
        beq fb7
        inc nres
.endif
fb7:    jmp aex

.endif

; quit: the HOOK's QUIT is a LOAD of quit5.s (qframe: to KR_PAGE, the jump there): the DOS's reset without
; its self-test where the drive's ROM is a stock one (quit5's guard), else the stock reset (fast2.md, lane
; G). LD's is srv5's op 0 (qframe), the stock reset: quit5's 146 bytes would cost LD a page of file room.
.ifdef H81
quit:   ldy #0                  ; srv81's op 0, trk 1 (back to the DOS by RTS): its check
        tya
        jsr mc4
        lda #1
        sta cmdb + 1
        jsr mc5
        lda #0
        sta nblk
        jmp prd
.else
quit:   jsr ust
        ldx #CMDN - 1
qu1:    lda qframe,x
        sta cmdb,x
        dex
        bpl qu1
        lda #0
        sta nblk
.ifdef HOOK
        lda #<qstub
        sta ldp
        lda #>qstub
        sta ldp + 1
        lda #<(qend - qstub)
        sta nld
        jmp pld
.else
        jmp prd
.endif
.endif

.ifndef HOOK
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
.endif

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

.ifndef HOOK
; fback: the fallback, A the reason: QUIT if a session ran, the KERNAL back, then LOAD"NAME",8,1 by the ROM
; from the cassette buffer (tramp): the file may be loaded over the resident part (too big for the fast path)
fback:  sta rst
        lda sesf
        beq fb8
        jsr quit
fb8:    jsr rest
        jsr dwait
        bcs fb9                 ; no DOS: the KERNAL's handshake would wait for ever, so no LOAD
        ldx #0
fbt:    lda tsrc,x
        sta tramp,x
        inx
        cpx #TRN
        bne fbt
        lda s01
        sta ts01
        jmp tramp
fb9:    lda #0                  ; NEW (LD's stub at $0801 is gone), ?DEVICE NOT PRESENT; rst says why
        sta $0801
        sta $0802
        lda #<$0803
        ldx #>$0803
        jsr ptrs
        jmp dnp

; tramp: at $033C (the cassette buffer: the KERNAL's disk LOAD does not use it). LOAD"NAME",8,1; on an error
; NEW and BASIC's error for it (?FILE NOT FOUND); else BASIC's end pointers, BASIC back, and RUN if a program landed at $0801 ($0801/2 were
; zeroed), else READY
tsrc:
        .org $033c
tramp:  lda #0
        sta $0801
        sta $0802
        lda #1
        ldx #8
        ldy #1
        jsr SETLFS
        lda #NAMEN
        ldx #<tnm
        ldy #>tnm
        jsr SETNAM
        lda #0
        jsr LOAD
        bcc tr1
        sta tec + 1             ; BASIC's LOAD error, as its LOAD reports it (0: BREAK)
        lda #0
        sta $0801
        sta $0802
        ldx #<$0803
        ldy #>$0803
tr1:    stx $2d
        stx $ae
        sty $2e
        sty $af
ts0:    lda #$37
ts01    = ts0 + 1
        sta $01
        lda $0801
        ora $0802
        beq tr2
        jsr $a659               ; CLR and the text pointer to the start
        jmp $a7ae               ; NEWSTT: RUN
tr2:    jsr $a67a               ; the stack reset
tec:    ldx #$80                ; $80: READY; else the error's number
        bne tr3
        ldx #$1e
tr3:    jmp ($0300)             ; IERROR: ?FILE NOT FOUND  ERROR (4), ... and READY
tnm:    .include "ldname.inc"
trend:
TRN     = trend - tramp
        .org tsrc + TRN
.assert trend <= $03fc, error, "ld: tramp runs into $03FC"

; kload: the KERNAL's LOAD"NAME",8,1; carry set on an error, else X/Y the end (BENCH)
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
name:   .include "ldname.inc"
.endif

; snap: the 32-bit cycle count (CIA 2's timers, t0go) into tms + X (X 0, 4, 8, 12, 16), little-endian, counting
; down from $FFFFFFFF; stopped while it is read, a few cycles lost a snap
.if .defined(HOOK) .and (.not .defined(BENCH))
snap:   rts                     ; the product hook leaves CIA 2's timers alone
.else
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
.endif

.ifdef BENCH
.ifndef HOOK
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
.endif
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
LOGMAX  = 28
.ifndef HOOK
log     = $0334                 ; the cassette buffer up to $03F7: the file loads at $0400 or above
.endif
bst:    .byte 0
bgo:    .byte 0
kend:   .word 0
lerr:   .byte 0
logn:   .byte 0
.endif

; the results (the test reads them by label)
rst:    .byte 0                 ; 0 fast; else the fallback's reason (1 KERNAL/ID, 2 boot, 3 session, 4 a track,
                                ; 5 the DOS, 6 the directory, 7 the load address or size, 8 the chain,
                                ; 9 RUN/STOP and 10 the ID (HOOK), 11 another device on the bus)
rg15:   .byte 0
frm:    .word 0
tms:    .res 20                 ; tb, tr, tq, tk (BENCH), td
.if .defined(HOOK) .and .defined(BENCH)
        .res 4                  ; ti: the hook's I0 answered
.endif
ncmd:   .byte 0
nacc:   .byte 0                 ; blocks the walk accepted
nplc:   .byte 0                 ; blocks placed (a block asked again counts again)
nrej:   .byte 0
mps:    .byte 0
nres:   .byte 0
.ifdef RSCT
mso:    .byte 0
rtg:    .byte 0
.endif
sesf:   .byte 0
s01:    .byte 0
sdd00:  .byte 0
sdd02:  .byte 0
hid:    .res 6
idx:    .byte 0
.ifdef HOOK
idk:    .byte 0                 ; 0 the ID not known yet, 1 known (idx), $80 18/0's not the headers'
dhk:    .res 19                 ; the directory's header checksums (hdir, idck)
.endif
trk:    .byte 0
wcnt:   .byte 0
tries:  .byte 0
.ifdef H81
f81:    .byte 0                 ; acc81: 1 the first block is in
b81:    .byte 0                 ; 0, or the reason (7, 8) of the first bad block
fhk:    .byte 0                 ; the $FF record's status
lst81:  .byte 0                 ; the last block (link track 0) came
st81:   .byte 0                 ; the block's first and last+1 byte
e81:    .byte 0
k8s:    .byte 0
k8n:    .byte 0
.endif
smap:   .res 21
lsec:   .byte 0
lhk:    .byte 0
lnew:   .byte 0
rsf:    .byte 0
s:      .byte 0
k:      .byte 0
off:    .byte 0
mode:   .byte 0                 ; $80 the directory, 0 the file
ftk:    .byte 0                 ; the directory's match: first T/S
fsc:    .byte 0
nn:     .byte 0                 ; the directory's block count (255: 255 or more)
an:     .byte 0                 ; the anchor: the chain's next sector on trk, its index jj
jj:     .byte 0
jb:     .byte 0                 ; the index of trk's first block
nsc:    .byte 0                 ; trk's sectors
kw:     .byte 0                 ; the DOS's wrap rule (dnx)
kil:    .byte 0                 ; the interleave, kkn: learnt
kkn:    .byte 0
ldk:    .byte 0                 ; the load address known (block 0 checked)
ldl:    .byte 0
ldh:    .byte 0
lm4l:   .byte 0                 ; LOAD - 4
lm4h:   .byte 0
jmx:    .byte 0                 ; blocks that fit below RBASE
lbad:   .byte 0
eb:     .byte 0
el:     .byte 0
fend:   .word 0
ncm:    .byte 0                 ; commands on trk since the walk last moved
kv:     .byte 0
dsv:    .byte 0
mcnt:   .byte 0
stf:    .byte 0                 ; block N - 1 in the stash: its index on the track + 1
pstf:   .byte 0                 ; bit 7: the next command asks for the pre-step
pix:    .byte 0
psx:    .byte 0
ii:     .byte 0
lkt:    .byte 0
lks:    .byte 0
dcs:    .byte 0
dcnt:   .byte 0
pos:    .res 21
own:    .res 21
us:     .res 21
tu:     .res 21
.ifdef HOOK
l0      = UT4 + $100            ; read only where a block of this LOAD wrote them: not in the resident part
l1      = l0 + 21
.assert l1 + 21 <= REC, error, "ld: l0, l1 into the records"
.else
l0:     .res 21
l1:     .res 21
.endif
        .include "ldres.inc"    ; ldtool.py: perm, qframe and qstub (QUIT: quit5.s), pat (the name, $A0 padded)
.ifdef HOOK
        .include "hookres.s"
.else
; run: A/X the end; BASIC's pointers as LOAD sets them, BASIC back in, RUN if a program landed at $0801
; (zeroed before the read), else READY. Last, above $C000: the store to $01 puts BASIC's ROM back over
; RBASE..$BFFF
run:    jsr ptrs
        lda s01
        sta $01
        lda $0801
        ora $0802
        beq rn1
        jsr $a659               ; CLR and the text pointer to the start
        jmp $a7ae               ; NEWSTT: RUN
rn1:    jmp ($a002)
ptrs:   sta $2d                 ; BASIC's end pointers as LOAD sets them, A/X the end
        sta $ae
        stx $2e
        stx $af
        rts
dnp:    lda s01                 ; the drive does not answer: ?DEVICE NOT PRESENT  ERROR and READY
        sta $01
        jsr $a67a
        ldx #5
        jmp ($0300)
.endif
rend:
.assert ip = src, error, "ld: h4's ip"
.ifndef HOOK
.assert run >= $c000, error, "ld: run under BASIC's ROM"
.endif
.ifndef SIZE                    ; ldtool's first pass, for the size
.assert rend <= UT1, error, "ld: the resident part runs into UT1"
.assert (RBASE & $ff) = 0 .and RBASE + ((rend - RBASE + 255) & $ff00) <= UT1, error, "ld: relocation's pages"
.endif
