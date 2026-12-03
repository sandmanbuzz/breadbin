; fast2.km: fast block reads from a 1581 (docs/design/fast2.md, plan item K1).
;
; One block per call, as fast.km does it, on fast v2's wire: an M-E runs a one-page program in the
; drive, which reads the sector with the ROM's job (the controller's track cache under it), sends it
; host-clocked two bits a flip (the record of srv81: sector, d254 .. d0, d255, ck, hk) and returns to
; its DOS. The kernel's channels to the drive are never disturbed. Anything that goes wrong (no
; answer, a job error, a bad sector byte or checksum) falls back to the kernel's iec_read for that
; block; three in a row and the drive is left alone until it is opened again. Writes take the
; kernel's way (U2 through the track cache, which the jobs read: coherent).
;
; Hooks (no resident bytes): bread_io (the jsr iec_read in bread) and iclose_io (closing the command
; channel frees every buffer in the drive: the program is gone). fini puts them back. The track and
; sector come from whatever ts_rd_io points at (d81.km's 40-sector mapping on a 1581).
;
; The drive's side: buffer DB holds the program, buffer DD the job's sector; both are reserved with
; "#n" on secondaries 4 and 5, so the DOS leaves them alone. Buffers 7 and 8 ($0A00-$0BFF) are the
; DOS's own (its bitmap starts at $80; "#" refuses 8 and up); it hands the others out from the top
; (the kernel's block channel takes 6), so the low ones are the least likely to be taken. Its send tables
; are one 16-byte table: srv81's LO[x] is N[x & 15] and HI[x] is N[x >> 4].
;
; The wire (all host-clocked; delays on the host, a badline, a sprite or an interrupt, only stretch it):
;   M-E DGO trk sct; the drive holds CLK (running); the host pulls DATA for about 40 us (seen); the
;   drive runs the job and lets CLK go (ready); the host's ATN flips clock the record (h4's KRS loop,
;   -D RAW: 4 RG + 16 cycles a byte, RG 14 PAL, 15 NTSC); after the host's last flip the drive holds
;   CLK, re-arms its ATN interrupt, and lets CLK go back in its DOS.
; The drive gives up (back to its DOS) if the host is not seen within about a second at either wait.
; Needs a 1 MHz host: the Ultimate's turbo off, as for the kernel's own bus routines.
;
; Source and licence. Our own work. The wire is fast v2's (Krill's send order, "Loader by Krill",
; BSD-3: no code of his here); the 1581's job interface and memory map as srv81.s records them.
.include "../kernel/k.inc"
.include "kexp.inc"

PORT    = $dd00
DDRA    = $dd02
A_DAT   = $20
REL     = $3f               ; DDRA: every line as PORT says (released)
ASR     = $37               ; DDRA: ATN's output an input: its inverter pulls ATN
CHUNK   = 32
DB      = 3                 ; the drive program's buffer
DD      = 2                 ; the job's buffer
DRVC    = $0300 + DB * 256
FFC     = 250                 ; failures in a row before a drive is left alone (state counts them + 1)

.segment "HEADER"
        jmp init
        jmp fini
        .word KAPI_HASH
        .byte $63           ; class 3: block driver; name id 6 (src/bin/mod.s)

.segment "BSS"
dbg:    .res 1
dbgi:   .res 1
dbgr:   .res 256
state:  .res 4              ; per drive (number & 3): 0 untried, 1-3 active (fails in a row + 1), $80 left alone
f2_i:   .res 1
f2_ng:  .res 2              ; blocks carried (tests/test_fast2_vice.py reads both)
f2_nf:  .res 2              ; blocks that fell back
sv_p4:  .res 2
mrb:    .res 1
up:     .res 2
f2_n:   .res 1
tmo:    .res 3
dd0:    .res 1
pg:     .res 1
ps:     .res 1
hr:     .res 4              ; pass 2: hk, ck, d255, (d0 again)
ckw:    .res 1

.segment "CODE"
; four gaps of RG + 4 cycles: 72 a byte at RG 14 (PAL), 76 at 15 (NTSC: clock patches each read to
; an abs,x that crosses a page). The count rides in C. First in CODE, so lp to en sits in one page
; (modules load on a page; the linker checks).
lp:     sta a:$0000,y       ; the previous byte
        ldx #ASR
rd1:     lda PORT            ; b1, b3
        stx DDRA            ; F2
        lsr
        lsr
        ldx #REL
        nop
        nop
rd2:     eor PORT            ; b0, b2
        stx DDRA            ; F3
        lsr
        lsr
        ldx #ASR
kx:     eor #0              ; iob << 2: the byte comes out clean
        nop
rd3:     eor PORT            ; b5, b4
        stx DDRA            ; F4
        lsr
        lsr
        ldx #REL
        dey
        cpy #1              ; C: Y not 0
