; cbm.km: the CBM DOS filesystem (normal Commodore disks on drives 9-11) as a kernel module.
;
; A CBM disk mounted with mount() shows up as one flat directory. Reading uses raw sectors
; through the block cache: the directory chain on track 18 and each file's track/sector chain.
; Writing, scratching and renaming go through the drive's own DOS (so its BAM stays right);
; afterwards the cache for that drive is dropped. Pseudo inodes: 1 = the root directory,
; k+2 = directory entry k.
;
; The resident part (src/kernel/cbm.s: mount, umount, mntinfo, diskio, and ten jmp stubs
; at cbmv) loads this module the first time a CBM disk is mounted; init fills the
; vectors. fini refuses: once loaded it stays (a CBM mount may be using it).
.include "../kernel/k.inc"
.include "../kernel/uci.inc"
.include "kexp.inc"

.segment "HEADER"
        jmp init
        jmp fini
        .word KAPI_HASH
        .byte $11               ; class 1: filesystem; high nibble = name id for `mod ls` (the table is in src/bin/mod.s)

.segment "BSS"
cb_t:    .res 1
cb_s:    .res 1
cb_k:    .res 1
cb_e:    .res 1
cb_n:    .res 2         ; bytes copied
cb_lim:  .res 1         ; last valid offset + 1 in this sector (0 = 256)
cb_cnt:  .res 1
nbuf:    .res 16
mw_dev:  .res 1

.segment "CODE"
; init is refused unless the kernel is loading the module (mod_busy): the file is a CX image
; like any program, and running it (`/lib/km/cbm`) would point the vectors at memory that is
; freed when that process exits. A second copy is refused too (cbm_up).
init:   lda mod_busy
        beq @no
        lda cbm_up
        bne @no
        ldx #0                  ; point the resident jmp stubs (3 bytes each) at our routines
        ldy #1
@l:     lda vtab,x
        sta cbmv,y
        lda vtab+1,x
        sta cbmv+1,y
        iny
        iny
        iny
        inx
        inx
        cpx #20
        bne @l
        lda #1
        sta cbm_up
        clc
        rts
@no:    lda #EBUSY
        sec
        rts

fini:   lda #EBUSY
        sec
        rts

; ---------------------------------------------------------------------
; dir_entry: A = k -> bp/Y = that 32-byte entry; carry set if past the end
dir_entry:
        sta cb_k
        lda #18
        sta cb_t
        lda #1
        sta cb_s
        lda cb_k
        lsr a
        lsr a
        lsr a
        sta cb_cnt          ; sectors to skip
@w:     jsr rd_sec
        bcs @r
        lda cb_cnt
        beq @here
        dec cb_cnt
        ldy #0
        lda (bp),y
        beq @end
        sta cb_t
        iny
        lda (bp),y
        sta cb_s
        jmp @w
@here:  lda cb_k
        and #7
        asl a
        asl a
        asl a
        asl a
        asl a
        tay
        clc
        rts
@end:   sec
@r:     rts

; rd_sec: read sector cb_t/cb_s of ci_dev -> bp
rd_sec: lda cb_t
        ldx cb_s
        jsr ts_block
        lda ci_dev
        jmp bread

; valid: entry at bp/Y is a closed SEQ, PRG or USR file -> carry clear
valid:  sty tmp1
        iny
        iny
        lda (bp),y
        ldy tmp1
        tax
        bpl @no
        txa
        and #7
        beq @no
        cmp #4
        bcs @no
        clc
        rts
@no:    sec
        rts

; name_of: entry at bp/Y -> nbuf (ASCII, NUL-padded to 16, max 14 chars)
name_of:
        ldx #0
@l:     lda #0
        cpx #NAME_MAX
        bcs @z
        sty tmp1
        tya
        clc
        adc #5
        stx tmp0
        adc tmp0
        tay
        lda (bp),y
        ldy tmp1
        cmp #$a0
        bne @cv
        lda #0
        beq @z
@cv:    jsr to_ascii
        bne @z
        lda #'?'
@z:     sta nbuf,x
        inx
        cpx #16
        bne @l
        ; stop at the first padding byte
        ldx #0
@s:     lda nbuf,x
        beq @pad
        inx
        cpx #16
        bne @s
        rts
@pad:   lda #0
@p:     sta nbuf,x
        inx
        cpx #16
        bne @p
        rts

