; Breadbin block devices and buffer cache
;
; dev 0: 1541 on IEC device 8, raw 256-byte sectors via "U1"/"U2"/"B-P"
; dev 1: REU RAM disk (block b = REU bank b>>8, page b&$ff)
; dev 2-4: drives 9-11 (mounted with mount()), same sector commands
; The buffer cache is write-back (after upstream 6d45c40): bdirty marks a buffer changed, and
; it reaches its device when it is evicted, when the system goes idle (sched), on bflush_all
; (close of a written file, sync, umount, eject), or at a system call's return once a block
; has been changed for about 8.5 s (WB_HI). A write-back that fails loses its block and leaves wb_err
; set, which the next bflush_all reports (close, sync) as EIO.
; exit is a bflush_all too: a failure turns exit 0 into 1. Known limits (accepted): wb_err is
; one flag, so the error goes to whoever asks next (another process's close, or one umount,
; which then succeeds when tried again); a failed block may carry 8.5 s of several files'
; changes (a bitmap block: the disk's bitmap then misses allocations its inodes hold), with
; no retry here (a refused write fails again; the IEC driver retries a lost one); a power-off
; or a process making no system calls loses up to 8.5 s of a busy system (idle flushes at once). File data goes out first (b_dirty $80,
; fs_write), then the blocks that describe it: a power-off may lose the last writes, but an
; inode never claims bytes its data block did not get (a 1581 keeps one dirty track, written
; back when the head leaves it, so the order the drive is given is the order on the disk).
; Freed blocks need the other order: balloc flushes before reusing one (fs.s). A data block
; whose write fails is dropped, and its inode still goes out: the close reports EIO.
.include "k.inc"
.import io_dirty
.ifndef WB_HI
WB_HI = 2               ; write-back age in 256-jiffy units: 512 jiffies, about 8.5 s (io-bench.md, LP3)
.endif
.ifndef IOSTAT
IOSTAT = 0              ; make IOSTAT=1: count block reads, retries, failures (default in the Makefile)
.endif
.if IOSTAT
.import iec_io_n
.endif


REU_STATUS = $df00
REU_CMD    = $df01
REU_C64LO  = $df02
REU_C64HI  = $df03
REU_LO     = $df04
REU_HI     = $df05
REU_BANK   = $df06
REU_LENLO  = $df07
REU_LENHI  = $df08
REU_CTRL   = $df0a

; The REU block cache holds the boot drive's blocks (dev 0) in 3 REU banks above the
; /tmp RAM disk (banks 0 to rd_banks-1): page 0 = header (magic, build id), pages 1-3 = one
; valid byte per block, then block b at page 4+b. It is write-through and starts
; empty at every boot; `reattach` knows the ejected disk by the header. rd_banks is
; min(8, reu_banks-3), so the cache sits at bank 8 on an REU of 11 banks or more (where it
; always was) and at the top of a smaller one; with fewer than 4 banks there is no cache.
.ifndef CACHE_DEFAULT
CACHE_DEFAULT = 2       ; make CACHE=0: reads always use the bus; 2: the cache, and every boot starts
                        ; cold: the build id cannot tell that the disk was written without this cache
                        ; (no REU, drive 9, an older copy put back), nor that other software used the
                        ; REU; 1: an earlier boot's blocks are trusted by id (benches only: it loses files)
.endif
CACHE_NBLK  = 683       ; a 35-track 1541
SB_BLOCK    = 376
CH_LEN      = 24        ; cache header: magic(4) build id(4) disk label(16)
BAM_BLOCK   = 357       ; track 18 sector 0: the CBM disk label is at offset $90
BAM_LABEL   = $90
SB_BUILD_ID = 252       ; superblock offset of the 4-byte build id (tools/mkimage.py): clear of
                        ; upstream's fields (0-18; 15-18 is its last_time)

.segment "ZEROPAGE"
bp:      .res 2         ; pointer to the buffer returned by bread
.exportzp bp

.segment "BSS"
bufs:    .res NBUF*256
.assert <bufs = 0, error, "bufs must be page-aligned (fs_read and fs_write index (bp) from the offset)"
b_valid: .res NBUF
b_dev:   .res NBUF
b_lo:    .res NBUF
b_hi:    .res NBUF
b_age:   .res NBUF
b_cls:   .res NBUF       ; $80: file data (the victim before any other block), 0: metadata
b_dn:    .res 1         ; the class of the next buffer touched: its block request sets it, b_touch takes it
vc_d:    .res 1         ; cache_victim's best so far: distance, class
vc_c:    .res 1
b_dirty: .res NBUF       ; changed since it was read or written: 1, or $80 for file data
dirty_on: .res 1         ; some buffer is changed, since jiffy dirty_t
dirty_t: .res 2
wb_err:  .res 1          ; a write-back failed since the last bflush_all
fl_x:    .res 1
fl_m:    .res 1          ; bf_pass: the b_dirty bits it writes back
b_clock: .res 1
b_idx:   .res 1
rq_dev:  .res 1
rq_lo:   .res 1
rq_hi:   .res 1
trk:     .res 1
sct:     .res 1
reu_banks: .res 1
rd_banks: .res 1        ; banks of the /tmp RAM disk; the block cache starts right above them
dev_present: .res NDEV+1  ; +1: DEV_UCI (uci.inc)
dev_type: .res NDEV+1
cur_drv: .res 1          ; drive number the IEC routines below talk to
dev_drive: .res NDEV+1  ; drive number of each device; 0: the REU (dev 1; dev 0 too when it is the root)
cmdbuf:  .res 40
cmdlen:  .res 1
rd_try:  .res 1
.if IOSTAT
; IOSTAT: how often the block-read mitigation fires (read after login or at a stall; never during a transfer)
io_nread:  .res 2        ; iec_read calls
io_nretry: .res 2        ; iec_read retries taken (each redo)
io_nfail:  .res 2        ; iec_read gave up
io_neoi:   .res 2        ; blocks whose 256th byte arrived without EOI (ST bit 6)
io_ltrk:   .res 1        ; last timeout: track, sector,
io_lsct:   .res 1
io_lidx:   .res 1        ; byte index 0-255 ($FF: before the data, i.e. the command or the talk)
io_ltry:   .res 1        ; try number 1-3 (3 also when the drive reported a 2x error: cmd_status ends the tries),
io_lst:    .res 1        ; ST,
io_lwn:    .res 1        ; and bus_acptr's io_n at the timeout (ready wait expired: 0; bit loop: 8..1 bits still to come; EOI window: stale)
                         ; when io_lidx is $FF, io_lst and io_lwn are whatever the command, status or talk step left: not a byte timeout
io_nwretry: .res 2       ; iec_write retries taken (block writes are not in the read counters above)
io_nwfail: .res 1        ; iec_write gave up (one byte: counts modulo 256)
.endif
reu_tmp: .res 1
ejected: .res 1          ; the boot disk is out of its drive: dev 0 is served from the cache alone
cache_ok: .res 1         ; attached to a valid REU cache
cache_on: .res 1         ; reads consult it
c_hit:   .res 2
c_miss:  .res 2          ; reads that went to the bus
c_err:   .res 2          ; bus read/write errors
c_hdr:   .res CH_LEN     ; magic, build id, disk label of the disk
c_rd:    .res CH_LEN
cd_regs: .res 7          ; C64 addr, REU addr (lo, hi, bank), length: the REU registers $df02-$df08
cd_ctl:  .res 1
ep_done: .res 1          ; this boot has given the disk a new build id (it is being written)
ep_x:    .res 1

.export bwrite, buf_idx_ptr, cache_attach, sys_cache, ejv, ejected, rgate, bflush, bflush_due, sys_sync
.import records, fd_get, f_type, f_dev, set_pp_r0, nameiparent, nm_dev, block_on
.import mod_load, mod_unload, mod_list, p_uid, magic, con_puts_ax, cbm_none

.segment "RODATA"
s_hash: .byte "#"
s_init: .byte "i0"
cmagic: .byte "BBCH"

.segment "CODE"
.segment "INIT"
blk_init:
        ldx #NBUF-1
        lda #0
@l:     sta b_valid,x
        dex
        bpl @l
        ; the root disk is on the drive we were booted from: the KERNAL leaves
        ; its number in $BA (stock "current device"). Drives 9-11 are for mount.
        lda $ba
        cmp #8
        bcc @bd
        cmp #12
        bcc @bk
@bd:    lda #8
@bk:    sta dev_drive
        lda #0
        sta dev_drive+1
        lda #9
        sta dev_drive+2
        lda #10
        sta dev_drive+3
        lda #11
        sta dev_drive+4
        ; a C64-only restart (a reset, or a program started without an OPEN) can
        ; leave a half command in any drive: io_dirty starts clear, so mark them
        ; all, and the first send to each flushes it first (io_flush, via out_sa).
        lda #1
        ldx #3
@dm:    sta io_dirty,x
        dex
        bpl @dm
        ldx #0
        jsr iec_open
        bcc @dok
        cmp #ENODEV             ; EIO: a drive answered but the open failed; it is still the
        clc                     ; root (the mount fails loudly), never a reason to adopt the REU
        bne @dok
        sec
@dok:   lda #1
        sta dev_present
        lda #$ff
        sta dev_drive+5         ; DEV_UCI is no drive, and 0 would read as the REU
        php                     ; carry: no drive answered
        jsr reu_detect
        jsr reu_rd
        jsr reu_sb
        plp
        bcc @drv
        ; No drive: if the REU holds a c64fs disk (block b at REU offset b*256, the layout
        ; of an REU image made by `mkimage.py reu`), it is the root device. There is no
        ; root_reu flag: dev_drive[0] = 0 says so, the same as dev_drive[1] for the RAM
        ; disk, and bread/bwrite pick the REU by it.
        cmp #1
        beq @adopt
        cmp #2
        bne @r
        lda #<s_big
        ldx #>s_big
        jmp con_puts_ax         ; refused: the mount fails below
@adopt: lda #0
        sta dev_drive           ; dev 0 is the REU,
        sta dev_present+1       ; and there is no /tmp RAM disk (it would overwrite the root)
        lda #<s_ronreu
        ldx #>s_ronreu
        jmp con_puts_ax
        ; A drive answered: an REU root image is not ours to format as /tmp.
@drv:   cmp #1
        bne @r
        lda #0
        sta dev_present+1       ; no mkfs, no /tmp mount: /tmp is the root disk's directory
        lda #<s_keep
        ldx #>s_keep
        jmp con_puts_ax
@r:     rts

; reu_rd: size the RAM disk: all the banks up to 8, but 3 are left for the block cache
; when there are 4 or more (and the build has a cache).
reu_rd: lda reu_banks
.if CACHE_DEFAULT <> 0
        cmp #4
        bcc @set
        sbc #3                  ; (carry set: banks - 3)
.endif
        cmp #8
        bcc @set
        lda #8
@set:   sta rd_banks
        rts

; reu_sb: A = 1 the REU holds a root image (c64fs superblock at block SB_BLOCK, version 2,
; nblocks within the REU), 2 it has the magic but does not fit, 0 none.
reu_sb: lda reu_banks
        cmp #3                  ; the superblock is in bank 1; the disk reaches into bank 2
        bcc @no
        lda #<bufs              ; free this early
        sta bp
        lda #>bufs
        sta bp+1
        lda #<SB_BLOCK
        sta rq_lo
        lda #>SB_BLOCK
        sta rq_hi
        jsr reu_read
        ldy #4
@m:     lda bufs,y
        cmp magic,y
        bne @no
        dey
        bpl @m
        lda bufs+5              ; version: another one is not ours to mount
        cmp #C64FS_VERSION
        bne @no
        lda bufs+7              ; nblocks (16 bit) <= reu_banks * 256
        cmp reu_banks
        bcc @ok
        bne @big
        lda bufs+6
        bne @big
@ok:    lda #1
        rts
@big:   lda #2
        rts
@no:    lda #0
        rts
s_ronreu: .byte "root on reu", 10, 0
s_keep: .byte "reu holds a root image: /tmp not on reu", 10, 0
s_big:  .byte "reu root image too big for the reu", 10, 0

.segment "CODE"
; iec_open: X = dev. Open the drive's command channel (15) and a data channel
; (2) with a drive buffer. Carry set: A = ENODEV if the drive did not answer LISTEN
; (it is not there), A = EIO if it answered but three tries failed: a name byte
; lost (iec_ch_open marks the drive, so the next try flushes it first), or the
; flush of a marked drive itself (io_flush; then nothing is sent to it, since an
; "i0" after a half command could run as "S:*i0"). Only ENODEV may read as "no
; drive" (blk_init: the REU root).
iec_open:
        stx tmp2
        lda #3
        sta rd_try
@try:   ldx tmp2
        lda #<s_init
        sta p4
        lda #>s_init
        sta p4+1
        ldy #2
        lda dev_drive,x
        ldx #15
        jsr iec_ch_open
        bcs @f
        lda #<s_hash
        sta p4
        lda #>s_hash
        sta p4+1
        ldy #1
        ldx tmp2
        lda dev_drive,x
        ldx #2
        jsr iec_ch_open
        bcs @f
        rts
@f:     pha
        ldx tmp2
        jsr iec_close
        pla
        cmp #ENODEV
        beq @e              ; no answer: not there
        dec rd_try
        bne @try
        lda #EIO
@e:     sec
        rts

; iec_close: X = dev
iec_close:
        stx tmp2
        lda dev_drive,x
        ldx #2
        jsr iec_ch_close
        ldx tmp2
        lda dev_drive,x
        ldx #15
iclose_io := *
        jmp iec_ch_close

; cur_dev_set: A = dev -> the drive number the IEC routines below talk to
cur_dev_set:
        tax
        lda dev_drive,x
        sta cur_drv
        rts

; iec_command: A = dev, cmdbuf/cmdlen = command. Sends it and reads the
; drive status; carry clear if it reports 00 or 01.
iec_command:
        jsr cur_dev_set
        jsr cmd_send
        bcs @r
        jmp cmd_status
@r:     rts
.export cmdbuf, cmdlen, iec_status

; iec_status: A = dev -> carry clear if the drive's status is 00 or 01
iec_status:
        jsr cur_dev_set
        jmp cmd_status

; 1541 geometry, computed instead of tabled (experiments/size-spike/p1.s; -35 bytes):
; spt: Y = track - 1 -> A = sectors on that track. Keeps X and Y.
spt:    lda #21
        cpy #17
        bcc @r
        lda #19
        cpy #24
        bcc @r
        lda #18
        cpy #30
        bcc @r
        lda #17
@r:     rts

; ts_block: A = track, X = sector -> X/Y = linear block number. Uses tmp0.
ts_block:
        stx tmp0
        ldx #0              ; the high byte
        tay
        dey                 ; Y = track - 1: that many tracks come before it
@l:     dey
        bmi @d
        jsr spt
        clc
        adc tmp0
        sta tmp0
        bcc @l
        inx
        bcs @l              ; (always)
@d:     txa
        tay
        ldx tmp0
        rts

; buf_idx_ptr: X = buffer index -> bp. Preserves X.
buf_idx_ptr:
        lda #<bufs
        sta bp
        txa
        clc
        adc #>bufs
        sta bp+1
        rts

; bread: A = dev, X/Y = block lo/hi -> X = buffer index, bp = data.
; carry set on I/O error (A = EIO). A caller reading file data stores $80 in b_dn first: the
; buffer is then a victim before any metadata (cache_victim), so a stream of data (a program's
; load, a copy) recycles its own buffers and leaves the inode, directory and bitmap blocks.
bread:
        jsr cache_find
        bcs @miss
        rts
@miss:  jsr cache_victim
        ldx rq_dev
        lda dev_drive,x     ; 0: the REU (dev 1, or dev 0 when it is the root)
        beq @reu
        jsr cache_get       ; carry clear: served from the REU
        bcc @chk
        lda rq_dev
        bne @bus
        ldx ejected         ; the boot disk is out: never ask the bus for its blocks
        bne @ej
@bus:   jsr cur_dev_set
@io:                   ; (fast.km points this call, bwrite_io and iclose_io at itself)
        jsr iec_read
        bcs @e
        jsr cache_put
        clc
        jmp @chk
@e:     jsr cache_err
@ej:    sec
        jmp @chk
@reu:   jsr reu_read
@chk:   ldx b_idx
        bcc @ok
        lda #0
        sta b_valid,x
        lda #EIO
        rts
@ok:    lda #1
        sta b_valid,x
        jsr buf_idx_ptr
        clc
        rts

bread_io := @io

; bget_buf: like bread, but the block's old contents are not needed:
; returns a zeroed buffer assigned to that block (not written yet).
bget_buf:
        jsr cache_find
        bcc @have
        jsr cache_victim
        ldx b_idx
        lda #1
        sta b_valid,x
        jsr buf_idx_ptr
@have:  ldy #0
        tya
@z:     sta (bp),y
        iny
        bne @z
        clc
        rts

; ep_chk: X = buffer index (-> b_idx; X and, on the epoch path, bp kept). Before the boot disk's
; first change reaches its buffer or the drive: carry set if it is ejected, or if its new build
; id (cache_epoch) could not be written. bdirty calls it too, so no block of dev 0 is ever
; dirty before the epoch: the superblock read cannot evict one onto the disk ahead of the id.
ep_chk:
        stx b_idx
        lda b_dev,x
        bne @ok
        lda ejected             ; the boot disk is out: nothing may reach the drive as its block
        bne @e
        lda cache_ok
        beq @ok
        lda ep_done
        bne @ok
        lda b_clock             ; keep this buffer from being the victim of the superblock read:
        sta b_age,x             ; the newest, and not file data (cache_victim takes data first)
        lda #0
        sta b_cls,x
        stx ep_x
        jsr cache_epoch
        ldx ep_x
        stx b_idx
        php
        jsr buf_idx_ptr
        plp
        rts
@ok:    clc
        rts
@e:     sec
        rts

; bwrite: X = buffer index. Write it to its device.
bwrite:
        jsr ep_chk
        bcs @r
@go:    lda b_dev,x
        sta rq_dev
        lda b_lo,x
        sta rq_lo
        lda b_hi,x
        sta rq_hi
        jsr buf_idx_ptr
        ldx rq_dev
        lda dev_drive,x     ; 0: the REU (dev 1, or dev 0 when it is the root)
        beq @reu
        sta cur_drv
        jsr cache_inval     ; not valid while the disk is being changed (a reset in between)
@io:
        jsr iec_write
        bcs @we
        jsr cache_wr        ; write-through: the REU copy follows the disk
        clc
        jmp @r
@we:    jsr cache_err
        jsr cache_inval
        sec
        jmp @r
@reu:   jsr reu_write
@r:     ldx b_idx
        lda #0              ; clean either way: a block that failed is dropped, so a bad disk
        sta b_dirty,x       ; cannot make every later flush retry it
        bcc @ok
        sta b_valid,x       ; not written: the buffer no longer stands for the disk
        lda #EIO
@ok:    rts
bwrite_io := @io

; bdirty: X = buffer index. Mark it changed: it is written back later. Carry set and A = EIO
; (the buffer dropped) if the change may not be made (ep_chk). bdirty_d: the same for file
; data, which bflush writes first.
bdirty_d:
        lda #$80
        .byte $2c           ; (bit: skips the next lda)
bdirty:
        lda #1
        pha
        jsr ep_chk
        pla
        bcc @m
        lda #0              ; refused: dropped, as a failed bwrite drops it
        sta b_valid,x
        sta b_dirty,x
        lda #EIO
        rts
@m:     sta b_dirty,x
        lda dirty_on
        bne @r
        inc dirty_on
        lda ticks
        sta dirty_t
        lda ticks+1
        sta dirty_t+1
@r:     clc
        rts

; bflush_due: at every system call's return. Writes back once a block has been changed
; for WB_HI*256 jiffies (the high byte of the 16-bit age; cmp borrows for the low byte). A block
; dirty past 65,536 jiffies (18 min with no idle) reads as younger until the high byte wraps
; back to WB_HI: accepted. Jiffies are 60 Hz on PAL and NTSC (the timer the KERNAL set at reset).
bflush_due:
        lda dirty_on
        beq bf_r
        lda ticks
        cmp dirty_t
        lda ticks+1
        sbc dirty_t+1
        cmp #WB_HI
        bcc bf_r
; bflush: write every changed buffer back (sched, when nothing is ready to run), file data
; first. A failure is kept in wb_err for bflush_all to report.
bflush:
        lda #$80
        jsr bf_pass
        lda #$ff
        jsr bf_pass
        inx
        stx dirty_on
bf_r:   rts

; bf_pass: write back the buffers whose b_dirty has a bit of A. X = $FF after. Not reentrant
; (fl_m, fl_x): its bwrite cannot evict, since a dirty buffer has passed ep_chk already.
bf_pass:
        sta fl_m
        ldx #NBUF-1
@l:     lda b_dirty,x
        and fl_m
        beq @n
        stx fl_x
        jsr bwrite
        bcc @k
        sta wb_err
@k:     ldx fl_x
@n:     dex
        bpl @l
        rts

; bflush_all: bflush, then carry set (A = EIO) if a write-back failed since the last call.
; sync() is this.
bflush_all:
sys_sync:
        jsr bflush
        lda wb_err
        beq @ok
        ldx #0
        stx wb_err
        sec
        rts
@ok:    clc
        rts

; binval: A = dev. Forget its cached blocks (after the drive's own DOS
; changed the disk behind our back). Changed ones too: umount writes them back first.
binval:
        ldx #NBUF-1
        sta tmp0
@l:     lda b_dev,x
        cmp tmp0
        bne @n
        lda #0
        sta b_valid,x
        sta b_dirty,x
@n:     dex
        bpl @l
        rts

; cache_find: A = dev, X/Y = block. Hit: carry clear, X = idx, bp set.
cache_find:
        sta rq_dev
        stx rq_lo
        sty rq_hi
        inc b_clock
        ldx #NBUF-1
@l:     lda b_valid,x
        beq @n
        lda b_dev,x
        cmp rq_dev
        bne @n
        lda b_lo,x
        cmp rq_lo
        bne @n
        lda b_hi,x
        cmp rq_hi
        bne @n
        jsr b_touch
        jsr buf_idx_ptr
        clc
        rts
@n:     dex
        bpl @l
        sec
        rts

; cache_victim: choose a buffer (invalid, else least recently used),
; assign it to rq_*; sets b_idx and bp.
cache_victim:
        ldx #NBUF-1
@inv:   lda b_valid,x
        beq @got
        dex
        bpl @inv
        ; file data before metadata, then least recently used: largest (class, clock - age)
        lda #0
        sta vc_d
        sta vc_c
        ldx #NBUF-1
        stx b_idx
@l:     lda b_cls,x
        cmp vc_c
        php                 ; C clear: metadata against data found; Z clear: the other way
        lda b_clock
        sec
        sbc b_age,x
        plp
        bcc @n
        bne @t
        cmp vc_d
        bcc @n
@t:     sta vc_d
        lda b_cls,x
        sta vc_c
        stx b_idx
@n:     dex
        bpl @l
        ldx b_idx
@got:   stx b_idx
        lda b_dirty,x
        beq @clean
        jsr victim_flush
@clean: lda #0
        sta b_valid,x
        lda rq_dev
        sta b_dev,x
        lda rq_lo
        sta b_lo,x
        lda rq_hi
        sta b_hi,x
        jsr b_touch
        jmp buf_idx_ptr

; b_touch: X = buffer index: used now, in the class of b_dn (which it takes). Keeps X.
b_touch:
        lda b_clock
        sta b_age,x
        lda b_dn
        sta b_cls,x
        lda #0
        sta b_dn
        rts

; victim_flush: X = b_idx = a changed buffer about to be reused: write it back first, after
; the file data when it is not data itself (bflush's order). Keeps the request (rq_dev,
; rq_lo, rq_hi, trk) and tmp0-tmp3 for the bread or bget_buf under way. A failure loses the
; block (wb_err).
victim_flush:
        ldy #3
@s:     lda rq_dev,y
        pha
        lda tmp0,y
        pha
        dey
        bpl @s
        lda b_dirty,x
        bmi @w
        txa
        pha
        lda #$80
        jsr bf_pass
        pla
        tax
@w:     jsr bwrite
        bcc @k
        sta wb_err
@k:     ldy #0
@r:     pla
        sta tmp0,y
        pla
        sta rq_dev,y
        iny
        cpy #4
        bne @r
        ldx b_idx
        rts

; ---- IEC (1541) ----
; blk_to_ts: rq_lo/hi -> trk/sct. Uses tmp0/tmp1 (a block read or write already does,
; in cmd_status) and A/X/Y. Blocks past the 683 of a 1541 stay on track 35 with a sector
; of 17 or more (block 700 is 35/34, 720 is 35/54), which no drive has: format's probe
; (src/bin/format.s) relies on that to tell a 1541 from a 1581.
blk_to_ts:
        lda rq_lo
        sta tmp0
        lda rq_hi
        sta tmp1
        ldy #0              ; whole tracks taken so far
@l:     cpy #34
        bcs @d              ; track 35 takes the rest
        jsr spt
        eor #$ff            ; tmp0/1 - spt: ~spt + tmp0 + 1
        sec
        adc tmp0
        tax
        lda tmp1
        sbc #0
        bcc @d              ; less than a track left: this one
        stx tmp0
        sta tmp1
        iny
        bne @l              ; (always)
@d:     iny
        sty trk
        lda tmp0
        sta sct
        rts

; append decimal A (0-99) to cmdbuf
cmd_num:
        ldx #'0'-1
@t:     inx
        sec
        sbc #10
        bcs @t
        adc #10+'0'
        pha
        txa
        cmp #'0'
        beq @one
        jsr cmd_ch
@one:   pla
        ; fall through
cmd_ch: ldx cmdlen
        sta cmdbuf,x
        inc cmdlen
        rts

; build "U1:2 0 t s" style command; A = command letter digit ('1' or '2')
cmd_us:
        pha
        lda #0
        sta cmdlen
        lda #'U'
        jsr cmd_ch
        pla
        jsr cmd_ch
        lda #':'
        jsr cmd_ch
        lda #'2'
        jsr cmd_ch
        lda #' '
        jsr cmd_ch
        lda #'0'
        jsr cmd_ch
        lda #' '
        jsr cmd_ch
        lda trk
        jsr cmd_num
        lda #' '
        jsr cmd_ch
        lda sct
        jmp cmd_num

; send cmdbuf to the command channel
cmd_send:
        lda cur_drv
        ldx #15
        jsr iec_out_begin
        bcs @e
        ldy #0
@l:     lda cmdbuf,y
        jsr iec_out_byte
        iny
        cpy cmdlen
        bne @l
        jmp iec_out_end     ; carry set if a byte did not arrive (the drive then holds half a command,
                            ; flushed before the next one): the status read would answer for the one before
@e:     rts

; read the drive's error channel: carry set unless "00" or "01". When the drive itself
; answered with a 2x error (both code bytes arrived: 20-29 read errors, 26 WRITE PROTECT
; ON), rd_try is set to 1, so a try loop (iec_read, iec_write) gives up at once instead of
;; knocking the head again. Anything else is tried again: a status read that failed on the
; bus, and other codes, such as a 3x (a CPU halt between DATA released and CLK pulled
; reads as EOI; under VICE the 1541 still runs the whole command at UNLISTEN, so this is
; a guard, not a case seen).
cmd_status:
        lda cur_drv
        ldx #15
        jsr iec_in_begin
        bcs @bad
        jsr iec_in_byte
        sta tmp0
        jsr iec_in_byte
        sta tmp1
        lda ST              ; a code byte timed out: kept for after the UNTALK
        pha
@skip:  jsr iec_in_byte
        cmp #$0d
        beq @d
        lda ST
        beq @skip
@d:     jsr iec_in_end
        pla
        and #$02
        bne @bad            ; the bus failed, not the drive: a try loop tries again
        lda tmp0
        cmp #'0'
        bne @dos
        lda tmp1
        cmp #'2'            ; 00 or 01 are fine
        bcs @dos
        clc
        rts
@dos:   lda tmp0
        cmp #'2'            ; a 2x: the drive's own media or write-protect error
        bne @bad
        lda #1              ; the try loop's last try
        sta rd_try
@bad:   sec
        rts

; iec_read: read the block in cmdbuf's t/s into (bp). A talker that stalls
; mid-byte (seen on the physical 1541) makes bus_acptr time out; UNTALK under
; ATN frees the drive, so ask again, up to three times.
.if IOSTAT
; IOSTAT: iec_read and iec_read1 live in CODEHI (below)
iec_read := iec_read_i  ; := a label, so it is in kernel.lbl (the py65 tests break on it)
.else
iec_read:
        lda #3
        sta rd_try
@try:   jsr iec_read1
        bcc @ok
        dec rd_try
        bne @redo
        sec
@ok:    rts
@redo:  jsr iec_in_end
        jmp @try

iec_read1:
ts_rd_io:                   ; a geometry module repoints this call (src/mod/d81.s)
        jsr blk_to_ts
        lda #'1'
        jsr cmd_us
        jsr cmd_send
        bcs @e
        jsr cmd_status
        bcs @e
        lda cur_drv
        ldx #2
        jsr iec_in_begin
        bcs @e
        ldy #0
@l:     jsr iec_in_byte
        sta (bp),y
        lda ST
        and #$02
        bne @t              ; timed out: stop waiting byte by byte
        iny
        bne @l
        jsr iec_in_end
        clc
        rts
@t:     jsr iec_in_end
@e:     sec
        rts

.endif
s_bp:   .byte "B-P:2 0"
; iec_write: write (bp) to the block in trk/sct. B-P (its status read: a B-P cut short
; would shift the data) and the data phase are tried up to three times, as a read is:
; nothing is on the disk yet, and a byte lost on the way fails the try loudly
; (iec_out_end) and is flushed from the drive before the next (io_flush). Not when the
; U2 itself lost a byte on the bus: a cut U2 might run
; as a prefix such as "U2:2 0 1", a write to another block, and a retry that then
; succeeds would hide it. Under VICE a cut U2 ran no job (docs/design/iec-failed-send.md),
; but that is one drive model: a lost U2 byte is EIO at once. A U2 that arrived whole
; (only its UNLISTEN not taken), or whose status read then failed on the bus (the
; physical 1541 can go quiet mid-byte), is tried again: the whole write, the same block.
iec_write:
        lda #3
        sta rd_try
@try:   jsr iec_write1
        bcc @r
        dec rd_try
        beq @f              ; carry still set: give up
.if IOSTAT
        inc io_nwretry
        bne @try
        inc io_nwretry+1
.endif
        jmp @try
@f:
.if IOSTAT
        inc io_nwfail
.endif
@r:     rts

iec_write1:
ts_wr_io:                   ; and this one
        jsr blk_to_ts
        ldx #6
@c:     lda s_bp,x
        sta cmdbuf,x
        dex
        bpl @c
        lda #7
        sta cmdlen
        jsr cmd_send
        bcs @e
        jsr cmd_status
        bcs @e
        lda cur_drv
        ldx #2
        jsr iec_out_begin
        bcs @e
        ldy #0
@l:     lda (bp),y
        jsr iec_out_byte
        iny
        bne @l
        jsr iec_out_end     ; a block that did not all arrive is not written
        bcs @e
        lda #'2'
        jsr cmd_us
        jsr cmd_send
        bcc @st
        lda ST
        and #$03
        beq @e              ; every byte arrived (its UNLISTEN, or the LISTEN, not taken):
                            ; the U2 is whole or not sent, so try again, the same block
        lda #1              ; a byte of the U2 lost: it may run cut, no retry
        sta rd_try
        bne @e
@st:    jmp cmd_status      ; a status read that fails on the bus is tried again: the U2
                            ; arrived whole, so the retry writes the same block again
@e:     sec
        rts

; ---- REU ----
reu_setup:                  ; rq_* and bp -> REU registers
        lda bp
        sta REU_C64LO
        lda bp+1
        sta REU_C64HI
        lda #0
        sta REU_LO
        sta REU_LENLO
        sta REU_CTRL
        lda rq_lo
        sta REU_HI
        lda rq_hi
        sta REU_BANK
        lda #1
        sta REU_LENHI
        rts

reu_read:
        jsr reu_setup
        lda #$91
        sta REU_CMD
        clc
        rts

reu_write:
        jsr reu_setup
        lda #$90
        sta REU_CMD
        clc
        rts

; transfer 1 byte (reu_tmp) to/from REU bank A offset 0; Y = command
reu_byte:
        sta REU_BANK
        lda #<reu_tmp
        sta REU_C64LO
        lda #>reu_tmp
        sta REU_C64HI
        lda #0
        sta REU_LO
        sta REU_HI
        sta REU_LENHI
        sta REU_CTRL
        lda #1
        sta REU_LENLO
        sty REU_CMD
        rts

.segment "INIT"
reu_detect:
        lda #0
        sta reu_banks
        ldx #3
@p:     lda pat,x
        sta REU_C64LO,x
        dex
        bpl @p
        ldx #3
@q:     lda REU_C64LO,x
        cmp pat,x
        bne @none
        dex
        bpl @q
        ; keep byte 0 of every bank (the cache header lives there); bufs is free this early
        ldx #127
@sv:    txa
        ldy #$91
        jsr reu_byte
        lda reu_tmp
        sta bufs,x
        dex
        bpl @sv
        ; write bank number into each bank, highest first
        ldx #127
@w:     stx reu_tmp
        txa
        ldy #$90
        jsr reu_byte
        dex
        bpl @w
        ; count banks that read back their own number
        ldx #0
@r:     txa
        ldy #$91
        jsr reu_byte
        cpx reu_tmp
        bne @done
        inx
        cpx #128
        bne @r
@done:  stx reu_banks
        ldx #127
@rs:    lda bufs,x
        sta reu_tmp
        txa
        ldy #$90
        jsr reu_byte
        dex
        bpl @rs
        lda reu_banks
        beq @none
        lda #1
        sta dev_present+1
        lda #FS_C64
        sta dev_type+1
@none:  rts
pat:    .byte $5a, $a5, $3c, $c3

.segment "CODE"
; ---- REU block cache ----
; cdma: A = command ($90 stash, $91 fetch); cd_regs and cd_ctl set
cdma:   pha
        ldx #6
@l:     lda cd_regs,x
        sta REU_C64LO,x
        dex
        bpl @l
        lda cd_ctl
        sta REU_CTRL
        pla
        sta REU_CMD
        rts

; cache_chk: carry clear if rq_dev/rq_lo/rq_hi is a block the cache holds
cache_chk:
        lda cache_ok
        beq @no
        lda rq_dev
        bne @no
        lda rq_hi
        cmp #>CACHE_NBLK
        bcc @yes
        bne @no
        lda rq_lo
        cmp #<CACHE_NBLK
        bcs @no
@yes:   clc
        rts
@no:    sec
        rts

; the block's valid byte is in the REU at bank rd_banks, offset $0100+block
cache_vaddr:
        lda #<reu_tmp
        sta cd_regs
        lda #>reu_tmp
        sta cd_regs+1
        lda rq_lo
        sta cd_regs+2
        lda rq_hi
        clc
        adc #1
        sta cd_regs+3
        lda rd_banks
        sta cd_regs+4
        lda #1
        sta cd_regs+5
        lda #0
        sta cd_regs+6
        rts

cache_valid:                ; -> A = valid byte (Z clear if valid)
        jsr cache_vaddr
        lda #$91
        jsr cdma
        lda reu_tmp
        rts

cache_setvalid:             ; A = 0 or 1
        sta reu_tmp
        jsr cache_vaddr
        lda #$90
        jmp cdma

; the block's data is at page 4+block; bp is the C64 side
cache_page:
        lda bp
        sta cd_regs
        lda bp+1
        sta cd_regs+1
        lda #0
        sta cd_regs+2
        lda rq_lo
        clc
        adc #4
        sta cd_regs+3
        lda rq_hi
        adc rd_banks
        sta cd_regs+4
        lda #0
        sta cd_regs+5
        lda #1
        sta cd_regs+6
        rts

; cache_get: carry clear if the block was fetched from the REU into bp
cache_get:
        jsr cache_chk
        bcs @no
        lda cache_on
        beq @no
        jsr cache_valid
        beq @no
        jsr cache_page
        lda #$91
        jsr cdma
        ldx #0
        jsr cinc
        clc
        rts
@no:    sec
        rts

; cache_put: a block was just read from the bus into bp
cache_put:
        jsr cache_chk
        bcs @r
        ldx #2
        jsr cinc
        jmp cache_wr
@r:     rts

; cache_wr: bp holds the block's current contents; keep the REU copy in step
cache_wr:
        jsr cache_chk
        bcs @r
        jsr cache_page
        lda #$90
        jsr cdma
        lda #1
        jmp cache_setvalid
@r:     rts

; cache_inval: forget the block (the disk's contents are in doubt)
cache_inval:
        jsr cache_chk
        bcs @r
        lda #0
        jmp cache_setvalid
@r:     rts

; cache_err: a bus error on the boot drive (the other drives are not the cache's business)
cache_err:
        lda rq_dev
        bne cinc_r
        ldx #4
        ; fall through
; cinc: count one in the 16-bit counter at c_hit+X, saturating at $ffff
cinc:   inc c_hit,x
        bne cinc_r
        inc c_hit+1,x
        bne cinc_r
        lda #$ff
        sta c_hit,x
        sta c_hit+1,x
cinc_r: rts

; cache_clear: forget every block and write c_hdr as the header
cache_clear:
        lda #0
        sta reu_tmp
        sta cd_regs+2
        sta cd_regs+3
        sta cd_regs+5
        lda #<reu_tmp
        sta cd_regs
        lda #>reu_tmp
        sta cd_regs+1
        lda rd_banks
        sta cd_regs+4
        lda #4              ; header page + three map pages
        sta cd_regs+6
        lda #$80            ; C64 address fixed: fills with the zero byte
        sta cd_ctl
        lda #$90
        jsr cdma
        lda #0
        sta cd_ctl
        ; fall through
; cache_hdr_put: write c_hdr to the REU header
cache_hdr_put:
        lda #<c_hdr
        sta cd_regs
        lda #>c_hdr
        sta cd_regs+1
        lda #0
        sta cd_regs+2
        sta cd_regs+3
        lda rd_banks
        sta cd_regs+4
        lda #CH_LEN
        sta cd_regs+5
        lda #0
        sta cd_regs+6
        lda #$90
        jmp cdma

.segment "INIT"
; cache_attach: before the root is mounted. Reads the disk's label and build id from the bus
; and starts the REU cache empty under them (CACHE=1: keeps it if they match its header).
ca_r:   rts
cache_attach:
        lda #0
        sta cache_ok
        sta cache_on
        sta cd_ctl
        sta ep_done
.if CACHE_DEFAULT = 0
        rts                     ; no cache at all: the bus is all there is
.endif
        lda dev_drive           ; the REU is the root device: nothing to cache
        beq ca_r
        lda reu_banks
        sec
        sbc rd_banks
        cmp #3                  ; the cache's 3 banks sit above the RAM disk
        bcc ca_r
        lda #0
        ldx #<BAM_BLOCK
        ldy #>BAM_BLOCK
        jsr bread               ; cache_ok is clear: from the bus
        bcs ca_r
        ldx #15                 ; the label tells disks apart even when the build id cannot
        ldy #BAM_LABEL+15
@lb:    lda (bp),y
        sta c_hdr+8,x
        dey
        dex
        bpl @lb
        lda #0
        ldx #<SB_BLOCK
        ldy #>SB_BLOCK
        jsr bread
        bcs ca_r
        ldy #3
@m:     lda cmagic,y
        sta c_hdr,y
        dey
        bpl @m
        ldx #3
        ldy #SB_BUILD_ID+3
@i:     lda (bp),y
        sta c_hdr+4,x
        dey
        dex
        bpl @i
        lda c_hdr+4             ; no id: a disk the cache cannot vouch for
        ora c_hdr+5
        ora c_hdr+6
        ora c_hdr+7
        beq ca_r
        lda #<c_rd
        sta cd_regs
        lda #>c_rd
        sta cd_regs+1
        lda #0
        sta cd_regs+2
        sta cd_regs+3
        sta cd_regs+6
        lda rd_banks
        sta cd_regs+4
        lda #CH_LEN
        sta cd_regs+5
        lda #$91
        jsr cdma
.if CACHE_DEFAULT <> 2
        ldx #CH_LEN-1
@c:     lda c_rd,x
        cmp c_hdr,x
        bne @fmt
        dex
        bpl @c
        bmi @ok
.endif
@fmt:   jsr cache_clear
@ok:    lda #1
        sta cache_ok
        sta cache_on
        jmp cache_wr            ; the superblock (bp) goes in

.segment "CODEHI"            ; cold: cache epoch and the cache syscall
; cache_epoch: the first write to the boot drive in a boot. Gives the disk a new build id
; (and the cache header the same), so a copy of the disk that was not written by this
; boot, such as the pristine image mounted again, no longer matches the cache.
; Carry set if the superblock could not be changed (the write must then not go ahead).
cache_epoch:
        lda #1
        sta ep_done
        lda #0
        ldx #<SB_BLOCK
        ldy #>SB_BLOCK
        jsr bread
        bcs @r
        ldy #SB_BUILD_ID
        lda $dc04               ; free-running timers stand in for a random number
        ora #1                  ; and the id always changes
        eor (bp),y
        sta (bp),y
        sta c_hdr+4
        iny
        lda (bp),y
        eor $dc05
        sta (bp),y
        sta c_hdr+5
        iny
        lda (bp),y
        eor $dd04
        sta (bp),y
        sta c_hdr+6
        iny
        lda (bp),y
        eor $dd05
        sta (bp),y
        sta c_hdr+7
        jsr bwrite              ; the superblock; ep_done is set, so no recursion
        bcs @r
        jmp cache_hdr_put
@r:     lda #0                  ; not done: the next write tries again (until then nothing
        sta ep_done             ; is written, so the disk still matches the cache)
        sec
        rts

; su_check: carry set, A = EPERM unless the caller is root (A and X are preserved otherwise)
su_check:
        pha
        txa
        pha
        ldx cur
        lda p_uid,x
        bne @no
        pla
        tax
        pla
        clc
        rts
@no:    pla
        tax
        pla
        lda #EPERM
        sec
        rts

; sys_cache(A = op, r0 = buf): 0 = status into buf: state (0 none, 1 off, 2 on), hits,
; bus reads, bus errors (16 bits each); 1 = off, 2 = on, 3 = flush;
; 4 = load the kernel module at r0 -> A = slot, 5 = unload slot X, 6 = list modules into r0
sys_cache:
        cmp #4
        bcc @cache
        beq @mload              ; 4: load the module at r0 (root only)
        cmp #6
        beq @mlist              ; 6: list the modules into r0 (12 bytes)
        bcs @ej
        jsr su_check            ; 5: unload the module in slot X (root only)
        bcs @su
        txa
        jmp mod_unload
@mload: jsr su_check
        bcs @su
        jmp mod_load
@su:    rts

@mlist: jmp mod_list
; 7, 8, 9 (root only): the eject module's (src/mod/eject.s); ejv is its entry, cbm_none until it is loaded
@ej:    cmp #10
        bcs @inval
        jsr su_check
        bcs @su
        pha
        jsr bflush_all          ; nothing changed may be left for a disk that goes out
        pla
        bcs @eio
        jmp ejv
@eio:   lda #EIO
        rts
@cache: cmp #0
        beq @stat
        ldx ejected             ; the cache is the root while the disk is out: no off, no flush
        bne @busy
        ldx cache_ok
        beq @nodev
        cmp #3
        beq @flush
        and #1                  ; 1 -> 1 (off), 2 -> 0
        eor #1
        sta cache_on
        clc
        rts
@flush: jmp cache_clear_c
@busy:  lda #EBUSY
        sec
        rts
@stat:  ldx #0
        lda cache_ok
        beq @st
        inx
        lda cache_on
        beq @st
        inx
@st:    txa
        ldy #0
        sta (r0),y
        ldx #0
@cp:    lda c_hit,x
        iny
        sta (r0),y
        inx
        cpx #6
        bne @cp
        clc
        rts
@inval: lda #EINVAL
        sec
        rts
@nodev: lda #ENODEV
        sec
        rts
; rgate: from `enter` while the boot disk is out. A call that would write it sleeps here until
; the disk is back (cache op 8 wakes CH_ROOT), then the check is redone from the top: nothing is
; held across the sleep but the call's own arguments (r0 and r1 are saved with the process; k_a
; and k_x go on the stack). Gate kind in the call's record (jtab.s): 1 write(fd), 2 open(flags),
; 3 a path call. The target is where the path's parent directory is (a mount point cannot be
; unlinked, renamed or made again), so a write to /tmp or a data disk goes straight through.
rgate:  lda records,x
        beq @r
        pha                     ; kind
        txa
        pha                     ; the call's slot, for enter
        cli