rd4:     eor PORT            ; b7, b6
en:     stx DDRA            ; F1
        bcs lp
        ldx ps
        bne x2
x0:     sta a:$0000         ; d0
x1:     ldy a:$00ff
        sty secw            ; the sector
        ldy #<hr
        sty lp+1
        ldy #>hr
        sty lp+2
        inc ps
        ldy #3              ; pass 2: d255, ck, hk at hr + 2 .. 0
        nop
        nop
        jmp lp
x2:     sta hr              ; hk; the last F1 was the drive's cue to go home
        lda hr+2
        ldx pg
        stx @d5+2
@d5:    sta a:$00ff         ; d255
        lda hr+1
        sta ckw
        rts
.assert >lp = >en, error, "fast2: the receive loop's branch crosses a page"

init:   lda mod_busy
        beq @no
        lda bread_io+1
        cmp #<iec_read
        bne @no
        lda bread_io+2
        cmp #>iec_read
        bne @no
        jsr clock
        php
        sei
        lda #<f2_read
        sta bread_io+1
        lda #>f2_read
        sta bread_io+2
        lda #<f2_close
        sta iclose_io+1
        lda #>f2_close
        sta iclose_io+2
        plp
        clc
        rts
@no:    lda #EBUSY
        sec
        rts

fini:   php
        sei
        lda #<iec_read
        sta bread_io+1
        lda #>iec_read
        sta bread_io+2
        lda #<iec_ch_close
        sta iclose_io+1
        lda #>iec_ch_close
        sta iclose_io+2
        plp
        ldx #3
@l:     stx f2_i
        lda state,x
        beq @n
        bmi @n
        txa
        ora #8
        jsr unres
@n:     ldx f2_i
        dex
        bpl @l
        clc
        rts

; unres: A = drive. Give the two buffers back.
unres:  pha
        ldx #4
        jsr iec_ch_close
        pla
        ldx #5
        jmp iec_ch_close

; f2_close: the kernel closes a drive's command channel (A = drive, X = 15): every buffer is freed
f2_close:
        pha
        and #3
        tay
        lda #0
        sta state,y
        pla
        jmp iec_ch_close

