; fast2.km: fast block reads from a 1581 (docs/design/fast2.md, plan item K1).
;
; One block per call, as fast.km does it: an M-E runs a one-page program in the drive, which reads the
; sector with the ROM's job (the controller's track cache under it), sends it two bytes a handshake on
; the CLK/DATA window and returns to its DOS. The kernel's channels to the drive are never disturbed.
; Anything that goes wrong (no answer, a job error, a bad checksum) falls back to the kernel's iec_read
; for that block; FFC in a row and the drive is left alone until it is opened again. Writes go by the
; write program (wone, DWR): into the track cache, dirty, as the kernel's U2 (the ROM's own write).
;
; Hooks (no resident bytes): bread_io (the jsr iec_read in bread) and iclose_io (closing the command
; channel frees every buffer in the drive: the program is gone). fini puts them back. The track and
; sector come from whatever ts_rd_io points at (d81.km's 40-sector mapping on a 1581).
;
; The drive's side: buffer DB holds the program, DT its send table, DD the job's sector; each is
; reserved with "#n" (secondaries 4-6), so the DOS leaves them alone. Buffers 7 and 8 ($0A00-$0BFF)
; are the DOS's own (its bitmap starts at $80; "#" refuses 8 and up); it hands the others out from the
; top (the kernel's block channel takes 6), so the low ones are the least likely to be taken.
;
; The wire: M-E DGO trk sct; the drive holds CLK (running); the host holds DATA (seen, and busy); the
; drive runs the job and lets CLK go (ready). Then 129 handshakes of two bytes (d0 d1 .. d254 d255,
; ck hk): the host lets DATA go (go, on a raster line with no bad line in reach), reads CLK and DATA at
; 17, 27, 38, 48 | 59, 70, 81, 92 cycles and holds DATA again (busy) at 108; the drive, at 2 MHz,
; writes each pair with SAX at 12, 38, 60, 79 | 101, 122, 144, 166 cycles after it saw go and holds
; CLK at 195 until its next pair is ready. One timing serves PAL and NTSC (the window model in
; fast2.md: 1.40 us at worst, v1's window 1.33). The drive sends T[b], built at install, so the host's
; four reads assemble b itself (after the constant iob of its own port bits). ck is the sum of trk,
; sct and the 256 bytes with the carry run through (adc), so a stuck line cannot pass it; hk is the
; job's status. Sprites steal cycles in any line: with one on, the block takes the kernel's path.
; The drive gives up (back to its DOS) if the host is not seen within about half a second.
; Needs a 1 MHz host: the Ultimate's turbo off, as for the kernel's own bus routines.
;
; Source and licence. Our own work. Krill's ideas ("Loader by Krill", BSD-3: no code of his here); the
; 1581's job interface and memory map as srv81.s records them.
.include "../kernel/k.inc"
.include "kexp.inc"

PORT    = $dd00
A_DAT   = $20
CHUNK   = 32
DB      = 2                 ; the drive program's buffer
DT      = 1                 ; its send table
DD      = 3                 ; the job's buffer (DMK, run once at install, spills into it)
DRVC    = $0300 + DB * 256
DW      = 4                 ; the write program's buffer
DWB     = $0300 + DW * 256
DDB     = $0300 + DD * 256
A_CLK   = $10
NS      = 7                 ; read-ahead pages: a batch is up to NS + 1 blocks of one side of a track
.assert (NS + 1) & NS = 0, error, "fast2: NS + 1 must be a power of two (one's batch split)"
FFC     = 4                 ; failures in a row before a drive is left alone (state counts them + 1)

.segment "HEADER"
        jmp init
        jmp fini
        .word KAPI_HASH
        .byte $63           ; class 3: block driver; name id 6 (src/bin/mod.s)

.segment "BSS"
state:  .res 4              ; per drive (number & 3): 0 untried, 1-3 active (fails in a row + 1), $80 left alone
f2_i:   .res 1
f2_ng:  .res 2              ; blocks carried (tests/test_fast2_vice.py reads both)
f2_nf:  .res 2              ; blocks that fell back
f2_why: .res 5              ; why, 8-bit counts: M-E refused, timeout, job status, checksum; writes (qualification; tests/fast2_hw.py)
f2_tj:  .res 2              ; jiffies in one up to the job's end, and in one in all (qualification)
f2_ta:  .res 2
f2_t0:  .res 1
f2_rd:  .res 16             ; a ring of the last 16 blocks: jiffies to the job's end, track, sector (qualification)
f2_rt:  .res 16
f2_rs:  .res 16
f2_fl:  .res 10             ; the last block that failed: why, trk, b_i, the host's sum (or hk), ck, hk, sct, count,
                            ; jiffies since one began, f2_lw
f2_lw:  .res 1              ; the last fast2 op a write: its track | $80 (qualification)
f2_ri:  .res 1
sv_p4:  .res 2
mrb:    .res 1
up:     .res 2
f2_n:   .res 1
tmo:    .res 3
prev:   .res 1              ; the handshake's second byte
hot:    .res 1              ; the last batch came whole and did not end its side (byte 9 of the next DGO)
trl:    .res 1              ; ck
iob:    .res 1
busy:   .res 1
nh:     .res 1
ph:     .res 1              ; the raster line (mod 8) a window starts in
t:      .res 1
dl:     .res 1              ; rx's page (any address: sta abs,y takes 5 cycles across a page too)
dh:     .res 1
s_dev:  .res 1              ; the store: blocks s_lo/s_hi on, s_n of them, of device s_dev
s_lo:   .res 1
s_hi:   .res 1
s_n:    .res 1
l_dev:  .res 1              ; the last block asked for (a miss right after it is sequential)
l_lo:   .res 1
l_hi:   .res 1
run:    .res 1              ; the last batch's size (it doubles while the reads stay sequential)
b_n:    .res 1              ; this batch's size (run, kept to the side)
b_i:    .res 1              ; blocks of this batch received
wk:     .res 1              ; a write's check byte
wb:     .res 1
pf:     .res 1              ; this batch ends a side and the reads are sequential: the next side read ahead
store:  .res NS * 256

.segment "CODE"
; rx: a block in 33 windows of 8 bytes, one window in the 8 raster lines from a bad line to the next:
; the drive's 6 bytes before ck, then ck, hk (to trl, prev; stored at the page's end first), then
; d0 .. d255 into the page at dl/dh. Carry set if the drive stopped answering.
rx:     lda PORT
        and #$07
        tax                 ; go: every line released
        sta t
        lsr
        lsr
        eor t
        sta t               ; iob: the port's own bits as the four reads leave them
        txa
        ora #A_DAT
        sta busy
        lda $d011           ; the line after a bad line
        sec
        adc #0
        and #7
        sta ph
        ldy #7 * WS
@p:     lda t
        sta @wb + WI,y
        lda dl
        sta @wb + WD,y
        lda dh
        sta @wb + WD + 1,y
        tya
        sec
        sbc #WS
        tay
        bcs @p
        lda dl
        sta @k1+1
        sta @k2+1
        lda dh
        sta @k1+2
        sta @k2+2
        lda #33
        sta nh
        ldy #$f7
@w:     lda #0
        sta t
@r:     bit PORT            ; ready: the drive lets CLK go
        bvs @s
        dec t
        bne @r
        sec                 ; about 4 ms
        rts
@s:     lda $d012           ; no bad line for 7 lines and 12 cycles from this one's start
        and #7
        cmp ph
        bne @s
        stx PORT            ; go                            0
        nop
        nop
        nop
        nop
        nop
        bit $02
@wb:
.repeat 8
        lda PORT            ; b1, b3                        17, then 42 a byte
        lsr
        lsr
        iny
        eor PORT            ; b5, b7                        +10
        lsr
        lsr
        bit $02
        eor PORT            ; b4, b6                        +21
        lsr
        lsr
        nop
        eor PORT            ; b0, b2                        +31
        eor #0              ; iob
        sta $ff00,y
.endrepeat
.assert * = @wb + 8 * WS, error, "fast2: rx's byte code is not WS bytes"
        lda busy
        sta PORT            ; busy
        dec nh
        beq @d
        lda nh
        cmp #32
        beq @k1
        jmp @w
@k1:    lda $ffff,y         ; the first window: hk, ck
        sta prev
        dey
@k2:    lda $ffff,y
        sta trl
        iny
        jmp @w              ; (Y $FF)
@d:     clc
        rts
WS      = 27                ; a byte's code, and in it eor #'s operand and sta's
WI      = 23
WD      = 25

init:   lda mod_busy
        beq @no
        lda bread_io+1
        cmp #<iec_read
        bne @no
        lda bread_io+2
        cmp #>iec_read
        bne @no
        lda bwrite_io+1
        cmp #<iec_write
        bne @no
        lda bwrite_io+2
        cmp #>iec_write
        bne @no
        ldy #12             ; NTSC (no raster line 264 or later in about 2.5 frames): the drive's
@v:     bit $d011           ; timing 3 cycles a byte shorter
        bpl @v1
        lda $d012
        cmp #8
        bcs @pal
@v1:    dex
        bne @v
        dey
        bne @v
        ldx #3
@v2:    lda ntp,x
        sta blob + d_pad - DRVC,x
        dex
        bpl @v2
        inc blob + d_lb + 1 - DRVC
        inc blob + d_lb + 1 - DRVC
@pal:   lda #$ff            ; no block asked for yet: the first read is not sequential
        sta l_dev
        php
        sei
        lda #<f2_read
        sta bread_io+1
        lda #>f2_read
        sta bread_io+2
        lda #<f2_wr
        sta bwrite_io+1
        lda #>f2_wr
        sta bwrite_io+2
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
        lda #<iec_write
        sta bwrite_io+1
        lda #>iec_write
        sta bwrite_io+2
        lda #<iec_ch_close
        sta iclose_io+1
        lda #>iec_ch_close
        sta iclose_io+2
        plp
        ldx #3
@l:     stx f2_i
        lda state,x
        beq @n
        cmp #$80            ; install's: nothing held
        beq @n
        txa
        ora #8
        jsr unres
@n:     ldx f2_i
        dex
        bpl @l
        clc
        rts

; unres: A = drive. Give the three buffers back.
unres:  sta mrb
        ldx #4
@l:     stx f2_n
        lda mrb
        jsr iec_ch_close
        ldx f2_n
        inx
        cpx #8
        bne @l
        rts

; f2_close: the kernel closes a drive's command channel (A = drive, X = 15): every buffer is freed
f2_close:
        pha
        and #3
        tay
        lda #0
        sta state,y
        sta s_n
        pla
        jmp iec_ch_close

;  f2_read: in place of bread's jsr iec_read. A block in the store is copied out; a miss reads a batch.
f2_read:
        jsr inr
        bcs @rd
        txa                 ; the store's page X
        adc #>store         ; (carry clear)
        sta @c+2
        ldy #0
@c:     lda store,y
        sta (bp),y
        iny
        bne @c
        jsr last
        jmp f2_hit
@rd:    jsr ready
        bcs @std
        jsr one
        bcc f2_ok
        jsr nofast
@std:   jmp iec_read
f2_ok:  ldx f2_i
        lda #1
        sta state,x
f2_hit: inc f2_ng
        bne :+
        inc f2_ng+1
:       clc
        rts

; nofast: a block did not go the fast way: counted, and FFC in a row leaves the drive alone
nofast: inc f2_nf
        bne :+
        inc f2_nf+1
:       ldx f2_i
        inc state,x
        lda state,x
        cmp #FFC
        bcc :+
        lda #$81            ; left alone, its buffers still ours (fini gives them back)
        sta state,x
:       rts

; inr: carry clear, X = the page, if block rq_dev rq_lo/hi is in the store
inr:    lda rq_dev
        cmp s_dev
        bne @no
        lda rq_lo
        sec
        sbc s_lo
        tax
        lda rq_hi
        sbc s_hi
        bne @no
        cpx s_n
        rts
@no:    sec
        rts

; last: the block asked for is rq_dev rq_lo/hi (X = 0) or the batch's last (X = b_i - 1)
last:   ldx #0
last_x: lda rq_dev
        sta l_dev
        txa
        clc
        adc rq_lo
        sta l_lo
        lda rq_hi
        adc #0
        sta l_hi
        rts

; f2_wr: in place of bwrite's jsr iec_write: a block written forgets the store if it is in it
f2_wr:  jsr inr
        bcs :+
        lda #0
        sta s_n
:       jsr ready
        bcs @std
        jsr wone
        bcc f2_ok
        inc f2_why+4
        jsr nofast
@std:   jmp iec_write

; ready: carry clear if this block may go the fast way: a mounted c64fs drive that took the program,
; no sprite on
ready:  lda bp              ; the receive stores by page
        ora $d015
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

; install: a 1581 ($A6E9 reads '8'), buffers DB, DT, DD reserved, the program up, the table built.
; State 1, or $80.
install:
        ldx f2_i
        lda #$80
        sta state,x
        jsr probe
        bcs @r0
        lda rq_lo           ; and the 1581's own mapping (d81.km: block 39 is track 1 sector 39), which the batch
        pha                 ; and the side cut assume; a c64fs volume with the 1541's mapping keeps the kernel's path
        lda rq_hi
        pha
        lda #39
        sta rq_lo
        lda #0
        sta rq_hi
        jsr geo
        pla
        sta rq_hi
        pla
        sta rq_lo
        lda sct
        cmp #39
        beq :+
@r0:    rts
:       lda p4
        sta sv_p4
        lda p4+1
        sta sv_p4+1
        lda #'0' + DB
        ldx #4
        jsr reserve
        bcs @cl
        lda #'0' + DT
        ldx #5
        jsr reserve
        bcs @cl
        lda #'0' + DD
        ldx #6
        jsr reserve
        bcs @cl
        lda #'0' + DW
        ldx #7
        jsr reserve
        bcc @up
@cl:    lda cur_drv
        jsr unres
        jmp @out
@up:    lda #(BLOBLEN + CHUNK - 1) / CHUNK
        sta f2_n
        lda #<blob
        ldx #>blob
        ldy #>DRVC
        jsr upl
        bcs @cl
        lda #(WLEN + CHUNK - 1) / CHUNK
        sta f2_n
        lda #<blob2
        ldx #>blob2
        ldy #>DWB
        jsr upl
        bcs @cl
        lda #<DMK
        ldx #>DMK
        jsr me
        bcs @cl
        jsr cmd_status
        bcs @cl
        ldx f2_i
        lda #1
        sta state,x
@out:   lda sv_p4
        sta p4
        lda sv_p4+1
        sta p4+1
        rts

; upl: the program at A/X goes to the drive's page Y, f2_n chunks of CHUNK bytes. Carry set if it stopped answering.
upl:    sta p4
        stx p4+1
        sty up+1
        lda #0
        sta up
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
        bcs @r
        lda p4
        adc #CHUNK          ; (carry clear)
        sta p4
        bcc :+
        inc p4+1
:       lda up
        clc
        adc #CHUNK
        sta up
        bcc :+
        inc up+1
:       dec f2_n
        bne @ch
        clc
@r:     rts

; me: M-E at X:A (hi:lo), the command's bytes 5 and 6 trk and sct
me:     sta cmdbuf+3
        stx cmdbuf+4
        lda #'E'
        jsr mhead
        lda trk
        sta cmdbuf+5
        lda sct
        sta cmdbuf+6
        lda #10             ; bytes 7, 8, 9: the batch, sct mod 20, hot (DMK and DWR ignore them)
        sta cmdlen
        jmp cmd_send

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

;  one: a batch through the drive program: the block asked for into (bp), and while the reads are
; sequential the next ones of its side of the track into the store (2, 4, .. NS + 1 in all). Carry set
; if the first did not come (the kernel's path then reads it; the bus is idle and the drive back in its
; DOS, or never left it); a later block that does not come only ends the batch.
one:    lda $a2             ; (qualification: the jiffy clock's low byte)
        sta f2_t0
        lda #0
        sta s_n
        sta b_i
        jsr geo
        lda l_lo            ; sequential: this block follows the last one asked for
        clc
        adc #1
        tax
        lda l_hi
        adc #0
        cpx rq_lo
        bne @n1
        cmp rq_hi
        bne @n1
        lda l_dev
        cmp rq_dev
        bne @n1
        lda run
        asl
        cmp #NS + 2
        bcc @nn
        lda #NS + 1
        .byte $2c
@n1:    lda #1
@nn:    sta run
        sta b_n
        lda sct             ; no further than its side's end: 20 - sct mod 20
        cmp #20
        bcc :+
        sbc #20
:       sta cmdbuf+8        ; the M-E's byte 8: the block's page in the drive's cache
        eor #$ff
        sec
        adc #20             ; A: the blocks to the side's end
        ldx #0              ; X: pf
        cmp b_n
        bcc @cut
        bne @lg
        beq @end
@cut:   sta b_n
@end:   ldx run             ; the batch ends the side: while the reads are sequential (run > 1), the next side is
        dex                 ; read ahead after it
        bpl @pf
@lg:    ldy b_n             ; more than a long batch to go: a short one first, so a long one ends the side (the
        cpy #NS + 1         ; read ahead then overlaps the host's work on more stored blocks)
        bne @pf
        and #NS
        beq @pf
        sta b_n
@pf:    stx pf
        ldx run             ; byte 9: hot while sequential (run > 1), and then once
        dex
        beq :+
        ldx hot
:       stx cmdbuf+9
        lda #0
        sta hot
        lda b_n
        sta cmdbuf+7
        lda bp
        sta dl
        lda bp+1
        sta dh
        lda #<DGO
        ldx #>DGO
        jsr me
        bcc :+
        inc f2_why          ; M-E refused
        ldx #2
        jsr acc
        sec
        rts
:       php
        sei
        lda #0
        jsr io_set
        ldx #65             ; running: the drive holds CLK (an M-E takes a few ms; 0.5 s)
        jsr tlim
@w1:    bit PORT
        bvc @run
        jsr tick
        bne @w1
        jmp @fail
@run:   lda #A_DAT          ; seen, and busy: DATA held
        jsr io_set
@blk:   cli                 ; the job: a revolution, a spin-up, the ROM's retries; about 30 s
        ldx #0
        jsr tlim
        lda #15
        sta tmo+2
@w2:    bit PORT
        bvs @rdy
        jsr tick
        bne @w2
        beq @fail
@rdy:   jsr rng
        sei
        jsr rx
        bcs @fail
        cli
        ldx #2
        lda prev            ; hk: the job's status, 0 good
        bne @nf
        lda dh
        sta @s1+2
        sta @s2+2
        lda dl
        sta @s1+1
        sta @s2+1
        lda sct
        adc b_i             ; (carry clear: hk was 0)
        adc trk
        ldy #0
@s1:    adc $ffff,y
        iny
@s2:    adc $ffff,y
        iny
        bne @s1
        adc #0
        ldx #3
        cmp trl
        bne @nf
        lda b_i             ; the next one into the store's page b_i
        sta s_n
        clc
        adc #>store
        sta dh
        lda #<store
        sta dl
        inc b_i
        lda b_i
        cmp b_n
        bne @blk
        lda #0              ; the drive holds CLK until it is back in its DOS
        jsr io_set
        ldx #1
        jsr tlim
@w3:    bit PORT
        bvs @ok
        jsr tick
        bne @w3
        beq @ok
@fail:  ldx #1
@nf:    inc f2_why,x
        stx f2_fl
        sta f2_fl+3
        lda trk
        sta f2_fl+1
        lda b_i
        sta f2_fl+2
        lda trl
        sta f2_fl+4
        lda prev
        sta f2_fl+5
        lda sct
        sta f2_fl+6
        inc f2_fl+7
        lda $a2
        sec
        sbc f2_t0
        sta f2_fl+8
        lda f2_lw
        sta f2_fl+9
        lda #0              ; a drive still sending sees go on every pair and goes home: CLK let go
        jsr io_set          ; for a while (it holds it at least once a pair)
        ldx #65
        jsr tlim
@h0:    ldy #0
@h1:    jsr tick
        beq @ok
        bit PORT
        bvc @h0
        iny
        bpl @h1
@ok:    plp
        lda #0
        sta f2_lw
        ldx #2
        jsr acc
        ldx b_i
        beq @no
        lda rq_lo           ; the store's first block follows the one asked for
        clc
        adc #1
        sta s_lo
        lda rq_hi
        adc #0
        sta s_hi
        lda rq_dev
        sta s_dev
        dex
        jsr last_x
        lda b_i             ; the whole batch came, and it ends a side: the next one ahead
        cmp b_n
        bne :+
        lda cmdbuf+8        ; hot (the next batch may skip the job) unless it ended the side: sct mod 20 + b_n + 1
        adc b_n             ; (carry set)
        eor #21
        sta hot
        lda pf
        beq :+
        jsr ahead
:       clc
        rts
@no:    sec
        rts

; ahead: the block after the batch read by the DOS (U1 on the kernel's channel 2): a new side's read into the
; drive's cache overlaps the host's work on the store, and the next command waits for the busy drive
ahead:  lda rq_lo
        pha
        lda rq_hi
        pha
        lda rq_lo
        clc
        adc b_n
        sta rq_lo
        bcc :+
        inc rq_hi
:       jsr tj
        bcs :+
        lda #'1'
        jsr cmd_us
        jsr cmd_send
:       pla
        sta rq_hi
        pla
        sta rq_lo
        rts
tj:     jmp $ffff           ; the geometry (geo patches it)
geo:    lda ts_rd_io+1      ; trk and sct of rq_*: whatever the kernel's read would use
        sta tj+1
        lda ts_rd_io+2
        sta tj+2
        jmp tj
; wone: the block at (bp) to the drive (the write program in buffer DW; blk in rq_*). Each bit is one edge: the
; host toggles CLK for a 1 and DATA for a 0 (36 cycles apart), the drive reads the lines' states and sees which
; changed. 256 bytes, then a check byte (rol of the running xor, seeded with trk xor sct). The drive reads the side into
; its track cache (a READ job), takes the block into buffer DD and, if it checks and the disk is not protected, copies it
; into its page of the cache, dirty, as the ROM's own write does ($CF8A): it reaches the disk when the head leaves the
; track, as the kernel's U2 writes do (fast2.md, "The module measured": on the wire a write through, TRKWRT or the
; WRITE job, costs the same; this leaves room for track batches). It lets CLK go with DATA held if it failed. Carry set if it did not
; go: the drive is let to time out and be home, and the kernel's path writes the block.
wone:   lda $a2             ; (qualification: f2_tj+2 takes the send, f2_tj the whole)
        sta f2_t0
        lda #0              ; DWR's job moves JOBT and JOBS: the next batch is not hot
        sta hot
        jsr geo
        lda trk
        ora #$80
        sta f2_lw
        lda sct             ; the M-E's byte 8: the block's page in the drive's cache
        cmp #20
        bcc :+
        sbc #20
:       sta cmdbuf+8
        lda trk
        eor sct
        sta wk
        ldy #0
@k:     lda (bp),y
        eor wk
        asl
        adc #0
        sta wk
        iny
        bne @k
        lda #<DWR
        ldx #>DWR
        jsr me
        bcc :+
        jmp @no
:
        php
        sei
        lda #0
        jsr io_set
        ldx #65             ; running: the drive holds CLK
        jsr tlim
@w1:    bit PORT
        bvc @run
        jsr tick
        bne @w1
        jmp @fail
@run:   lda #A_DAT          ; seen
        jsr io_set
        cli                 ; the drive reads the block's side into its cache (a spin-up, a seek, a dirty side
        ldx #0              ; written back first: as long as one's job): ready, it lets CLK go
        jsr tlim
        lda #15
        sta tmo+2
@r:     bit PORT
        bvs @s
        jsr tick
        bne @r
        sei
        jmp @fail
@s:     sei
        lda PORT
        and #$07
        ora #A_DAT
        sta t               ; the lines' state as the drive saw it
        ldy #0
@by:    lda (bp),y
        jsr @sb
        iny
        bne @by
        lda wk
        jsr @sb
        ldx #30             ; the drive has the last edge
:       dex
        bne :-
        lda #0
        jsr io_set
        ldx #2              ; busy: the drive holds CLK
        jsr tlim
@b1:    bit PORT
        bvc @bz
        jsr tick
        bne @b1
        beq @fail
@bz:    ldx #2
        jsr acc
        cli                 ; the job
        ldx #0
        jsr tlim
        lda #15
        sta tmo+2
@j:     bit PORT
        bvs @dn
        jsr tick
        bne @j
        beq @fail
@dn:    ldx #0
        jsr acc
        sei
        lda PORT            ; DATA held: the job failed
        pha
        lda #A_CLK          ; ack: the drive goes home
        jsr io_set
        ldx #40
:       dex
        bne :-
        lda #0
        jsr io_set
        pla
        tax
        plp
        txa
        asl                 ; DATA (bit 7) to carry: set when released, good
        bcs :+
        sec
        rts
:       clc
        rts
@fail:  lda #0
        jsr io_set
        plp
        ldx #180            ; the drive's longest wait is about 0.9 s
        jsr tlim
:       jsr tick
        bne :-
@no:    sec
        rts
@sb:    sta wb
        ldx #8
@bt:    asl wb
        lda #A_DAT
        bcc :+
        lda #A_CLK
:       eor t
        sta t
        sta PORT
        .repeat 5
        nop
        .endrepeat
        dex
        bne @bt
        rts

; rng: the block's jiffies to the job's end (since the batch began), track and sector into the ring, then acc with X = 0 for a batch's first
rng:
        lda $a2
        sec
        sbc f2_t0
        ldy f2_ri
        sta f2_rd,y
        lda trk
        sta f2_rt,y
        lda sct
        clc
        adc b_i
        sta f2_rs,y
        iny
        tya
        and #15
        sta f2_ri
        ldx b_i             ; f2_tj: a batch's first block
        bne acc_r
; acc: the jiffies since one began added to f2_tj (X = 0) or f2_ta (X = 2)
acc:    lda $a2
        sec
        sbc f2_t0
        clc
        adc f2_tj,x
        sta f2_tj,x
        bcc acc_r
        inc f2_tj+1,x
acc_r:  rts

.segment "DATA"
rname:  .byte "#0"
ntp:    bit $00             ; the drive's pad on NTSC: 5 cycles in place of 8
        cmp #0

; the drive program (1581, 2 MHz). M-E DGO trk sct n s20: the command's bytes 5-8 at $0205-$0208.
.segment "RODATA"
blob:
.org DRVC
.setcpu "6502X"
PB      = $4001
JOBST   = $02 + DD          ; buffer DD's job code and status
JOBT    = $0b + 2 * DD
JOBS    = $0c + 2 * DD
STROBE  = $ff54
CTRK    = $95               ; the track cache's key: track and side, and the last job's ($01BC + 2 * job, $96)
CSIDE   = $97
KEYT    = $01bc + 2 * DD
KSIDE   = $96
DIRTY   = $87               ; b7: the track cache holds writes the disk lacks
CACHE   = $8c               ; the track cache's page: a side's sector s at CACHE + s mod 20 (srv81.s)
BLK     = $0300 + DD * 256
TB      = $0300 + DT * 256
DGO:    php
        sei
        cld
        lda PB
        sta d_pb
        lda #$08
        sta PB              ; running: CLK held
        ldx #0              ; about 0.4 s at 13 cycles a poll
        ldy #0
d_w1:   lda PB
        lsr                 ; DATA (b0) -> C: the host's seen
        bcs d_go
        dex
        bne d_w1
        dey
        bne d_w1
        jmp d_x
d_go:   and #$20            ; PB's bit 6 (an input, or the 0 we write): go is it alone
        asl
        sta d_gv
d_job:  lda $0209           ; the host: this batch continues the last one on its side (JOBT, JOBS as it left
        beq d_jf            ; them); a READ job reads the side again, a revolution, even when the cache holds it
        jsr jobc            ; so none while the cache still holds the side the last job read
        beq :+
d_jf:   jsr job             ; READ: the side into the cache
        beq :+
        lda #$0f            ; not there: a status the host refuses
        sta JOBST
:
        clc                 ; the side is in the cache now: this block and the batch's next ones are sent
        lda $0208           ; from its pages there, as the ROM's hit would copy them (sct mod 20: the host's)
        adc CACHE
        sta d_s+2
d_ck:   clc
        lda JOBT
        adc JOBS
        ldy #0
d_s:    adc BLK,y
        iny
        bne d_s
        adc #0
        sta CKH             ; ck, hk: the first window's last two bytes
        lda JOBST
        sta CKH+1
        lda #>CKH
        sta d_s0+2
        sta d_sr+2
        lda #33
        sta d_w
        ldy #<CKH - 6
d_wn:   ldx #0              ; busy: the host holds DATA (about 1.4 ms, then home)
d_wb:   lda PB
        lsr
        bcs d_wr
        dex
        bne d_wb
        beq d_x
d_wr:   tya
        adc #7              ; (carry set)
        sta d_cy+1
d_s0:   ldx BLK,y
        lda TB,x
        ldx #0
        stx PB              ; ready: CLK released
        ldx d_gv
d_g:    cpx PB              ; go: DATA released          0
        bne d_g
        ldx #$0a            ; SAX: port bits 1 (DATA) and 3 (CLK)
d_pad:  nop                 ; NTSC: bit $00, cmp #0
        nop
        nop
        nop
d_pp:   bit $00             ; PAL only, but on entry
d_s1:   sax PB              ; b1, b3                    19 (NTSC 16), then 85 (82) a byte
        sta d_a
        iny
        lsr
        lsr
        lsr
        lsr
        bit $00
        sax PB              ; b5, b7                    +21
        asl
        pha
        pla
        pha
        pla
        nop
        sax PB              ; b4, b6                    +43
        lda d_a
        asl
        pha
        pla
        bit $00
        sax PB              ; b0, b2                    +63
d_sr:   ldx BLK,y           ; the next byte
        lda TB,x
        ldx #$0a
d_cy:   cpy #0
d_lb:   bne d_pp            ; NTSC: d_s1
        lda #$08
        sta PB              ; busy: CLK held            +83
        lda d_s+2
        sta d_s0+2
        sta d_sr+2
        dec d_w
        bne d_wn
        lda JOBST           ; a job that failed ends the batch
        bne d_x
        inc JOBS
        dec $0207           ; the batch (the M-E's byte 7)
        beq d_x
        inc d_s+2
        jmp d_ck
d_x:    lda d_pb
        sta PB
        plp
        rts
d_pb:   .byte 0
d_a:    .byte 0
d_gv:   .byte 0
d_w:    .byte 0
.assert >d_pp = >d_lb, error, "fast2: the drive's byte loop branch crosses a page"
; DMK (at install): TB[x] is what the host's four reads turn into x: b3 = !x0, b1 = !x1, b7 = !x2,
; b5 = !x3, b6 = !x4, b4 = !x5, b2 = !x6, b0 = !x7
DMK:    ldy #0
d_m1:   sty d_a
        lda #$ff
        ldx #7
d_m2:   lsr d_a
        bcc d_m3
        eor d_mt,x
d_m3:   dex
        bpl d_m2
        sta TB,y
        iny
        bne d_m1
        rts
d_mt:   .byte $01, $04, $10, $40, $20, $80, $02, $08
d_end:
CKH     = DRVC + $fe        ; ck, hk (DMK's bytes once it has run)
.reloc
BLOBLEN = d_end - DRVC
blob2:
.org DWB
; DWR: M-E DWR trk sct. Held CLK, DATA seen, CLK let go (ready): then 257 bytes of 8 edges each (see wone), the
; job, CLK held while it runs, then the status (CLK let go, DATA held if it failed) until the host holds CLK.
DWR:    php
        sei
        lda PB
        sta w_pb
        lda #$08
        sta PB              ; running: CLK held
        ldx #0              ; about 0.4 s
        ldy #0
w_w1:   lda PB
        lsr                 ; DATA (b0) -> C: the host's seen
        bcs w_go
        dex
        bne w_w1
        dey
        bne w_w1
        jmp w_x
w_go:   lda PB
        and #1
        sta w_l             ; the line states the host starts from: DATA held (b0), CLK let go (b2)
        jsr job             ; the side into the track cache (a hit costs nothing; another track's dirty side is
        bne w_x             ; written back first, $C11D)
        lda JOBT
        eor JOBS
        sta w_k
        lda JOBST           ; (the host times out and the DOS writes the block)
        bne w_x
        sta PB              ; ready
        tay
w_lp:   jsr w_rb
        sta DDB,y           ; the block into buffer DD: a transfer that fails touches nothing
        eor w_k
        asl
        adc #0
        sta w_k
        iny
        bne w_lp
        jsr w_rb
        ldx #$08
        stx PB              ; busy
        cmp w_k
        bne w_bad
        lda $01fa           ; then as the ROM's own write ($CF8A-$CF96): refused on a protected disk (DETWP's
        bne w_bad           ; status), else into its page of the cache (sct mod 20: the M-E's byte 8), dirty: on the
        clc                 ; disk when the head leaves the track, as the DOS's own writes (hardware-notes, 2026-12-02)
        lda $0208
        adc CACHE
        sta w_d+2
w_cp:   lda DDB,y
w_d:    sta $ff00,y
        iny
        bne w_cp
        lda #$80
        sta DIRTY
        lda #0
        beq w_st
w_bad:  ldx #$02            ; failed: DATA held
        .byte $2c           ; (bit)
w_tx:   ldx #0              ; gone mid-block (w_rb): no status
        txa
        beq w_x
w_st:   sta PB              ; status: CLK let go (X, Y as they are: at least 256 polls)
w_ak:   lda PB
        and #$04            ; the host holds CLK: ack
        bne w_x
        dex
        bne w_ak
        dey
        bne w_ak
w_x:    lda w_pb
        sta PB
        plp
        rts
; w_rb: a byte of 8 edges into A. The poll gives up after about 0.9 s without an edge
w_rb:   lda #1              ; a marker bit: out of w_a after the eighth
        sta w_a
        lda #200
        sta w_t
w_e0:   ldx #0
w_e:    lda PB
        and #5
        cmp w_l
        bne w_ed
        dex
        bne w_e
        dec w_t
        bne w_e0
        pla
        pla
        jmp w_tx
w_ed:   tax                 ; X: the new states
        eor w_l             ; 1: DATA toggled, 4: CLK
        stx w_l
        cmp #4              ; C: CLK toggled
        rol w_a
        bcc w_e0
        lda w_a
        rts
w_pb    = DMK           ; DMK's bytes, dead once it has run (DGO's first window sends the last six as padding)
w_l     = DMK + 1
w_k     = DMK + 2
w_t     = DMK + 4
w_a     = DMK + 5
w_n     = DMK + 6
; job: a READ of the M-E's track and sector (bytes 5, 6) until the track cache holds its side (the ROM's hit test,
; $CF51: a READ that has to write the other side back first can end before its own read is done). Z set if it does.
; DGO's too
job:    lda $0205
        sta JOBT
        lda $0206
        sta JOBS
        lda #3
        sta w_n
job_j:  lda #$80
        ldx #DD
        jsr STROBE
jobc:   lda KEYT            ; (jobc: DGO's hit test, JOBT and JOBS as the last job left them)
        cmp CTRK
        bne @r
        lda KSIDE
        cmp CSIDE
        beq @x
@r:     dec w_n
        bpl job_j
@x:     rts
w_end:
.reloc
WLEN = w_end - DWB
.assert w_end <= DWB + 256, error, "fast2: the write program outgrew its buffer"

.assert DMK <= BLK, error, "fast2: the drive program outgrew its buffer"
.assert DMK <= CKH - 6, error, "fast2: the drive program runs into its first window"
.assert BLOBLEN <= 512, error, "fast2: the table builder outgrew the job's buffer"