; cbm_iget: ci_dev/ci_ino set -> ci synthesized from the directory
cbm_iget:
        ldx #CI_SIZE-1
        lda #0
@z:     sta ci,x
        dex
        bpl @z
        lda #1
        sta ci+I_NLINK
        lda ci_ino
        cmp #ROOT_INO
        bne @file
        lda #T_DIR
        sta ci+I_TYPE
        clc
        rts
@file:  sec
        sbc #2
        jsr dir_entry
        bcs @noent
        jsr valid
        bcs @noent
        lda #T_FILE
        sta ci+I_TYPE
        iny
        iny
        iny
        lda (bp),y          ; first track
        sta ci+I_DIRECT
        iny
        lda (bp),y          ; first sector
        sta ci+I_DIRECT+1
        ; size ~ blocks * 254 = blocks*256 - blocks*2
        tya
        clc
        adc #26
        tay
        lda (bp),y
        sta tmp0            ; blocks lo
        iny
        lda (bp),y
        sta tmp1            ; blocks hi
        lda #0
        sta ci+I_SIZE
        lda tmp0
        sta ci+I_SIZE+1
        lda tmp1
        sta ci+I_SIZE+2
        asl tmp0
        rol tmp1            ; blocks*2 (fits: < 1366)
        lda ci+I_SIZE
        sec
        sbc tmp0
        sta ci+I_SIZE
        lda ci+I_SIZE+1
        sbc tmp1
        sta ci+I_SIZE+1
        lda ci+I_SIZE+2
        sbc #0
        sta ci+I_SIZE+2
        clc
        rts
@noent: lda #ENOENT
        sec
        rts

; cbm_lookup: ci = root, fs_name -> A = pseudo inode (Z set if none)
cbm_lookup:
        lda #0
        sta cb_k
        lda #18
        sta cb_t
        lda #1
        sta cb_s
@sec:   jsr rd_sec
        bcs @none
        lda #0
        sta cb_e
@ent:   lda cb_e
        asl a
        asl a
        asl a
        asl a
        asl a
        tay
        jsr valid
        bcs @next
        jsr name_of
        ldx #0
@c:     lda nbuf,x
        cmp fs_name,x
        bne @next
        inx
        cpx #15
        bne @c
        lda cb_k
        clc
        adc #2
        rts
@next:  inc cb_k
        inc cb_e
        lda cb_e
        cmp #8
        bne @ent
        ldy #0
        lda (bp),y
        beq @none
        sta cb_t
        iny
        lda (bp),y
        sta cb_s
        jmp @sec
@none:  lda #0
        rts

; ---------------------------------------------------------------------
; cbm_read: open-file entry sb6 (t/s/offset in f_pos0/1/2, t = 0 at EOF),
; r0 = buffer, r1 = count -> r1 = bytes read
cbm_read:
        lda #0
        sta cb_n
        sta cb_n+1
        ldx sb6
        lda f_dev,x
        sta ci_dev
@loop:  lda cb_n
        cmp r1
        lda cb_n+1
        sbc r1+1
        bcc *+5
        jmp @done
        ldx sb6
        lda f_pos0,x
        bne *+5
        jmp @done
        sta cb_t
        lda f_pos1,x
        sta cb_s
        jsr rd_sec
        bcs @done
        ldy #0
        lda (bp),y
        bne @full
        iny
        lda (bp),y
        clc
        adc #1              ; last sector: valid up to link_s
        jmp @lim
@full:  lda #0              ; 256
@lim:   sta cb_lim
        ldx sb6
        lda f_pos2,x
        cmp cb_lim
        bne @copy
        ; sector used up: follow the link
        ldy #0
        lda (bp),y
        sta f_pos0,x
        iny
        lda (bp),y
        sta f_pos1,x
        lda #2
        sta f_pos2,x
        jmp @loop
@copy:  ; one byte at a time (the 1541 is the bottleneck, not this loop)
        tay
        lda (bp),y
        pha
        lda r0
        clc
        adc cb_n
        sta p1
        lda r0+1
        adc cb_n+1
        sta p1+1
        pla
        ldy #0
        sta (p1),y
        inc cb_n
        bne @i
        inc cb_n+1
@i:     ldx sb6
        inc f_pos2,x
        lda f_pos2,x
        cmp cb_lim
        bne @copy2
        jmp @loop
