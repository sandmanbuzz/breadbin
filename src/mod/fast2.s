; fast2.km: fast block reads from a 1581 (docs/design/fast2.md, plan item K1).
;
; One block per call, as fast.km does it: an M-E runs a one-page program in the drive, which reads the
; sector with the ROM's job (the controller's track cache under it), sends it two bytes a handshake on
; the CLK/DATA window and returns to its DOS. The kernel's channels to the drive are never disturbed.
; Anything that goes wrong (no answer, a job error, a bad checksum) falls back to the kernel's iec_read
; for that block; FFC in a row and the drive is left alone until it is opened again. Writes take the
; kernel's way (U2 through the track cache, which the jobs read: coherent).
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
f2_why: .res 4              ; why, 8-bit counts: M-E refused, timeout, job status, checksum (qualification; tests/fast2_hw.py)
f2_tj:  .res 2              ; jiffies in one up to the job's end, and in one in all (qualification)
f2_ta:  .res 2
f2_t0:  .res 1
f2_rd:  .res 16             ; a ring of the last 16 blocks: jiffies to the job's end, track, sector (qualification)
f2_rt:  .res 16
f2_rs:  .res 16
f2_ri:  .res 1
sv_p4:  .res 2
mrb:    .res 1
up:     .res 2
f2_n:   .res 1
tmo:    .res 3
prev:   .res 1              ; the handshake's second byte
trl:    .res 1              ; ck
iob:    .res 1
busy:   .res 1
nh:     .res 1
t:      .res 1

