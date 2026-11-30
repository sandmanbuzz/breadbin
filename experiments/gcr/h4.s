; h4: the C64 lab host for srv4 (fast2.md path step 4). Lab only: each entry takes the machine, does
; one thing, sets done and ends at jmp *; the test pokes the inputs and points the PC at the next.
;   pboot: hsup (boot.s holds DATA), then pstr.
;   pstr:  stream cnt bytes from ip to boot.s: one bit a CLK edge, DATA held = 1, LSB first, about 120
;          cycles a bit (boot.s reads DATA within 29 of the edge and needs about 75 at a byte's end).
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
.include "rxtab.inc"
.include "wait.inc"
PORT = $dd00
DDRA = $dd02
REL  = $3f
ASR  = $37
DEST = $20
REC  = $1800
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
.else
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
        ldy #18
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
urel:   lda base
        ora #$08                ; the reads after an assert see ATN's pin as 1
        lsr
        lsr
        eor base
        sta iob
        ldx #0
ur:     txa
        eor iob
        tay
        lda U,x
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
        jsr sn
        lda fup
        beq lr4
        ldy #40                 ; 200: the drive past the LOAD's jump into its receive loop
lr5:    dey
        bne lr5                 ; up5 holds DATA by now (it runs about 50 after the last flip)
lr6:    bit PORT
        bpl lr6                 ; up5 lets DATA go once it listens (its setup takes about 400)
        jsr fsend
lr4:    lda nblk
        bne lr3
        jmp okd
lr3:    jmp rtail

; fsend (W2, fast2.md): 256 bytes from UPD on the up-link, timed into upt (CIA 1 timer A, cycles). A flip a
; 2-bit pair: one DDRA store sets ATN and the pair on CLK and DATA (PRA bits 3-5 are 0, so an output bit
; releases its line, an input asserts it). Flips alternate assert, release; the drive reads each pair 16
; to 22 cycles after its edge (sil.s's DATA glitch is over by 13), so the pair stands until the next flip.
; UT1..UT4 hold a byte's four values (test_gcr_write's up_tables); the gaps are UP1..UP4 plus 8, 8, 8 and 17.
.ifndef UP1
UP1 = 16
.endif
.ifndef UP2
UP2 = 16
.endif
.ifndef UP3
UP3 = 16
.endif
.ifndef UP4
UP4 = 8
.endif
UPD = $4800
UT1 = $5000
UT2 = $5100
UT3 = $5200
UT4 = $5300
fsend:  lda #$ff
        sta $dc04
        sta $dc05
        lda #$11
        sta $dc0e               ; timer A from $FFFF
        ldy #0
ful:    ldx UPD,y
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
        wait UP4
        iny
        bne ful
        lda #0
        sta $dc0e               ; stopped
        lda $dc04
        sta upt
        lda $dc05
        sta upt+1
        lda #REL                ; CLK and DATA released, ATN stays released (40 on from F4)
        sta DDRA
        rts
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
rtail:  ldy #40                 ; 200 before the ready poll: busy comes about 74 after the last flip
pw:     dey
        bne pw
        lda #$ff
        sta $dc04
        sta $dc05
        sta $dc06
        sta $dc07
        lda #$11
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
fin:    lda #0
        sta $dc0e
        sta $dc0f
        jmp okd
.assert >lp = >lpe, error, "h4: the loop branch crosses a page"
.assert >go = >dly, error, "h4: the wake's branch crosses a page"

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
; 7 lfn n page: n bytes (1-255) from lfn into page.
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
ot:     .word sce, op1, op2, op3, op4, op5, op6, op7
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
        jsr gb
        ldx ip
        ldy ip + 1
        pha
        jsr SETNAM
        pla
        clc
        adc ip
        sta ip
        bcc o5
        inc ip + 1
o5:     jsr OPEN
        jsr ck
        jmp sc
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
.endif
        .res (256 - (* & 255)) & 255     ; page-align by address: .align counts from the segment, not the .org
U:      rx_u
U2:     .res 256
base:   .byte 0
iob:    .byte 0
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
fup:    .byte 0
upt:    .word 0
.assert REC >= cmdb + CMDN && REC + 5 * 22 <= DEST * 256, error, "h4: the records overlap"