@copy2: ; keep copying from the same sector while there is room
        lda cb_n
        cmp r1
        lda cb_n+1
        sbc r1+1
        bcs @done
        lda f_pos2,x
        jmp @copy
@done:  lda cb_n
        sta r1
        lda cb_n+1
        sta r1+1
        clc
        rts

; cbm_readdir: open-file entry sb6 (dir t/s/entry in f_pos0/1/2, k in
; f_pipe) -> 16-byte entries {ino, name[15]} into r0, up to r1 bytes
cbm_readdir:
        lda #0
        sta cb_n
        sta cb_n+1
        ldx sb6
        lda f_dev,x
        sta ci_dev
@loop:  lda cb_n
        clc
        adc #16
        tay
        lda cb_n+1
        adc #0
        cmp r1+1
        bcc @room
        beq *+5
        jmp @done
        cpy r1
        beq @room
        bcc *+5
        jmp @done
@room:  ldx sb6
        lda f_pos0,x
        bne *+5
        jmp @done
        sta cb_t
        lda f_pos1,x
        sta cb_s
        jsr rd_sec
        bcs @done
        ldx sb6
        lda f_pos2,x
        asl a
        asl a
        asl a
        asl a
        asl a
        tay
        sty cb_e
        jsr valid
        bcs @skip
        ldy cb_e
        jsr name_of
        ; emit {k+2, name}
        lda r0
        clc
        adc cb_n
        sta p1
        lda r0+1
        adc cb_n+1
        sta p1+1
        ldx sb6
        lda f_pipe,x
        clc
        adc #2
        ldy #0
        sta (p1),y
        ldx #0
@cp:    lda nbuf,x
        iny
        sta (p1),y
        inx
        cpx #15
        bne @cp
        lda cb_n
        clc
        adc #16
        sta cb_n
        bcc @skip
        inc cb_n+1
@skip:  ldx sb6
        inc f_pipe,x
        inc f_pos2,x
        lda f_pos2,x
        cmp #8
        beq *+5
        jmp @loop
        lda #0
        sta f_pos2,x
        ldy #0
        lda (bp),y
        sta f_pos0,x
        iny
        lda (bp),y
        sta f_pos1,x
        jmp @loop
@done:  lda cb_n
        sta r1
        lda cb_n+1
        sta r1+1
        clc
        rts