; clock: RG 15 (NTSC, 1.02 MHz) if the raster never passes line 287; the four reads become abs,x
; that cross a page (h4's rdp). PAL's are the code as assembled.
clock:
@a:     lda $d011
        bpl @a
@b:     lda $d012
        cmp #$20
        bcs @pal
        lda $d011
        bmi @b
        ldx #3
@p:     ldy rdo,x
        lda rd1,y
        ora #$10            ; $AD lda abs -> $BD lda abs,x; $4D eor -> $5D
        sta rd1,y
        lda rdx,x
        sta rd1+1,y
        lda #>PORT - 1
        sta rd1+2,y
        dex
        bpl @p
@pal:   rts

; f2_read: in place of bread's jsr iec_read
f2_read:
        jsr ready
        bcs @std
        jsr one
        php
        ldx dbgi
        lda trk
        sta dbgr,x
        lda sct
        sta dbgr+1,x
        lda secw
        sta dbgr+2,x
        lda hr
        sta dbgr+3,x
        txa
        clc
        adc #4
        sta dbgi
        plp
        bcc @ok
        inc f2_nf
        bne :+
        inc f2_nf+1
:       ldx f2_i
        inc state,x
        lda state,x
        cmp #FFC
        bcc @std
        lda #$80
        sta state,x
@std:   jmp iec_read
@ok:    inc f2_ng
        bne :+
        inc f2_ng+1
:       ldx f2_i
        lda #1
        sta state,x
        clc
        rts

; ready: carry clear if this block may go the fast way: a mounted c64fs drive that took the program
ready:  lda bp              ; the receive stores by page
        bne @no
        ldx rq_dev
        lda dev_present,x
        beq @no
        lda dev_type,x
        cmp #FS_C64
        bne @no
        lda cur_drv
        and #3
        tax
        stx f2_i
        lda state,x
        bmi @no
        bne @yes
        jsr install
        ldx f2_i
        lda state,x
        bmi @no
@yes:   clc
        rts
@no:    sec
        rts

; install: a 1581 ($A6E9 reads '8'), buffers 7 and 8 reserved, the program up. State 1, or $80.
install:
        ldx f2_i
        lda #$80
        sta state,x
        inc dbg
        jsr probe
        bcc :+
        rts
:       lda p4
        sta sv_p4
        lda p4+1
        sta sv_p4+1
        inc dbg
        lda #'0' + DB
        ldx #4
        jsr reserve
        bcs @cl
        inc dbg
        lda #'0' + DD
        ldx #5
        jsr reserve
        bcs @cl
        lda #<blob
        sta p4
        lda #>blob
        sta p4+1
        lda #<DRVC
        sta up
        lda #>DRVC
        sta up+1
        lda #(BLOBLEN + CHUNK - 1) / CHUNK
        sta f2_n
@ch:    lda #'W'
        jsr mhead
        lda up
        sta cmdbuf+3
        lda up+1
        sta cmdbuf+4
        lda #CHUNK
        sta cmdbuf+5
        ldy #CHUNK-1
@c:     lda (p4),y
        sta cmdbuf+6,y
        dey
        bpl @c
        lda #CHUNK+6
        sta cmdlen
        jsr cmd_send
        bcs @cl
        lda p4
        adc #CHUNK          ; (carry clear)
        sta p4
        bcc :+
        inc p4+1
:       lda up
        clc
        adc #CHUNK
        sta up
        dec f2_n
        bne @ch
        inc dbg
        jsr cmd_status
        bcs @cl
        inc dbg
        ldx f2_i
        lda #1
        sta state,x
        bne @out            ; always
@cl:    lda cur_drv
        jsr unres
@out:   lda sv_p4
        sta p4
        lda sv_p4+1
        sta p4+1
        rts

; probe: carry clear if the drive is a 1581 ($A6E9 reads '8', as Krill's installer asks)
probe:
        lda #$e9
        sta cmdbuf+3
        lda #$a6
        sta cmdbuf+4
        lda #'R'
        jsr mhead
        lda #1
        sta cmdbuf+5
        lda #6
        sta cmdlen
        jsr cmd_send
        bcs @r
        lda cur_drv
        ldx #15
        jsr iec_in_begin
        bcs @r
        jsr iec_in_byte
        sta mrb
        lda ST
        pha
        jsr iec_in_end
        pla
        and #$02
        bne @no
        lda mrb
        cmp #'8'
        bne @no
        clc
        rts
@no:    sec
@r:     rts

; reserve: A = the buffer's digit, X = the secondary. Carry set if the drive refused it.
reserve:
        sta rname+1
        lda #<rname
        sta p4
        lda #>rname
        sta p4+1
        ldy #2
        lda cur_drv
        jsr iec_ch_open
        bcs @r
        jmp cmd_status
@r:     rts

mhead:  sta cmdbuf+2
        lda #'M'
        sta cmdbuf
        lda #'-'
        sta cmdbuf+1
        rts

; tlim: X = the timeout in units of 256 polls (about 7.7 ms at the waits' 30 cycles a poll; 0: 256)
tlim:   lda #0
        sta tmo
        stx tmo+1
        lda #1
        sta tmo+2
        rts
; tick: Z set when the time is up
tick:   dec tmo
        bne @r
        dec tmo+1
        bne @r
        dec tmo+2
@r:     rts

; one: the block through the drive program into (bp). Carry set if it did not come (the kernel's path
; then reads it; the bus is idle and the drive back in its DOS, or never left it).
one:    lda ts_rd_io+1      ; the geometry: whatever the kernel's read would use
        sta @tj+1
        lda ts_rd_io+2
        sta @tj+2
@tj:    jsr $ffff
        lda #'E'
        jsr mhead
        lda #<DGO
        sta cmdbuf+3
        lda #>DGO
        sta cmdbuf+4
        lda trk
        sta cmdbuf+5
        lda sct
        sta cmdbuf+6
        lda #7
        sta cmdlen
        jsr cmd_send
        bcs @r
        php
        sei
        lda #0
        jsr io_set
        ldx #65             ; running: the drive holds CLK (an M-E takes a few ms; 0.5 s)
        jsr tlim
@w1:    bit PORT
        bvc @run
        jsr tick
        bne @w1
@fail:  plp
        sec
@r:     rts
@run:   lda #A_DAT          ; seen: DATA for about 40 us (the drive polls it every 8 us)
        jsr io_set
        ldx #8
:       dex
        bne :-
        lda #0
        jsr io_set
        cli                 ; the job: a revolution, a spin-up, the ROM's retries
        ldx #0              ; ready: CLK released. The ROM's job ends by itself (a revolution, a spin-up,
        jsr tlim            ; its retries): the drive must not see the fallback's ATN as F0, so about
        lda #15             ; 30 s (with interrupts on)
        sta tmo+2
@w2:    bit PORT
        bvs @rdy
        jsr tick
        bne @w2
        beq @fail
@rdy:   sei
        jsr recv
        ldx #10             ; the drive holds CLK within 6 us of the last flip and lets it go when it is
:       dex                 ; back in its DOS (its ATN interrupt armed)
        bne :-
        ldx #1
        jsr tlim
@w3:    bit PORT
        bvs @back
        jsr tick
        bne @w3
@back:  lda dd0
        sta DDRA
        plp
        lda hr              ; hk: the job's status, 0 good
        bne @bad
        lda secw
        cmp sct
        bne @bad
        ldy #0
        tya
:       eor (bp),y
        iny
        bne :-
        eor secw            ; the drive's ck folds the sector in
        cmp ckw
        bne @bad
        clc
        rts
@bad:   sec
        rts

; recv: h4's KRS receive, -D RAW, into the page at bp (bufs: page-aligned)
recv:   lda DDRA
        sta dd0
        lda PORT            ; kx: iob << 2, from the lines-released port bits (h4's urel)
        and #$07
        sta tmo
        ora #$08
        sta tmo+1
        lda tmo
        lsr
        lsr
        eor tmo+1
        lsr
        lsr
        eor tmo
        lsr
        lsr
        eor tmo+1
        asl
        asl
        sta kx+1
        lda bp+1
        sta pg
        sta x0+2
        sta x1+2
        sta lp+2
        lda #0
        sta lp+1
        sta ps
        ldx #REL
        stx DDRA
        ldx #ASR
        stx DDRA            ; F0: wakes the drive
        ldy #17
:       dey
        bne :-              ; F1 88 or more after F0
        ldx #REL
        sec
        jmp en


.segment "RODATA"
rdo:    .byte rd1-rd1, rd2-rd1, rd3-rd1, rd4-rd1
rdx:    .byte <(PORT-ASR), <(PORT-REL), <(PORT-ASR), <(PORT-REL)

.segment "DATA"
rname:  .byte "#7"

.segment "BSS"
secw:   .res 1

; the drive program (1581, 2 MHz). M-E DGO trk sct: the command's bytes 5 and 6 at $0205-$0206.
.segment "RODATA"
blob:
.org DRVC
PB      = $4001
ICR     = $400d
JOBST   = $02 + DD          ; buffer DD's job code and status
JOBT    = $0b + 2 * DD
JOBS    = $0c + 2 * DD
STROBE  = $ff54
BLK     = $0300 + DD * 256
DGO:    php
        sei
        cld
        lda PB
        sta d_pb
        lda #$10
        sta ICR             ; FLAG (ATN) off: the flips are ours
        lda #$08
        sta PB              ; running: CLK held
        ldx #0              ; about 0.4 s at 13 cycles a poll
        ldy #0
d_w1:   lda PB
        lsr                 ; DATA (b0) -> C: the host's seen
        bcs d_job
        dex
        bne d_w1
        dey
        bne d_w1
        jmp d_x
d_job:  lda $0205
        sta JOBT
        lda $0206
        sta JOBS
        lda #$80            ; READ: the cache serves it, or the side is read into the cache
        ldx #DD
        jsr STROBE
        lda JOBST
        sta d_hk
        lda #0
        sta d_ck
        sta PB              ; ready: lines released
        tax
        tay
d_g0:   bit PB
        bmi d_f0            ; F0
        dex
        bne d_g0
        dey
        bne d_g0
        beq d_x
d_f0:   lda $0206
        jsr d_sb
        ldx #255
d_sl:   lda BLK-1,x         ; d254 .. d0
        jsr d_sb
        dex
        bne d_sl
        lda BLK+255         ; d255
        jsr d_sb
        lda d_ck            ; ck: the sector and the 256 bytes
        jsr d_sb
        lda d_hk
        jsr d_sb
d_q5:   bit PB
        bmi d_q5            ; the host's last F1
        lda #$08
        sta PB              ; busy until the ATN interrupt is back
d_x:    lda ICR             ; the flips' FLAG edges, dropped
        lda #$90
        sta ICR
        lda d_pb
        sta PB
        plp
        rts
d_sb:   sta d_b
        and #$0f
        tay
        lda d_n,y
d_r1:   bit PB
        bmi d_r1
        sta PB
        asl
        and #$0f
d_r2:   bit PB
        bpl d_r2
        sta PB
        lda d_b
        eor d_ck
        sta d_ck
        lda d_b
        lsr
        lsr
        lsr
        lsr
        tay
        lda d_n,y
d_r3:   bit PB
        bmi d_r3
        sta PB
        asl
        and #$0f
d_r4:   bit PB
        bpl d_r4
        sta PB
        rts
d_n:    .byte 15, 7, 13, 5, 11, 3, 9, 1, 14, 6, 12, 4, 10, 2, 8, 0
d_pb:   .byte 0
d_b:    .byte 0
d_ck:   .byte 0
d_hk:   .byte 0
d_end:
.reloc
BLOBLEN = d_end - DRVC
.assert BLOBLEN <= 256, error, "fast2: the drive program outgrew its buffer"
