; h4: the C64 lab host for srv4 (fast2.md path step 4). Lab only: each entry takes the machine, does
; one thing, sets done and ends at jmp *; the test pokes the inputs and points the PC at the next.
;   pboot: hsup (boot.s holds DATA), then pstr.
;   pstr:  stream cnt bytes from ip to boot.s: one bit a CLK edge, DATA held = 1, LSB first, 33 + 5 PBD
;          cycles a bit (boot.s reads DATA within 29 of the edge and needs about 75 at a byte's end;
;          a byte's end adds about 40 here).
;          Ends with CLK released (8 edges a byte) and DATA released. A JSR record must be the last.
;   pss:   session start: 4 ms released, CLK held, DATA held within 10 ms, CLK released, DATA released.
;   prd:   a session start, the command at cmdb (26 bytes), then nblk records (0: none, QUIT) as rxs3 receives them,
;          stopping after a record with sector 103 (the $FF record): block k into page DEST + k, 5
;          bytes at REC + 5k (sector, checksum, timer A high, timer B low, header checksum); n the
;          records received.
;   pex:   a session start, the exit signal: CLK and DATA held 50 ms.
;   pld:   a session start, a LOAD command at cmdb, nld bytes (0: 256) from ldp; nblk records after it as prd
;          (srv5's write: the LOAD jumps to the writer, which reads the sector back).
; res: 0 done; 1 no up / no DATA held / no ready in about 7 s; 2 DATA not released; 3 (HW) a KERNAL call.
; -D HW: a PRG with a BASIC stub for the real machine (hw4.py): a dispatcher (disp) instead of jmp *, and
; pscr, a KERNAL script interpreter for the DOS side (patterns, mute81, the boot's M-W and M-E).
; LDR (ld.s, the standalone loader, includes this file): no .org and no stub (ld.s places us), each entry
; ends in rts (jsr it), UT1..UT4, REC and DEST may be set first. BHOOK (KRS only): no in-place U2 pass;
; the block stays raw in its page (d0..d255 at 0..255, d255 raw too) and jsr BHOOK runs after each record
; is stored (n not yet counted, A free; it returns A = secw).
.include "rxtab.inc"
.include "wait.inc"
.ifndef PBD
PBD = 18                        ; pstr's delay: about 124 cycles a bit
.endif
.ifndef UP1
UP1 = 16
.endif
.ifndef UP2
UP2 = 18
.endif
.ifndef UP3
UP3 = 18
.endif
.ifndef UP4
UP4 = 24
.endif
.ifndef UT1
UT1 = $c400                     ; sn's tables (W2): not under the patterns (hw4.py) or REC
UT2 = $c500
UT3 = $c600
UT4 = $c700
.endif
PORT = $dd00
DDRA = $dd02
REL  = $3f
ASR  = $37
.ifndef DEST
DEST = $20
.endif
.ifndef REC
REC  = $1800
.endif
ip   = $fb
CMDN = 26
FFSEC = 103                     ; rd_unperm($FF)

; one pair after the first: X the next flip, 15 cycles from the last flip to the read, 19 to the next
.macro pair fl
        lsr
        lsr
        ldx #fl
        nop
        nop
        eor PORT - fl, x
        stx DDRA
.endmacro
; the last read of a byte, 15 after its flip; X the next flip (ASR)
.macro last
        lsr
        lsr
        ldx #ASR
        nop
        nop
        eor PORT - ASR, x
.endmacro

.ifdef HW
SETLFS = $ffba
SETNAM = $ffbd
OPEN   = $ffc0
CLOSE  = $ffc3
CHKIN  = $ffc6
CHKOUT = $ffc9
CLRCHN = $ffcc
CHRIN  = $ffcf
CHROUT = $ffd2
LOAD   = $ffd5
STATUS = $90
ERR    = $c000                  ; pscr's error digits, two a step 4
        .org $0801              ; hw4.py: run_prg, RUN, SYS 2061 (hwst); from $0900 on as the lab build
        .word nl, 10
        .byte $9e, "2061", 0
nl:     .word 0
hwst:   lda PORT
        and #$07
        sta base                ; dn's lines-released value before any entry ran
        jmp disp
.assert hwst = 2061, error, "h4: the SYS address"
        .res $0900 - *
.elseif .not .defined(LDR)
        .org $0900
.endif
start:
setup:  sei
        lda PORT
        and #$07
        sta base
        sta PORT                ; every line released
        lda #REL
        sta DDRA
        lda #0
        sta res
        rts
okd:    lda #0
        .byte $2c
e2:     lda #2
        .byte $2c
e1:     lda #1
ers:    sta res
dn:     lda base
        sta PORT
        lda #REL
        sta DDRA
        inc done
.ifdef HW
        jmp disp
.elseif .defined(LDR)
        rts
.else
        jmp *
.endif

pboot:  jsr setup
        jsr hsup
        bcs e1
        bcc ps0
pstr:   jsr setup
ps0:    lda #0
        sta lvl
sb:     ldy #0
        lda (ip),y
        sta cur
        ldx #8
bt:     lda lvl
        eor #$10
        sta lvl
        lsr cur
        bcc b0
        ora #$20
b0:     ora base
        sta PORT                ; the edge, with the bit on DATA
        ldy #PBD
bd:     dey
        bne bd
        dex
        bne bt
        inc ip
        bne b1
        inc ip+1
b1:     lda cnt
        bne b2
        dec cnt+1
b2:     dec cnt
        lda cnt
        ora cnt+1
        bne sb
        jmp okd

; urel: U2 = U relocated by iob (rxs3), for the receive
urel:
.if .defined(BST)               ; the burst: every read with ATN released
        lda base
        lsr
        lsr
        eor base
        lsr
        lsr
        eor base
.elseif .not .defined(KRS)
        lda base
        ora #$08                ; the reads after an assert see ATN's pin as 1
        lsr
        lsr
        eor base
.else
        lda base                ; reads after F1, F2, F3, F4: released, asserted (ATN's pin 1), ...
        and #$3f
        sta iob
        ora #$08
        sta ja
        lda iob
        lsr
        lsr
        eor ja
        lsr
        lsr
        eor iob
        lsr
        lsr
        eor ja
.endif
        sta iob
.ifdef RAW
.ifndef BST
.ifndef KRS
.error "RAW needs KRS: kx sits in KRS's receive loop"
.endif
        asl
        asl
        sta kx + 1
.endif
.endif
        ldx #0
ur:     txa
        eor iob
        tay
.if .defined(RAW) .and .defined(BST)
        txa                     ; the drive sent the plain byte (srv81's burst): the wire word less iob
.else
        lda U,x
.endif
        sta U2,y
        inx
        bne ur
        rts
; scmd: the preamble and the command at cmdb; sn: sn_n bytes (0: 256) from (ip) on the same flips (fl
; carries the next flip's sense). Two bits a flip, (DATA, CLK) from bit 7 down, 90 or more cycles apart.
scmd:   lda #ASR
        sta DDRA                ; the preamble
        ldy #30
pa:     dey
        bne pa
        lda #REL
        sta DDRA
        ldy #18
pb:     dey
        bne pb
        sta fl                  ; REL: the next flip is an assert
        lda #<cmdb
        sta ip
        lda #>cmdb
        sta ip+1
        lda #CMDN
        sta sn_n
.ifdef W2
; sn (W2, fast2.md): a byte is 4 ATN flips (assert, release, assert, release); one DDRA store sets ATN and
; the pair on CLK and DATA (PRA bits 3-5 are 0: an output bit releases its line, an input asserts it). UT1..UT4
; hold each byte's four values (test_gcr_write's up_tables); the gaps are UP1..UP4 plus 8, 8, 8 and 17. The
; drive reads a pair 14 or more after its edge and is clocked by the edges: a stretched gap only slows it.
sn:     ldy #0
cb:     lda (ip),y
        tax
        lda UT1,x
        sta DDRA                ; F1: ATN asserted
        wait UP1
        lda UT2,x
        sta DDRA                ; F2: released
        wait UP2
        lda UT3,x
        sta DDRA                ; F3
        wait UP3
        lda UT4,x
        sta DDRA                ; F4
        wait UP4 - 7            ; iny, cpy, bne, lda (ip),y, tax: 7 more than fsend's tail
        iny
        cpy sn_n
        bne cb
        lda #REL                ; CLK and DATA released, ATN stays released
        sta DDRA
        rts
.else
sn:     ldy #0
cb:     lda (ip),y
        sta cur
        lda #4
        sta c4
cf:     lda #0
        asl cur                 ; DATA: b7, b5, b3, b1
        bcc f0
        ora #$20
f0:     asl cur                 ; CLK: b6, b4, b2, b0
        bcc f1
        ora #$10
f1:     ora base
        sta PORT
        lda fl
        eor #REL ^ ASR
        sta fl
        sta DDRA                ; the flip
        ldx #18                 ; 90 or more to the next
fd:     dex
        bne fd
        dec c4
        bne cf
        iny
        cpy sn_n
        bne cb
        lda base
        sta PORT                ; lines released
        rts
.endif
; pld: a LOAD (op even, not 0, in cmdb: trk/trkp the drive address, nwant the count, want the jump):
; the command, the drive's ready (CLK released, DATA held; DATA released is the $FF record of a bad
; frame: res 2), nld bytes (0: 256) from ldp; then, nblk not 0, nblk records as prd (a write's verify).
pld:    jsr setup
        jsr sst
        jsr urel
        jsr scmd
        ldy #40                 ; 200 cycles: the drive's busy comes about 74 after the last flip
lw:     dey
        bne lw
        ldx #0
        lda #12
        sta wn
lr:     bit PORT                ; CLK released (the drive past its check)
        bvs lr1
        dex
        bne lr
        dey
        bne lr
        dec wn
        bne lr
        jmp e1
lr1:    bit PORT
        bpl lr2                 ; DATA held: ready for the data
        jmp e2
lr2:    lda ldp
        sta ip
        lda ldp+1
        sta ip+1
        lda nld
        sta sn_n
        lda #$ff
        sta $dc04
        sta $dc05
cra1:   lda #$11                ; the CIA 1 CRA values (cra1-cra4): the hook patches bit 7, the TOD clock's
        sta $dc0e               ; 50/60 Hz setting, into them. Timer A from $FFFF: sn's cycles into upt
        jsr sn
cra2:   lda #0
        sta $dc0e
        lda $dc04
        sta upt
        lda $dc05
        sta upt+1
        lda nblk
        bne lr3
        jmp okd
lr3:    jmp rtail

pss:    jsr setup
        jsr sst
        jmp okd
; sst: the session start; srv4 takes it in `out` and in `idle`, and its idle ends the session after about
; 1.5 s, so every command and the exit open with one. Errors drop the return address and leave by e1/e2.
sst:    ldx #4
        jsr dms                 ; quiet: srv4 counts 64 polls (about 2 ms)
        lda base
        ora #$10
        sta PORT                ; CLK held
        ldx #0
        ldy #8
s1:     bit PORT
        bpl s2                  ; DATA held
        dex
        bne s1
        dey
        bne s1
        pla                     ; sst's return address: a failure leaves by e1/e2, not rts
        pla
        jmp e1
s2:     lda base
        sta PORT                ; CLK released
        ldx #0
        ldy #8
s3:     bit PORT
        bmi s4                  ; DATA released: in the session
        dex
        bne s3
        dey
        bne s3
        pla
        pla
        jmp e2
s4:     rts

pex:    jsr setup
        jsr sst
        lda base
        ora #$30
        sta PORT                ; CLK and DATA held
        ldx #50
        jsr dms
        jmp okd

dms:    ldy #198                ; X ms (about 5 x 198 + 8 cycles each)
dm1:    dey
        bne dm1
        dex
        bne dms
        rts

prd:    jsr setup
        jsr sst
        jsr urel
        jsr scmd
rtail:
.ifdef BST                      ; the stack page aside (the burst's buffer), in the 200 cycles below and the drive's seek
        tsx
        stx bsp
        ldx #0
pw:     lda $0100,x
        sta BUFP,x
        inx
        bne pw
.ifdef NMIT                     ; the test's: an NMI every 65,536 cycles (the driver's clock, CIA 2's timer A)
        bit $dd0d               ; in every other command: a retry that beat with it would never end
        lda ncmd
        lsr
        lda #$01
        ror
        ora #$01
        sta $dd0d
.endif
.else
        ldy #40                 ; 200 before the ready poll: busy comes about 74 after the last flip
pw:     dey
        bne pw
.endif
        lda #$ff
        sta $dc04
        sta $dc05
        sta $dc06
        sta $dc07
cra3:   lda #$11
        sta $dc0e
        lda #$51
        sta $dc0f
        lda #0
        sta n
        lda #DEST
        sta pg
        lda nblk
        bne blk0
        jmp okd
blk0:   jmp blk
.ifndef KRS
        .res (256 - (* & 255)) & 255     ; page-align by address (see U)
blk:    lda pg
        sta sa+2
        sta se+2
        sta sf+2
        lda #12
        sta wn
        ldx #0
        ldy #0
wr:     bit PORT                ; ready: CLK released (about 7 s at most)
        bvs go
        dex
        bne wr
        dey
        bne wr
        dec wn
        bne wr
        jmp e1
go:     ldx #ASR
        stx DDRA                ; the sector: F0
        ldx #REL
        ldy #15                 ; the wake (sil.s): read the first flip after quiet 85 on
dly:    dey
        bne dly
        nop
        lda PORT - REL, x       ;                                   85
        stx DDRA
        pair ASR
        pair REL
        last
        wait 5                  ; 24 into d254 (the drive's dey, bne, pla, tax, ora: 13)
        stx DDRA                ; d254: F0
        tax
        lda U2,x
        sta secw
        ldx #REL
        lda PORT - REL, x       ;                                   17
        stx DDRA
        pair ASR
        pair REL
        last
        ldy #254
        wait 3                  ; 24 into d253
lp:     stx DDRA                ; d253 .. d0: F0
        tax
        lda U2,x
sa:     sta a:$0000,y           ; the previous byte (d254 .. d1) at buf + y
        ldx #REL
        lda PORT - REL, x       ;                                   18
        stx DDRA                ;                                   22
        pair ASR
        pair REL
        last
        dey
        bne lp                  ; 24 into the next F0 (the drive's 13)
lpe:    wait 22                 ; 45 into d255 (the drive's dey, bne, tsx, bpl, lda, sta, lda, sta, ldy, bne, pla, tax, ora: 35)
        stx DDRA                ; d255: F0
        tax
        lda U2,x
se:     sta a:$0000             ; d0
        ldx #REL
        lda PORT - REL, x
        stx DDRA
        pair ASR
        pair REL
        last
        wait 5                  ; 24 into the checksum (the drive's 13)
        stx DDRA                ; the checksum: F0
        tax
        lda U2,x
sf:     sta a:$00ff             ; d255
        ldx #REL
        lda PORT - REL, x
        stx DDRA
        pair ASR
        pair REL
        last
        wait 5                  ; 24 into the header checksum (the drive's 13)
        stx DDRA                ; hk: F0
        tax
        lda U2,x
        sta ckw                 ; absolute, as sf: the same read timing
        ldx #REL
        lda PORT - REL, x
        stx DDRA
        pair ASR
        pair REL
        last
        wait 4                  ; 23 into the ack (the drive's dey, bne, tsx, bpl, lda: 11)
        stx DDRA                ; the ack: the drive goes busy
        tax
        lda U2,x
        sta hkw
        lda #REL                ; 16 after the ack
        sta DDRA
        lda n
        asl
        asl
        adc n                   ; (carry clear: n < 64)
        tax
t1:     lda $dc06
        ldy $dc05
        cmp $dc06
        bne t1
        sta REC+3,x
        lda hkw
        sta REC+4,x
        tya
        sta REC+2,x
        lda ckw
        sta REC+1,x
        lda secw
        sta REC,x
        inc pg
        inc n
        cmp #FFSEC
        beq fin
        lda n
        cmp nblk
        beq fin
        jmp blk
fin:
cra4:   lda #0
        sta $dc0e
        lda #0
        sta $dc0f
        jmp okd
.assert >lp = >lpe, error, "h4: the loop branch crosses a page"
.assert >go = >dly, error, "h4: the wake's branch crosses a page"
.elseif .not .defined(BST)
; srv5's Krill-shaped send (KRS): F0 an assert that only wakes, then per byte F1 released, F2 asserted, F3
; released, F4 asserted; each read RG after its flip. The loop stores the assembled byte
; raw (k at the page's 255 - k: the sector at 255, d254 .. d0 at 254 .. 0) and the U2 pass runs after
; the ack, while the drive reads the next sector. 4 RG + 16 cycles a byte.
.ifndef RG
RG = 14
.endif
.assert RG = 14 .or RG = 15, error, "h4: RG is 14 (PAL) or 15 (NTSC)"
.ifndef WSW
WSW = 4                         ; pass 1 end: F1 to F2 is 58 + WSW (the drive switch needs about 53)
.endif
blk:
        lda pg
.if .not (.defined(RAW) .or .defined(BHOOK))
        sta pp + 2
        sta pps + 2
.endif
        sta x0 + 2
        sta x1 + 2
        sta d5 + 2
        sta lp + 2
        lda #0
        sta lp + 1
        sta ps
        lda #12
        sta wn
        ldx #0
        ldy #0
wr:     bit PORT                ; ready: CLK released (about 7 s at most)
        bvs tg
        dex
        bne wr
        dey
        bne wr
        dec wn
        bne wr
        jmp e1
tg:
.ifdef TGO                      ; lab: the time the drive was seen ready, 2 bytes a block at TGR (F0 ~40 later)
TGR = $1700
        lda $dc06
        ldy $dc05
        cmp $dc06
        bne tg
        pha
        lda n
        asl
        tax
        pla
        sta TGR,x
        tya
        sta TGR+1,x
.endif
.ifdef SLOW                     ; lab: a late host, about 5 * SLOW cycles before the wake (srv5's rescue)
        ldx #>SLOW + 1
        ldy #<SLOW
sl1:    dey
        bne sl1
        dex
        bne sl1
.endif
go:     ldx #ASR
        stx DDRA                ; F0: wakes the drive (it answers ATNA)
        ldy #17
dly:    dey
        bne dly                 ; the wake: F1 88 or more after F0 (sil.s)
        ldx #REL                ; Y 0: 256 bytes
        sec                     ; (C: more to come)
        jmp en
        .res (256 - (* & 255)) & 255
; four gaps of RG + 4 cycles: 72 a byte at RG 14 (PAL), 76 at 15 (NTSC, where each read is an abs,x that
; crosses a page: 5 cycles, its dummy read at $DC00, CIA 1's port A). The count rides in C: dey, cpy #1
; sit in r4's gap, and eor, stx keep C.
.macro  rdp op, xv
.if RG = 14
        op PORT
.else
        .assert <(PORT - xv) + xv > $ff, error, "h4: rdp must cross a page"
        op PORT - xv,x
.endif
.endmacro
lp:     sta a:$0000,y           ; the previous byte, raw
        ldx #ASR
rg1:    rdp lda, ASR            ; r1: b1, b3
        stx DDRA                ; F2
        lsr
        lsr
        ldx #REL
        wait 4
rg2:    rdp eor, REL            ; r2: b0, b2
        stx DDRA                ; F3
        lsr
        lsr
        ldx #ASR
.ifdef RAW
kx:     eor #0                  ; iob << 2 (urel): the two lsr below put it in bits 0-5, the byte comes out clean
        wait 2
.else
        wait 4
.endif
rg3:    rdp eor, ASR            ; r3: b5, b4
        stx DDRA                ; F4
        lsr
        lsr
        ldx #REL
        dey
        cpy #1                  ; C: Y not 0
rg4:    rdp eor, REL            ; r4: b7, b6
en:     stx DDRA                ; F1
        bcs lp
        ldx ps                  ; pass 1 or 2?
        bne x2
x0:     sta a:$0000             ; d0
x1:     ldy a:$00ff
        sty secw                ; the sector, raw
        ldy #<hr
        sty lp + 1
        ldy #>hr
        sty lp + 2
        inc ps
        ldy #3                  ; pass 2: d255, ck, hk at hr + 2 .. 0 (the first store, d0 again, at hr + 3)
        wait WSW
        jmp lp
x2:     sta hr                  ; hk; F1 was the ack: the drive goes busy
t1:     lda $dc06
        ldy $dc05
        cmp $dc06
        bne t1
        sta tah
        sty tbl
.ifdef RAW                      ; the drive sent the bytes U-encoded (srv81's tables) and kx took iob out
        lda hr + 2
d5:     sta a:$00ff             ; d255
        lda hr + 1
        sta ckw
        lda hr
        sta hkw
.else
.ifdef BHOOK                    ; the block stays raw: the hook decodes it
        lda hr + 2
d5:     sta a:$00ff             ; d255, raw
.else
        ldy #0
pp:     ldx a:$0000,y
        lda U2,x
pps:    sta a:$0000,y
        iny
        bne pp
        ldx hr + 2
        lda U2,x
d5:     sta a:$00ff             ; d255
.endif
        ldx hr + 1
        lda U2,x
        sta ckw
        ldx hr
        lda U2,x
        sta hkw
        ldx secw
        lda U2,x
        sta secw
.endif
.ifdef LONGN                    ; a long stream (the 1581's): the headers' window is 16 records, acc81 reads none
        lda n
        and #15
        sta xs
        asl
        asl
        adc xs
.else
        lda n
        asl
        asl
        adc n                   ; (carry clear: n < 64)
.endif
        tax
        lda tah
        sta REC+3,x
        lda hkw
        sta REC+4,x
        lda tbl
        sta REC+2,x
        lda ckw
        sta REC+1,x
        lda secw
        sta REC,x
.ifdef BHOOK
        jsr BHOOK
.endif
        inc pg
        inc n
        cmp #FFSEC
        beq fin
        lda n
        cmp nblk
        beq fin
        jmp blk
fin:
cra4:   lda #0
        sta $dc0e
        lda #0
        sta $dc0f
        jmp okd
.assert >lp = >en, error, "h4: the loop branch crosses a page"
.assert >go = >dly, error, "h4: the wake's branch crosses a page"
.else
; BST (the hook): srv5 RES's burst. The stack page is the block's buffer, d0 at $0100, raw (rtail has it aside
; at BUFP, fin puts it back: no JSR in between, and BHOOK is a JMP that comes back by JMP bret, A secw). Per pass
; the ATN edges srv5 times itself by (T0, +10, +18, +26), the first read at T0 + 43 (6 us into its 8), then
; 131 cycles four bytes (PAL; 136 NTSC), against the drive's 133 us: the reads marked +1 are abs,x across a page,
; rg1-rg5 the ones the NTSC patch adds. Screen and sprites off, IRQs off: nothing steals a cycle.
.ifndef RG
RG = 14
.endif
.macro rdx op
        op PORT - 1,x           ; X 1: 5 cycles (its dummy read at $DC00)
.endmacro
.macro rgp op
.if RG = 14
        op PORT
.else
        op PORT - 1,x
.endif
.endmacro
.macro sh2
        lsr
        lsr
.endmacro
blk:    ldx #$ff
        txs
        inx
        stx nmf                 ; an NMI from here on spoils the block
        lda #2
        sta ps
        lda #12
        sta wn
        ldy #0
wr:     bit PORT                ; ready: CLK released (about 7 s at most)
        bvs tg
        dex
        bne wr
        dey
        bne wr
        dec wn
        bne wr
        jmp bto
        .res ((* & 255) > 130) * (256 - (* & 255))
tg:     ldy #32
bsy:    lda #ASR
        ldx #REL
        sta DDRA                ; T0
        nop
        nop
        nop
        stx DDRA
        nop
        nop
        sta DDRA
        nop
        nop
        stx DDRA
        ldx #1
        wait 11
bl:
rg1:    rgp lda
        sh2
        eor PORT
        sh2
        eor PORT
        sh2
rg2:    rgp eor
        pha
        rdx lda
        sh2
        eor PORT
        sh2
        eor PORT
        sh2
rg3:    rgp eor
        pha
        lda PORT
        sh2
        eor PORT
        sh2
        eor PORT
        sh2
rg4:    rgp eor
        pha
        rdx lda
        sh2
        eor PORT
        sh2
rg5:    rgp eor
        sh2
        eor PORT
        pha
        dey
        bne bl
.assert >bl = >*, error, "h4: the burst's loop crosses a page"
        ldy #32
        dec ps
        bmi bsg
        bne bw
        ldx #3                  ; the last four bytes are to land on d252-d255
bh:     lda $01fc,x
        sta hr,x
        dex
        bpl bh
        ldy #1
bw:     ldx #10                 ; 60 or more since the last read: the drive is back at its sync
bw1:    dex
        bne bw1
        jmp bsy
bsg:    ldx $01ff
        lda U2,x
        sta secw
        ldx $01fe
        lda U2,x
        sta ckw
        ldx $01fd
        lda U2,x
        sta hkw
        ldx #3
bs1:    lda hr,x
        sta $01fc,x
        dex
        bpl bs1
.ifdef BENCH
        lda n
        asl
        asl
        adc n                   ; (carry clear: n < 64)
        tax
t1:     lda $dc06
        ldy $dc05
        cmp $dc06
        bne t1
        sta REC+3,x
        tya
        sta REC+2,x
        lda hkw
        sta REC+4,x
        lda ckw
        sta REC+1,x
        lda secw
        sta REC,x
.endif
        jmp BHOOK
bret:   inc n
        cmp #FFSEC
        beq fin
        lda n
        cmp nblk
        beq fin
        jmp blk
fin:    ldy #0
        .byte $2c
bto:    ldy #1
cra4:   lda #0
        sta $dc0e
        lda #0
        sta $dc0f
.ifdef NMIT
        lda #$7f
        sta $dd0d
        lda #0
.endif
        ldx bsp                 ; first: an NMI in the copy is to push below the caller's stack
        txs
        tax
bt1:    lda BUFP,x
        sta $0100,x
        inx
        bne bt1
        tya
        jmp ers
.endif

        .include "hstart.inc"
.ifdef HW
; the hardware dispatcher (hw4.py): it writes the inputs and done 0 by DMA while we spin here (no IEC
; traffic, so a DMA halt is harmless), then hgo = 1 + the index in jt
disp:   cli
dp0:    lda hgo
        beq dp0
        ldx #0
        stx hgo
        asl
        tax
        lda jt - 2, x
        sta dj + 1
        lda jt - 1, x
        sta dj + 2
dj:     jmp $ffff
jt:     .word pboot, pstr, pss, prd, pex, pscr, pld
hgo:    .byte 0
; pscr: a KERNAL script at (ip), ops: 0 end; 1 lfn n bytes: a command on lfn (n 1-255); 2 page: 256
; bytes from page to lfn 2; 3 page: 256 bytes from lfn 2 into page; 4: lfn 15's error channel, its
; first two characters into ERR + 2k (k counts in ek); 5 lfn dev sa n name: OPEN; 6 lfn: CLOSE;
; 7 lfn n page: n bytes (1-255) from lfn into page; 8 dev page n name: LOAD (lfn 1, sa 0) to page,
; the cycles it took into tl ($FFFFFFFF less, big-endian), the end address into le.
; STATUS after each op ORed into sts; res 3 (and kerr the KERNAL's code) on a failed OPEN/CHKIN/CHKOUT.
pscr:   cli
        lda #0
        sta res
        sta sts
        sta ek
sc:     lda STATUS
        ora sts
        sta sts
        jsr gb
        asl
        tax
        lda ot, x
        sta oj + 1
        lda ot + 1, x
        sta oj + 2
oj:     jmp $ffff
ot:     .word sce, op1, op2, op3, op4, op5, op6, op7, op8
op7:    jsr gb                  ; lfn n page: n bytes from lfn into page (an M-R's answer)
        tax
        jsr CHKIN
        jsr ck
        jsr gb
        sta c4
        jsr gb
        sta o7a + 2
        lda #0
        sta o7a + 1
o7l:    jsr CHRIN
o7a:    sta $ff00
        inc o7a + 1
        dec c4
        bne o7l
        jsr CLRCHN
        jmp sc
op6:    jsr gb
        jsr CLOSE
        jmp sc
sce:    jsr CLRCHN
        jmp okd
kf:     sta kerr
        jsr CLRCHN
        lda #3
        jmp ers
op1:    jsr gb
        tax
        jsr CHKOUT
        jsr ck
        jsr gb
        sta c4
o1l:    jsr gb
        jsr CHROUT
        dec c4
        bne o1l
        jsr CLRCHN
        jmp sc
op2:    jsr gb
        sta o2a + 2
        ldx #2
        jsr CHKOUT
        jsr ck
        lda #0
        sta c4
o2l:    ldx c4
o2a:    lda $ff00, x
        jsr CHROUT
        inc c4
        bne o2l
        jsr CLRCHN
        jmp sc
op3:    jsr gb
        sta o3a + 2
        ldx #2
        jsr CHKIN
        jsr ck
        lda #0
        sta c4
o3l:    jsr CHRIN
        ldx c4
o3a:    sta $ff00, x
        inc c4
        bne o3l
        jsr CLRCHN
        jmp sc
op4:    ldx #15
        jsr CHKIN
        jsr ck
        jsr CHRIN
        ldx ek
        sta ERR, x
        jsr CHRIN
        ldx ek
        sta ERR + 1, x
        inx
        inx
        stx ek
o4l:    lda STATUS
        bne o4e
        jsr CHRIN
        cmp #13
        bne o4l
o4e:    jsr CLRCHN
        jmp sc
op5:    jsr gb
        pha
        jsr gb
        tax
        jsr gb
        tay
        pla
        jsr SETLFS
        jsr nm
        jsr OPEN
        jsr ck
        jmp sc
op8:    jsr gb                  ; dev page n name: a timed LOAD
        tax
        lda #1
        ldy #0
        jsr SETLFS
        jsr gb
        sta c4
        jsr nm
        lda #$7f                ; the clock: CIA2's timers as one 32-bit down counter of cycles (JiffyDOS's
        sta $dd0d               ; LOAD holds IRQs off, so no jiffies), no NMIs; nothing on the bus uses them
        lda #$ff
        ldx #3
o8t:    sta $dd04, x
        dex
        bpl o8t
        lda #$51                ; B: A's underflows, loaded, started; then A: cycles
        sta $dd0f
        lda #$11
        sta $dd0e
        lda #0
        ldx #0
        ldy c4
        jsr LOAD
        stx le
        sty le + 1
        php
        ldx #0                  ; stopped (A first: no underflow between), into tl high byte first
        stx $dd0e
        stx $dd0f
        ldy #3
o8r:    lda $dd04, y
        sta tl, x
        inx
        dey
        bpl o8r
        plp
        jsr ck
        jmp sc
nm:     jsr gb                  ; n name: SETNAM, ip past the name
        ldx ip
        ldy ip + 1
        pha
        jsr SETNAM
        pla
        clc
        adc ip
        sta ip
        bcc nm1
        inc ip + 1
nm1:    rts
ck:     bcc ck1                 ; a KERNAL call failed: out of the op
        pla
        pla
        jmp kf
ck1:    rts
gb:     ldy #0                  ; the next script byte, flags from it
        lda (ip), y
        inc ip
        bne gb1
        inc ip + 1
gb1:    cmp #0
        rts
sts:    .byte 0
ek:     .byte 0
kerr:   .byte 0
tl:     .res 4
le:     .res 2
.endif
        .res (256 - (* & 255)) & 255     ; page-align by address: .align counts from the segment, not the .org
U:      rx_u
U2:     .res 256
base:   .byte 0
iob:    .byte 0
ja:     .byte 0
tah:    .byte 0
tbl:    .byte 0
hr:     .res 4
.ifdef BST
bsp:    .byte 0
.endif
ps:     .byte 0
secw:   .byte 0
ckw:    .byte 0
hkw:    .byte 0
cur:    .byte 0
lvl:    .byte 0
fl:     .byte 0
c4:     .byte 0
wn:     .byte 0
pg:     .byte 0
n:      .byte 0
nblk:   .byte 0
res:    .byte 0
done:   .byte 0
cnt:    .word 0
cmdb:   .res CMDN
sn_n:   .byte 0
nld:    .byte 0
ldp:    .word 0
upt:    .word 0
.assert REC >= cmdb + CMDN && REC + 5 * 22 <= DEST * 256, error, "h4: the records overlap"