.segment "CODE"
; rx: 129 handshakes into the page at bp (the last one's ck to trl, hk to prev). Carry set if the
; drive stopped answering. Y starts at $FF: the first store (nothing yet) lands on d255's slot.
rx:     lda PORT
        and #$07
        tax                 ; gox: every line released
        sta t
        lsr
        lsr
        eor t
        sta iob
        txa
        ora #A_DAT
        sta busy
        stx gx+1
        lda bp+1
        sta sa+2
        sta sb+2
        lda #0
        sta sb+1
        lda #129
        sta nh
        ldy #$ff
hs:     lda #0
        sta t
gx:     ldx #0
w1:     bit PORT            ; ready: the drive lets CLK go
        bvs safe
        dec t
        bne w1
        sec                 ; about 4 ms
        rts
safe:   sec                 ; the next bad line at least 3 lines on: none in the 108 cycles
        lda $d011
        sbc $d012
        and #7
        cmp #3
        bcc safe
        stx PORT            ; go                    0
        lda prev            ;                       4
sa:     sta $ff00,y         ;                       9
        iny
        nop                 ;                       13
        lda PORT            ; b0, b1                17
        lsr
        lsr
        nop
        eor PORT            ; b2, b3                27
        lsr
        lsr
        bit $02
        eor PORT            ; b4, b5                38
        lsr
        lsr
        nop
        eor PORT            ; b6, b7                48
        tax
        bit $02
        nop
        lda PORT            ; the second byte       59
        lsr
        lsr
        bit $02
        eor PORT            ;                       70
        lsr
        lsr
        bit $02
        eor PORT            ;                       81
        lsr
        lsr
        bit $02
        eor PORT            ;                       92
        eor iob
        sta prev
        lda busy
        sta PORT            ; busy                  108
        txa
        eor iob
sb:     sta $ff00,y
        iny
        dec nh
        beq @d
        cpy #$ff
        bne @h
        lda #<trl           ; the last handshake: ck to trl (Y wraps to 0)
        sta sb+1
        lda #>trl
        sta sb+2
@h:     jmp hs
@d:     clc
        rts

init:   lda mod_busy
        beq @no
        lda bread_io+1
        cmp #<iec_read
        bne @no
        lda bread_io+2
        cmp #>iec_read
        bne @no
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

; unres: A = drive. Give the three buffers back.
unres:  sta mrb
        ldx #4
@l:     stx f2_n
        lda mrb
        jsr iec_ch_close
        ldx f2_n
        inx
        cpx #7
        bne @l
        rts

; f2_close: the kernel closes a drive's command channel (A = drive, X = 15): every buffer is freed
f2_close:
        pha
        and #3
        tay
        lda #0
        sta state,y
        pla
        jmp iec_ch_close

; f2_read: in place of bread's jsr iec_read
f2_read:
        jsr ready
        bcs @std
        jsr one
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
        bcc :+
        rts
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
        bcc @up
@cl:    lda cur_drv
        jsr unres
        jmp @out
@up:    lda #<blob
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
        bcc :+
        inc up+1
:       dec f2_n
        bne @ch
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

; me: M-E at X:A (hi:lo), the command's bytes 5 and 6 trk and sct
me:     sta cmdbuf+3
        stx cmdbuf+4
        lda #'E'
        jsr mhead
        lda trk
        sta cmdbuf+5
        lda sct
        sta cmdbuf+6
        lda #7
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

; one: the block through the drive program into (bp). Carry set if it did not come (the kernel's path
; then reads it; the bus is idle and the drive back in its DOS, or never left it).
one:    lda $a2             ; (qualification: the jiffy clock's low byte)
        sta f2_t0
        lda ts_rd_io+1      ; the geometry: whatever the kernel's read would use
        sta @tj+1
        lda ts_rd_io+2
        sta @tj+2
@tj:    jsr $ffff
        lda #<DGO
        ldx #>DGO
        jsr me
        ldx #0
        bcc :+
        jmp @nf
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
        beq @fail
@run:   lda #A_DAT          ; seen, and busy: DATA held
        jsr io_set
        cli                 ; the job: a revolution, a spin-up, the ROM's retries; about 30 s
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
        lda #0              ; the drive holds CLK until it is back in its DOS
        jsr io_set
        ldx #1
        jsr tlim
@w3:    bit PORT
        bvs @back
        jsr tick
        bne @w3
@back:  plp
        lda prev            ; hk: the job's status, 0 good
        bne @bad
        lda bp+1
        sta @s1+2
        sta @s2+2
        clc
        lda trk
        adc sct
        ldy #0
@s1:    adc $ff00,y
        iny
@s2:    adc $ff00,y
        iny
        bne @s1
        adc #0
        ldx #3
        cmp trl
        bne @nf
        ldx #2
        jsr acc
        clc
        rts
@fail:  lda #0              ; a drive still sending sees go on every pair and goes home
        jsr io_set
        plp
        ldx #1
        .byte $2c
@bad:   ldx #2
@nf:    inc f2_why,x
        ldx #2
        jsr acc
        sec
        rts
; rng: the block's jiffies to the job's end, track and sector into the ring, then acc with X = 0
rng:
        lda $a2
        sec
        sbc f2_t0
        ldy f2_ri
        sta f2_rd,y
        lda trk
        sta f2_rt,y
        lda sct
        sta f2_rs,y
        iny
        tya
        and #15
        sta f2_ri
        ldx #0
; acc: the jiffies since one began added to f2_tj (X = 0) or f2_ta (X = 2)
acc:    lda $a2
        sec
        sbc f2_t0
        clc
        adc f2_tj,x
        sta f2_tj,x
        bcc :+
        inc f2_tj+1,x
:       rts

.segment "DATA"
rname:  .byte "#0"

; the drive program (1581, 2 MHz). M-E DGO trk sct: the command's bytes 5 and 6 at $0205-$0206.
.segment "RODATA"
blob:
.org DRVC
.setcpu "6502X"
PB      = $4001
JOBST   = $02 + DD          ; buffer DD's job code and status
JOBT    = $0b + 2 * DD
JOBS    = $0c + 2 * DD
STROBE  = $ff54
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
        bcs d_job
        dex
        bne d_w1
        dey
        bne d_w1
        beq d_x
d_job:  lda $0205
        sta JOBT
        lda $0206
        sta JOBS
        lda #$80            ; READ: the cache serves it, or the side is read into the cache
        ldx #DD
        jsr STROBE
        lda JOBST
        sta d_hk
        clc
        lda $0205
        adc $0206
        ldy #0
d_s:    adc BLK,y
        iny
        bne d_s
        adc #0
        sta d_ck
        sty d_i
        ldx #$0a            ; SAX: port bits 1 (DATA) and 3 (CLK)
d_pr:   ldy d_i
        lda BLK,y
        tay
        lda TB,y
        sta d_a
        ldy d_i
        lda BLK+1,y
        tay
        lda TB,y
        sta d_b
        jsr d_sp
        inc d_i
        inc d_i
        bne d_pr
        ldy d_ck
        lda TB,y
        sta d_a
        ldy d_hk
        lda TB,y
        sta d_b
        jsr d_sp
d_x:    lda d_pb
        sta PB
        plp
        rts
; d_sp: the pair d_a, d_b. Cycles after the read that saw go.
d_sp:   lda #0
        sta PB              ; ready: CLK released
d_p:    lda PB              ;                       0
        lsr
        bcs d_p             ;                       4
        lda d_a             ;                       8
        sax PB              ; b1, b3                12
        lsr
        lsr
        lsr
        lsr
        jsr d_rts
        nop
        sax PB              ; b5, b7                38
        asl
        jsr d_rts
        nop
        nop
        sax PB              ; b4, b6                60
        lda d_a
        asl
        nop
        nop
        nop
        bit $00
        sax PB              ; b0, b2                79
        lda d_b
        jsr d_rts
        nop
        sax PB              ;                       101
        lsr
        lsr
        lsr
        lsr
        nop
        nop
        nop
        bit $00
        sax PB              ;                       122
        asl
        jsr d_rts
        nop
        nop
        sax PB              ;                       144
        lda d_b
        asl
        jsr d_rts
        sax PB              ;                       166
        lda #$08
        jsr d_rts
        nop
        nop
        nop
        nop
        bit $00
        sta PB              ; busy: CLK held        195
d_rts:  rts
d_pb:   .byte 0
d_a:    .byte 0
d_b:    .byte 0
d_i:    .byte 0
d_ck:   .byte 0
d_hk:   .byte 0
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
.reloc
BLOBLEN = d_end - DRVC
.assert DMK <= BLK, error, "fast2: the drive program outgrew its buffer"
.assert BLOBLEN <= 512, error, "fast2: the table builder outgrew the job's buffer"