@t:     lda ejected
        beq @d
        tsx
        lda $0102,x             ; kind
        cmp #1
        bne @o
        lda k_a
        jsr fd_get
        bcs @d
        lda f_type,x
        cmp #FT_FILE
        bne @d
        lda f_dev,x
        bne @d
        beq @w
@o:     cmp #2
        bne @p
        lda k_a
        and #(O_WRONLY | O_RDWR | O_CREAT | O_TRUNC)
        beq @d
@p:     jsr set_pp_r0
        jsr nameiparent
        bcs @d
        lda nm_dev
        bne @d
@w:     lda k_a
        pha
        lda k_x
        pha
        lda #CH_ROOT
        jsr block_on
        pla
        sta k_x
        pla
        sta k_a
        jmp @t
@d:     pla
        tax
        pla
@r:     rts

.segment "DATA"
ejv:    jmp cbm_none
.segment "CODE"
cache_clear_c:
        jsr cache_clear
        clc
        rts

.if IOSTAT
.segment "CODEHI"
.macro inc16 v
        inc v
        bne :+
        inc v+1
:
.endmacro

.macro io_cap
        lda ST
        sta io_lst
        lda iec_io_n
        sta io_lwn
.endmacro

; iec_read: as the IOSTAT=0 build, plus the counters and the last-event record
iec_read_i:
        inc16 io_nread
        lda #3
        sta rd_try