; ---------------------------------------------------------------------
; DOS commands
; dosc: A = a name's character -> its PETSCII; carry set (A = EINVAL) for one the DOS would not
; take as itself in a command: * and ? (also what { } ~ and ` become) match other files, and
; , : = or a control character end the name. S0: would then scratch files nobody named.
dosc:   jsr to_petscii
        cmp #$20
        bcc @b
        cmp #'*'
        beq @b
        cmp #','
        beq @b
        cmp #':'
        beq @b
        cmp #'='
        beq @b
        cmp #'?'
        clc
        bne dosc_r
@b:     lda #EINVAL
        sec
dosc_r: rts

; cmd_name: append fs_name (as PETSCII) to cmdbuf; carry set (A = EINVAL): dosc refused it
cmd_name:
        ldx #0
@l:     lda fs_name,x
        beq @r
        jsr dosc
        bcs dosc_r
        ldy cmdlen
        sta cmdbuf,y
        inc cmdlen
        inx
        cpx #15
        bne @l
@r:     clc
        rts

cmd_str:                    ; append the 0-terminated string at p1
        ldy #0
@l:     lda (p1),y
        beq @r
        ldx cmdlen
        sta cmdbuf,x
        inc cmdlen
        iny
        bne @l
@r:     rts

; cbm_scratch: A = dev, fs_name = file
cbm_scratch:
        pha
        lda #0
        sta cmdlen
        lda #<s_scr
        sta p1
        lda #>s_scr
        sta p1+1
        jsr cmd_str
        jsr cmd_name
        bcs @bad
        pla
        pha
        jsr iec_command
        pla
        php
        jsr binval
        plp
        bcc @r
        lda #EIO
@r:     rts
@bad:   pla                 ; the name is refused: nothing was sent
        lda #EINVAL
        sec
        rts

; cbm_rename: A = dev, fs_name2 = old, fs_name = new
.import fs_name2
cbm_rename:
        pha
        lda #0
        sta cmdlen
        lda #<s_ren
        sta p1
        lda #>s_ren
        sta p1+1
        jsr cmd_str
        jsr cmd_name
        bcs @bad
        lda #'='
        ldx cmdlen
        sta cmdbuf,x
        inc cmdlen
        ; old name
        ldx #0
@l:     lda fs_name2,x
        beq @e
        jsr dosc
        bcs @bad
        ldy cmdlen
        sta cmdbuf,y
        inc cmdlen
        inx
        cpx #15
        bne @l
@e:     pla
        pha
        jsr iec_command
        pla
        php
        jsr binval
        plp
        bcc @r
        lda #EIO
@r:     rts
@bad:   pla                 ; the name is refused: nothing was sent
        lda #EINVAL
        sec
        rts

; cbm_open_write: A = dev, fs_name = file -> A = logical file number
; (replaces an existing file of that name)
cbm_open_write:
        sta mw_dev
        tax
        lda w_busy,x
        beq @free
        lda #EMFILE
        sec
        rts
@free:  lda mw_dev
        jsr cbm_scratch
        bcc @go
        cmp #EINVAL
        beq @x              ; (carry set) a name the DOS would read as more
@go:    ; "0:name,s,w"
        lda #0
        sta cmdlen
        lda #<s_w0
        sta p1
        lda #>s_w0
        sta p1+1
        jsr cmd_str
        jsr cmd_name
        lda #<s_w1
        sta p1
        lda #>s_w1
        sta p1+1
        jsr cmd_str
        lda #<cmdbuf
        sta p4
        lda #>cmdbuf
        sta p4+1
        ldy cmdlen
        ldx mw_dev
        lda dev_drive,x
        ldx #3              ; secondary address 3; the caller's handle is 20+dev
        jsr iec_ch_open
        bcs @err
        lda mw_dev
        .import iec_status
        jsr iec_status
        bcs @err2
        ldx mw_dev
        lda #1
        sta w_busy,x
        lda mw_dev
        clc
        adc #20
        clc
@x:     rts
@err2:  ldx mw_dev
        lda dev_drive,x
        ldx #3
        jsr iec_ch_close
@err:   lda mw_dev
        jsr binval
        lda #EIO
        sec
        rts

; cbm_write: entry sb6 (f_pipe = lfn), r0/r1 -> r1 written
cbm_write:
        ldx sb6
        lda f_pipe,x
        sec
        sbc #20             ; handle = 20 + device
        tax
        lda dev_drive,x
        ldx #3
        jsr iec_out_begin
        bcs @e
        lda r0
        sta p1
        lda r0+1
        sta p1+1
        lda r1
        sta cb_n
        lda r1+1
        sta cb_n+1
@l:     lda cb_n
        ora cb_n+1
        beq @d
        ldy #0
        lda (p1),y
        jsr iec_out_byte
        inc p1
        bne @c
        inc p1+1
@c:     lda cb_n
        bne @dl
        dec cb_n+1
@dl:    dec cb_n
        jmp @l
@d:     jmp iec_out_end     ; carry set (A = EIO) if a byte did not arrive
@e:     lda #EIO
        sec
        rts

; cbm_wclose: A = lfn (20+dev). Finish the DOS file.
cbm_wclose:
        sec
        sbc #20
        pha                 ; the device
        tax
        lda dev_drive,x
        ldx #3
        jsr iec_ch_close
        pla
        tax
        lda #0
        sta w_busy,x
        txa
        jmp binval

; cbm_fsinfo: A = dev -> X/Y = free blocks (from the BAM)
cbm_fsinfo:
        sta ci_dev
        lda #18
        sta cb_t
        lda #0
        sta cb_s
        jsr rd_sec
        bcs @r
        lda #0
        sta cb_n
        sta cb_n+1
        ldy #4
@l:     cpy #4*18           ; skip the directory track
        beq @n
        lda (bp),y
        clc
        adc cb_n
        sta cb_n
        bcc @n
        inc cb_n+1
@n:     iny
        iny
        iny
        iny
        cpy #4*36
        bne @l
        ldx cb_n
        ldy cb_n+1
        clc
@r:     rts


.segment "RODATA"
vtab:   .word cbm_iget, cbm_lookup, cbm_read, cbm_readdir, cbm_open_write
        .word cbm_write, cbm_wclose, cbm_scratch, cbm_rename, cbm_fsinfo
s_scr:  .byte "S0:", 0
s_ren:  .byte "R0:", 0
s_w0:   .byte "0:", 0
s_w1:   .byte ",S,W", 0