@try:   jsr iec_read1_i
        bcc @ok
        lda trk
        sta io_ltrk
        lda sct
        sta io_lsct
        lda #4
        sec
        sbc rd_try
        sta io_ltry
        dec rd_try
        bne @redo
        inc16 io_nfail
        sec
@ok:    rts
@redo:  inc16 io_nretry
        jsr iec_in_end
        jmp @try

iec_read1_i:
ts_rd_io:                   ; a geometry module repoints this call (src/mod/d81.s)
        jsr blk_to_ts
        lda #'1'
        jsr cmd_us
        jsr cmd_send
        bcs @e
        jsr cmd_status
        bcs @e
        lda cur_drv
        ldx #2
        jsr iec_in_begin
        bcs @e
        ldy #0
@l:     jsr iec_in_byte
        sta (bp),y
        lda ST
        and #$02
        bne @t
        iny
        bne @l
        lda ST              ; byte 256 should carry EOI
        and #$40
        bne @z
        inc16 io_neoi
@z:     jsr iec_in_end
        clc
        rts
@t:     sty io_lidx          ; the record is written here, at the timeout, and a later good try leaves it
        io_cap
        jsr iec_in_end      ; UNTALK reuses io_n and ST, so capture first
        sec
        rts
@e:     lda #$ff            ; failed before the data
        sta io_lidx
        io_cap
        sec
        rts
.endif
