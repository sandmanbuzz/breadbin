; Breadbin files: open-file table, descriptors, pipes, file syscalls
.include "k.inc"
.include "uci.inc"

.importzp fb, pp
.import fs_name2, nm_dev, nm_ino, dl_off, f_done, dir_put, sb_ok
.import fs_count_inodes, sb_ninodes, mnt_ino, mnt_active, p_pslot
.import s_dot, s_dotdot, sb_nblocks_lo, sb_nblocks_hi

.segment "BSS"
f_type:  .res NFILE
f_ref:   .res NFILE
f_flags: .res NFILE
f_dev:   .res NFILE
f_ino:   .res NFILE
f_pos0:  .res NFILE
f_pos1:  .res NFILE
f_pos2:  .res NFILE
f_pipe:  .res NFILE
pi_used: .res NPIPE
pi_page: .res NPIPE
pi_r:    .res NPIPE
pi_w:    .res NPIPE
pi_n:    .res NPIPE
pi_rd:   .res NPIPE     ; open read ends
pi_wr:   .res NPIPE     ; open write ends
con_file: .res 1
of_flags: .res 1
of_fd:   .res 1
of_dev:  .res 1
of_ino:  .res 1
of_x:    .res 1
ou_t:    .res 1
rn_ino:  .res 1
rn_type: .res 1
rn_od:   .res 1
rn_opi:  .res 1
rn_npi:  .res 1
rn_ex:   .res 1
pbuf:    .res CWDLEN+16
pb_len:  .res 1
.export pbuf, build_path
.import cbm_read, cbm_readdir, cbm_open_write, cbm_write, cbm_wclose
.import cbm_scratch, cbm_rename, cbm_fsinfo
.import uci_read, uci_write, uci_open, uci_create, uci_release, uci_fsinfo
.import uci_mkdir, uci_rmdir, uci_unlink, uci_rename, uci_size
.export of_flags, open_exists, is_dot
.export set_pp_r0

.segment "INIT"
file_init:
        ldx #NFILE-1
        lda #FT_FREE
@l:     sta f_type,x
        dex
        bpl @l
        ldx #NPIPE-1
        lda #0
@p:     sta pi_used,x
        dex
        bpl @p
        jsr oft_alloc
        stx con_file
        lda #FT_CON
        sta f_type,x
        lda #O_RDWR
        sta f_flags,x
        lda #0
        sta f_ref,x
        rts

; oft_alloc -> X = free entry (ref 1, pos 0), carry set if table full
.segment "CODE"
oft_alloc:
        ldx #NFILE-1
@l:     lda f_type,x
        beq @f
        dex
        bpl @l
        lda #EMFILE
        sec
        rts
@f:     lda #1
        sta f_ref,x
        lda #0
        sta f_pos0,x
        sta f_pos1,x
        sta f_pos2,x
        sta f_flags,x
        lda #FT_NULL        ; placeholder so it counts as used
        sta f_type,x
        clc
        rts

; oft_free: carry set (A = EMFILE) if no open-file entry is free; takes nothing
oft_free:
        ldx #NFILE-1
@l:     lda f_type,x
        beq @f
        dex
        bpl @l
        lda #EMFILE
        sec
        rts
@f:     clc
        rts

; oft_ref: X = entry, ref++
oft_ref:
        inc f_ref,x
        rts

; oft_unref: A = entry. Drops a reference; frees the entry at zero.
; Uses only ou_t and A/X/Y.
oft_unref:
        tax
        dec f_ref,x
        bne @r
        lda f_type,x
        cmp #FT_PIPER
        beq @pr
        cmp #FT_CBMW
        bne @npw
        lda #FT_FREE
        sta f_type,x
        lda f_pipe,x
        jmp cbm_wclose
@npw:   cmp #FT_PIPEW
        bne @free
        ldy f_pipe,x
        lda pi_wr,y
        sec
        sbc #1
        sta pi_wr,y
        jmp @pclose
@pr:    ldy f_pipe,x
        lda pi_rd,y
        sec
        sbc #1
        sta pi_rd,y
@pclose:
        lda #FT_FREE
        sta f_type,x
        sty ou_t
        tya
        ora #CH_PIPE
        jsr wakeup
        ldy ou_t
        lda pi_rd,y
        ora pi_wr,y
        bne @r
        lda #0
        sta pi_used,y
        lda pi_page,y
        ldy #1
        jmp page_free
@free:  jsr uci_release   ; a UCI file: its path slot and host handle (keeps X)
        lda #FT_FREE
        sta f_type,x
@r:     rts

; fd_slot: A = fd -> X = index into p_fd (cur*8 + fd); carry set if fd bad
fd_slot:
        cmp #NFD
        bcs @bad
        sta tmp0
        lda cur
        asl a
        asl a
        asl a
        ora tmp0
        tax
        clc
        rts
@bad:   sec
        rts

; fd_get: A = fd -> X = open-file entry; carry set (A = EBADF) if bad
fd_get:
        jsr fd_slot
        bcs @bad
        lda p_fd,x
        cmp #$ff
        beq @bad
        tax
        clc
        rts
@bad:   lda #EBADF
        sec
        rts

; fd_alloc -> A = lowest free fd of cur, X = p_fd index
fd_alloc:
        lda #0
@l:     pha
        jsr fd_slot
        pla
        ldy p_fd,x
        cpy #$ff
        beq @f
        clc
        adc #1
        cmp #NFD
        bne @l
        lda #EMFILE
        sec
        rts
@f:     clc
        rts

; install: X = open-file entry -> A = new fd of cur (entry freed on error)
fd_install:
        stx of_x
        jsr fd_alloc
        bcs @e
        pha
        lda of_x
        sta p_fd,x
        pla
        clc
        rts
@e:     pha
        lda of_x
        jsr oft_unref
        pla
        sec
        rts

; ---------------------------------------------------------------------
; open(r0 = path, A = flags) -> A = fd
sys_open:
        sta of_flags
        jsr namei_r0
        bcc @exists
        cmp #ENOENT
        bne @err
        lda of_flags
        and #O_CREAT
        bne @create
        lda #ENOENT
@err:   sec
        rts
@pe:    tax                 ; the error, not the new inode number pushed above
        pla
        txa
        sec
        rts
@create:
        jsr nameiparent
        bcs @err
        ldx nm_dev
        lda dev_type,x
        beq @c64c
        bpl @cbmc
        jmp uci_create
@cbmc:  jmp cbm_create
@c64c:  jsr oft_free        ; no free open-file entry: fail before anything is created
        bcs @err
        lda nm_dev
        sta of_dev
        lda nm_ino
        sta of_ino
        lda nm_dev
        ldx #T_FILE
        jsr ialloc
        bcs @err
        pha
        lda of_dev
        ldx of_ino
        jsr iget
        bcs @pe
        pla
        pha
        jsr dir_add
        bcs @pe
        pla
        sta nm_ino
        lda of_dev
        sta nm_dev
@exists:
:                           ; open_exists: uci_create comes back here
        lda nm_dev
        ldx nm_ino
        jsr iget
        bcs @err
        ldx nm_dev
        lda dev_type,x
        beq @c64o
        bmi @c64o
        jmp cbm_open
@c64o:  jsr oft_alloc
        bcs @err
        lda nm_dev
        sta f_dev,x
        lda nm_ino
        sta f_ino,x
        lda of_flags
        sta f_flags,x
        ldy nm_dev
        lda dev_type,y
        bpl @nu
        jsr uci_open        ; path slot, host handle; X = the entry
        bcc @nu
        pha
        txa
        jsr oft_unref
        pla
        sec
        rts
@nu:
        lda ci+I_TYPE
        cmp #T_DIR
        beq @dir
        cmp #T_CHR
        beq @chr
        ; regular file
        lda #FT_FILE
        sta f_type,x
        lda of_flags
        and #O_TRUNC
        beq @inst
        lda of_flags
        and #(O_WRONLY | O_RDWR)
        beq @inst
        stx of_x
        jsr itrunc
        jsr iput
        ldx of_x
        jmp @inst
@dir:   lda of_flags
        and #(O_WRONLY | O_RDWR)
        beq @dok
        txa
        jsr oft_unref
        lda #EISDIR
        sec
        rts
@dok:   lda #FT_DIR
        sta f_type,x
        jmp @inst
@chr:   lda ci+I_MAJOR
        cmp #MAJ_CON
        beq @con
        lda #FT_NULL
        sta f_type,x
        jmp @inst
@con:   lda #FT_CON
        sta f_type,x
@inst:  jmp fd_install

open_exists = :-
; isatty(A = fd): carry clear if fd is the console
.export sys_isatty
sys_isatty:
        jsr fd_get
        bcs @r
        lda f_type,x
        cmp #FT_CON
        beq @y
        lda #EINVAL
        sec
@r:     rts
@y:     clc
        rts

; ---- open() on a CBM DOS disk ----
; cbm_open: existing entry (ci loaded, fs_name = its name)
cbm_open:
        lda of_flags
        and #O_APPEND
        beq @na
        lda #EINVAL
        sec
        rts
@na:    lda ci+I_TYPE
        cmp #T_DIR
        beq @dir
        lda of_flags
        and #(O_WRONLY | O_RDWR)
        bne cbm_create      ; writing replaces the file
        jsr oft_alloc
        bcs @r
        lda #FT_FILE
        sta f_type,x
        lda ci+I_DIRECT
        sta f_pos0,x        ; first track/sector, data from offset 2
        lda ci+I_DIRECT+1
        sta f_pos1,x
        lda #2
        sta f_pos2,x
        jmp @fin
@dir:   lda of_flags
        and #(O_WRONLY | O_RDWR)
        beq @rd
        lda #EISDIR
        sec
@r:     rts
@rd:    jsr oft_alloc
        bcs @r
        lda #FT_DIR
        sta f_type,x
        lda #18
        sta f_pos0,x
        lda #1
        sta f_pos1,x
        lda #0
        sta f_pos2,x
        sta f_pipe,x
@fin:   lda nm_dev
        sta f_dev,x
        lda nm_ino
        sta f_ino,x
        lda of_flags
        sta f_flags,x
        jmp fd_install

; cbm_create: new or replaced file, fs_name on device nm_dev
cbm_create:
        lda of_flags
        and #O_APPEND
        beq @na
        lda #EINVAL
        sec
        rts
@na:    lda nm_dev
        jsr cbm_open_write
        bcs @r
        pha
        jsr oft_alloc
        pla
        bcs @nofile
        sta f_pipe,x
        lda #FT_CBMW
        sta f_type,x
        lda nm_dev
        sta f_dev,x
        lda #O_WRONLY
        sta f_flags,x
        jmp fd_install
@nofile:
        jsr cbm_wclose
        lda #EMFILE
        sec
@r:     rts

; close(A = fd)
sys_close:
        jsr fd_slot
        bcs @bad
        lda p_fd,x
        cmp #$ff
        beq @bad
        tay
        lda #$ff
        sta p_fd,x
        ldx #0                  ; a file written through this fd: its blocks go out now
        lda f_type,y
        cmp #FT_FILE
        bne @nf
        lda f_flags,y
        and #(O_WRONLY | O_RDWR)
        tax
@nf:    txa
        pha
        tya
        jsr oft_unref
        pla
        beq @ok
        jmp bflush_all          ; carry set (A = EIO) if a write-back failed
@ok:    clc
        rts
@bad:   lda #EBADF
        sec
        rts

; read(A = fd, r0 = buf, r1 = len) -> r1 = count
sys_read:
        jsr fd_get
        bcs @r
        stx sb6
        lda f_flags,x
        and #3
        cmp #O_WRONLY
        beq @bad
        lda f_type,x
        cmp #FT_FILE
        beq @file
        cmp #FT_DIR
        beq @file
        cmp #FT_CON
        bne @n1
        jmp con_read
@n1:    cmp #FT_PIPER
        bne *+5
        jmp pipe_read
        cmp #FT_NULL
        bne @bad
        lda #0
        sta r1
        sta r1+1
        clc
@r:     rts
@bad:   lda #EBADF
        sec
        rts
@file:  ldy f_dev,x
        lda dev_type,y
        beq @c64r
        bpl @cbmr
        jmp uci_read
@cbmr:  lda f_type,x
        cmp #FT_DIR
        bne @cf
        jmp cbm_readdir
@cf:    jmp cbm_read
@c64r:  jsr file_setup
        bcs @r
        jsr fs_read
        bcs @r
        jmp file_done

; file_setup: X = entry -> ci loaded, f_off = pos, fb = r0, f_cnt = r1
file_setup:
        lda f_pos0,x
        sta f_off
        lda f_pos1,x
        sta f_off+1
        lda f_pos2,x
        sta f_off+2
        lda r0
        sta fb
        lda r0+1
        sta fb+1
        lda r1
        sta f_cnt
        lda r1+1
        sta f_cnt+1
        lda f_dev,x
        pha
        lda f_ino,x
        tax
        pla
        jmp iget

; file_done: store f_off back into entry sb6, r1 = f_done
file_done:
        ldx sb6
        lda f_off
        sta f_pos0,x
        lda f_off+1
        sta f_pos1,x
        lda f_off+2
        sta f_pos2,x
        lda f_done
        sta r1
        lda f_done+1
        sta r1+1
        clc
        rts

; pipe_read: entry in sb6
pipe_read:
@again: ldx sb6
        ldy f_pipe,x
        sty sb5
        lda pi_n,y
        bne @data
        lda pi_wr,y
        bne @wait
        lda #0              ; no writers: EOF
        sta r1
        sta r1+1
        clc
        rts
@wait:  tya
        ora #CH_PIPE
        jsr block_on
        jmp @again
@data:  ; count = min(n, r1)
        sta sb4
        lda r1+1
        bne @n
        lda r1
        cmp sb4
        bcs @n
        sta sb4
@n:     ldy sb5
        lda #0
        sta p1
        lda pi_page,y
        sta p1+1
        lda #0
        sta tmp0
        ldx sb5
@cp:    ldy pi_r,x
        inc pi_r,x
        lda (p1),y
        ldy tmp0
        sta (r0),y
        inc tmp0
        lda tmp0
        cmp sb4
        bne @cp
        ldy sb5
        lda pi_n,y
        sec
        sbc sb4
        sta pi_n,y
        lda sb4
        sta r1
        lda #0
        sta r1+1
        tya
        ora #CH_PIPE
        jsr wakeup
        clc
        rts

; write(A = fd, r0 = buf, r1 = len) -> r1 = count
sys_write:
        jsr fd_get
        bcs @r
        stx sb6
        lda f_flags,x
        and #3
        cmp #O_RDONLY
        bne @wok
        lda f_type,x
        cmp #FT_CON
        beq @wok            ; console is always writable
        jmp @bad
@wok:   lda f_type,x
        cmp #FT_FILE
        beq @file
        cmp #FT_CON
        bne @n1
        jmp con_write
@n1:    cmp #FT_PIPEW
        beq pipe_write
        cmp #FT_CBMW
        bne @n2
        jmp cbm_write
@n2:    cmp #FT_NULL
        bne @bad
        clc
@r:     rts
@bad:   lda #EBADF
        sec
        rts
@file:  ldy f_dev,x
        lda dev_type,y
        bpl @c64w
        jmp uci_write
@c64w:  jsr file_setup
        bcs @r
        ldx sb6
        lda f_flags,x
        and #O_APPEND
        beq @w
        lda ci+I_SIZE
        sta f_off
        lda ci+I_SIZE+1
        sta f_off+1
        lda ci+I_SIZE+2
        sta f_off+2
@w:     jsr fs_write
        bcs @r
        jmp file_done

; pipe_write: entry in sb6; s0 = src, s1 = remaining, s2 = written
pipe_write:
        lda r0
        sta s0
        lda r0+1
        sta s0+1
        lda r1
        sta s1
        lda r1+1
        sta s1+1
        lda #0
        sta s2
        sta s2+1
@loop:  lda s1
        ora s1+1
        bne @more
        lda s2
        sta r1
        lda s2+1
        sta r1+1
        clc
        rts
@more:  ldx sb6
        ldy f_pipe,x
        sty sb5
        lda pi_rd,y
        bne @rd
        ldx cur             ; no readers: SIGPIPE
        lda #SIGPIPE
        sta p_sig,x
        lda #EPIPE
        sec
        rts
@rd:    lda #255
        sec
        sbc pi_n,y
        bne @space
        tya
        ora #CH_PIPE
        jsr block_on
        jmp @loop
@space: ; n = min(space, remaining)
        sta sb4
        lda s1+1
        bne @n
        lda s1
        cmp sb4
        bcs @n
        sta sb4
@n:     lda #0
        sta p1
        lda pi_page,y
        sta p1+1
        lda #0
        sta tmp0
        ldx sb5
@cp:    ldy tmp0
        lda (s0),y
        ldy pi_w,x
        inc pi_w,x
        sta (p1),y
        inc tmp0
        lda tmp0
        cmp sb4
        bne @cp
        ldy sb5
        lda pi_n,y
        clc
        adc sb4
        sta pi_n,y
        ; advance
        lda s0
        clc
        adc sb4
        sta s0
        bcc @a
        inc s0+1
@a:     lda s2
        clc
        adc sb4
        sta s2
        bcc @b
        inc s2+1
@b:     lda s1
        sec
        sbc sb4
        sta s1
        bcs @c
        dec s1+1
@c:     tya
        ora #CH_PIPE
        jsr wakeup
        jmp @loop

; pipe() -> A = read fd, X = write fd
sys_pipe:
        ldy #NPIPE-1
@f:     lda pi_used,y
        beq @got
        dey
        bpl @f
        lda #EMFILE
        sec
        rts
@got:   sty sb5
        ldy #1
        jsr page_alloc
        bcs @r
        ldy sb5
        sta pi_page,y
        lda #0
        sta pi_r,y
        sta pi_w,y
        sta pi_n,y
        lda #1
        sta pi_used,y
        sta pi_rd,y
        sta pi_wr,y
        ; read end
        jsr oft_alloc
        bcs @nofile
        lda #FT_PIPER
        sta f_type,x
        lda sb5
        sta f_pipe,x
        jsr fd_install
        bcs @r
        sta sb3
        ; write end
        jsr oft_alloc
        bcs @nofile2
        lda #FT_PIPEW
        sta f_type,x
        lda #O_WRONLY
        sta f_flags,x
        lda sb5
        sta f_pipe,x
        jsr fd_install
        bcs @r
        tax
        lda sb3
        clc
@r:     rts
@nofile2:
        pha
        lda sb3
        jsr sys_close
        ldy sb5
        lda #0
        sta pi_wr,y
        jmp @fr
@nofile:
        pha
@fr:    ldy sb5
        lda #0
        sta pi_used,y
        lda pi_page,y
        ldy #1
        jsr page_free
        pla
        sec
        rts

; ---------------------------------------------------------------------
; path helpers: namei and nameiparent on the path at r0 (the syscalls' first argument)
nameiparent_r0:
        jsr set_pp_r0
        jmp nameiparent
namei_r0:
        jsr set_pp_r0
        jmp namei
set_pp_r0:
        lda r0
        sta pp
        lda r0+1
        sta pp+1
        rts

; is_dot: Z set if fs_name is "." or ".."
is_dot:
        lda fs_name
        cmp #'.'
        bne @r
        lda fs_name+1
        beq @r
        cmp #'.'
        bne @r
        lda fs_name+2
@r:     rts

save_name:
        ldx #15
@l:     lda fs_name,x
        sta fs_name2,x
        dex
        bpl @l
        rts

restore_name:
        ldx #15
@l:     lda fs_name2,x
        sta fs_name,x
        dex
        bpl @l
        rts

set_name_dot:
        ldx #15
@l:     lda s_dot,x
        sta fs_name,x
        dex
        bpl @l
        rts

set_name_dotdot:
        ldx #15
@l:     lda s_dotdot,x
        sta fs_name,x
        dex
        bpl @l
        rts

; is_uci: N set if nm_dev is UCI (Z set if c64fs)
is_uci: ldx nm_dev
        lda dev_type,x
        rts

; not_cbm: carry set (A = EPERM) if nm_dev is a flat CBM disk
not_cbm:
        ldx nm_dev
        lda dev_type,x
        beq @ok
        bmi @ok             ; UCI: the callers dispatch after their own checks
        lda #EPERM
        sec
        rts
@ok:    clc
        rts

; cold path (rarely run): mkdir, rmdir, unlink and rename park above the BSS in CODEHI,
; out of the user pool
.segment "CODEHI"
; mkdir(r0 = path)
sys_mkdir:
        jsr nameiparent_r0
        bcs @r
        jsr not_cbm
        bcs @r
        bpl @c64m
        jmp uci_mkdir
@c64m:  jsr dir_lookup
        beq @new
        lda #EEXIST
        sec
@r:     rts
@new:   jsr save_name
        lda nm_dev
        sta of_dev
        lda nm_ino
        sta of_ino
        lda nm_dev
        ldx #T_DIR
        jsr ialloc
        bcs @r
        sta rn_ino
        lda #2
        sta ci+I_NLINK
        jsr set_name_dot
        lda rn_ino
        jsr dir_add
        bcs @r
        jsr set_name_dotdot
        lda of_ino
        jsr dir_add
        bcs @r
        lda of_dev
        ldx of_ino
        jsr iget
        bcs @r
        jsr restore_name
        lda rn_ino
        jsr dir_add
        bcs @r
        inc ci+I_NLINK
        jmp iput

; rmdir(r0 = path)
sys_rmdir:
        jsr nameiparent_r0
        bcs @r
        jsr not_cbm
        bcs @r
        jsr is_dot
        bne @nd
        lda #EINVAL
        sec
@r:     rts
@nd:    jsr is_uci
        bpl @c64d
        jmp uci_rmdir
@c64d:  lda nm_dev
        sta of_dev
        lda nm_ino
        sta of_ino
        jsr dir_lookup
        bne @f
        lda #ENOENT
        sec
        rts
@f:     sta rn_ino
        lda of_dev
        ldx rn_ino
        .import mnt_point
        jsr mnt_point
        bcs @nm
        lda #EBUSY
        sec
        rts
@nm:    lda of_dev
        ldx rn_ino
        jsr iget
        bcs @r
        lda ci+I_TYPE
        cmp #T_DIR
        beq @isd
        lda #ENOTDIR
        sec
        rts
@isd:   jsr dir_empty
        beq @emp
        lda #ENOTEMPTY
        sec
        rts
@emp:   jsr itrunc
        lda #0
        sta ci+I_TYPE
        sta ci+I_NLINK
        jsr iput
        bcs @r
        lda of_dev
        ldx of_ino
        jsr iget
        bcs @r
        jsr dir_remove
        bcs @r
        dec ci+I_NLINK
        jmp iput

; unlink and rename (cold, like mkdir and rmdir above)
; unlink(r0 = path)
sys_unlink:
        jsr nameiparent_r0
        bcs @r
        jsr is_uci
        bpl @c64l
        jmp uci_unlink
@c64l:  lda nm_dev
        sta of_dev
        lda nm_ino
        sta of_ino
        jsr dir_lookup
        bne @f
        lda #ENOENT
        sec
@r:     rts
@f:     sta rn_ino
        ldx of_dev
        lda dev_type,x
        beq @c64u
        lda of_dev
        jmp cbm_scratch
@c64u:  lda of_dev
        ldx rn_ino
        jsr iget
        bcs @r
        lda ci+I_TYPE
        cmp #T_DIR
        bne @nd
        lda #EISDIR
        sec
        rts
@nd:    lda of_dev
        ldx of_ino
        jsr iget
        bcs @r
        jsr dir_remove
        bcs @r
        lda of_dev
        ldx rn_ino
; drop a link from inode X on dev A; free it when none are left
drop_link:
        jsr iget
        bcs @r
        dec ci+I_NLINK
        bne @put
        jsr itrunc
        lda #0
        sta ci+I_TYPE
@put:   jmp iput
@r:     rts

; rename(r0 = old, r1 = new)
sys_rename:
        jsr nameiparent_r0
        bcs @r
        jsr is_dot
        bne @nd
@inval: lda #EINVAL
        sec
@r:     rts
@nd:    jsr is_uci
        bpl @c64v
        jmp uci_rename
@c64v:  lda nm_dev
        sta rn_od
        lda nm_ino
        sta rn_opi
        jsr dir_lookup
        bne @f
        lda #ENOENT
        sec
        rts
@f:     sta rn_ino
        jsr save_name
        lda rn_od
        ldx rn_ino
        jsr iget
        bcs @r
        lda ci+I_TYPE
        sta rn_type
        lda r1
        sta pp
        lda r1+1
        sta pp+1
        jsr nameiparent
        bcs @r
        jsr is_dot
        beq @inval
        lda nm_dev
        cmp rn_od
        beq @samedev
        lda #EXDEV
        sec
        rts
@samedev:
        ldx rn_od
        lda dev_type,x
        beq @c64n
        lda rn_od
        jmp cbm_rename      ; fs_name2 = old, fs_name = new
@c64n:  lda nm_ino
        sta rn_npi
        jsr dir_lookup
        beq @add
        sta rn_ex
        cmp rn_ino
        bne @ex
        clc                 ; renaming onto itself
        rts
@ex:    ; replace an existing file
        lda rn_od
        ldx rn_ex
        jsr iget
        bcs @r2
        lda ci+I_TYPE
        cmp #T_DIR
        bne @rep
        lda #EEXIST
        sec
@r2:    rts
@rep:   lda rn_od
        ldx rn_npi
        jsr iget
        bcs @r2
        jsr dir_lookup      ; recompute dl_off for the target name
        lda rn_ino
        jsr dir_put
        bcs @r2
        lda rn_od
        ldx rn_ex
        jsr drop_link
        jmp @rmold
@add:   lda rn_ino
        jsr dir_add
        bcs @r2
@rmold: lda rn_od
        ldx rn_opi
        jsr iget
        bcs @r2
        jsr restore_name
        jsr dir_remove
        bcs @r2
        ; a moved directory gets a new ".."
        lda rn_type
        cmp #T_DIR
        bne @done
        lda rn_opi
        cmp rn_npi
        beq @done
        lda rn_od
        ldx rn_ino
        jsr iget
        bcs @r2
        jsr set_name_dotdot
        jsr dir_lookup
        lda rn_npi
        jsr dir_put
        lda rn_od
        ldx rn_opi
        jsr iget
        dec ci+I_NLINK
        jsr iput
        lda rn_od
        ldx rn_npi
        jsr iget
        inc ci+I_NLINK
        jmp iput
@done:  clc
        rts
.segment "CODEHI"            ; cold: chdir, getcwd, stat, fsinfo

; ---------------------------------------------------------------------
; chdir(r0 = path)
sys_chdir:
        jsr namei_r0
        bcs @r
        lda nm_dev
        ldx nm_ino
        jsr iget
        bcs @r
        lda ci+I_TYPE
        cmp #T_DIR
        beq @d
        lda #ENOTDIR
        sec
@r:     rts
@d:     jsr build_path
        bcs @r
        ldx cur
        lda nm_dev
        sta p_cwddev,x
        lda nm_ino
        sta p_cwdino,x
        jmp cwd_put         ; pbuf into cur's slot page; carry clear

; build_path: normalize (pp) relative to cwd into pbuf
build_path:
        ldy #0
        lda (pp),y
        cmp #'/'
        beq @abs
        ldx cur
        jsr cwd_get
        ldy #0
@cc:    lda pbuf,y
        beq @ce
        iny
        bne @cc
@ce:    sty pb_len
        cpy #1
        bne @src
        dec pb_len          ; "/" -> empty, components add "/x"
        jmp @src
@abs:   lda #0
        sta pb_len
@src:   ldy #0
@loop:  lda (pp),y
        beq @fin
        cmp #'/'
        bne @comp
        iny
        bne @loop
@comp:  ; component at y: check "." and ".."
        cmp #'.'
        bne @app
        iny
        lda (pp),y
        dey
        cmp #'/'
        beq @dot
        cmp #0
        beq @dot
        cmp #'.'
        bne @app
        iny
        iny
        lda (pp),y
        dey
        dey
        cmp #'/'
        beq @dd
        cmp #0
        bne @app
@dd:    ; remove last component
        ldx pb_len
@rm:    dex
        bmi @rmz
        lda pbuf,x
        cmp #'/'
        bne @rm
        stx pb_len
        jmp @skipc
@rmz:   lda #0
        sta pb_len
@skipc: iny
        iny
        jmp @loop
@dot:   iny
        jmp @loop
@app:   ldx pb_len
        lda #'/'
        sta pbuf,x
        inx
@ac:    lda (pp),y
        beq @ad
        cmp #'/'
        beq @ad
        sta pbuf,x
        inx
        cpx #CWDLEN-1
        bcs @long
        iny
        bne @ac
@ad:    stx pb_len
        jmp @loop
@long:  lda #ENAMETOOLONG
        sec
        rts
@fin:   ldx pb_len
        bne @nz
        lda #'/'
        sta pbuf
        inx
@nz:    lda #0
        sta pbuf,x
        clc
        rts

; getcwd(r0 = buf, A = size)
sys_getcwd:
        sta tmp2
        ldx cur
        jsr cwd_get
        ldy #0
@l:     cpy tmp2
        bcs @big
        lda pbuf,y
        sta (r0),y
        beq @d
        iny
        bne @l
@big:   lda #EINVAL
        sec
        rts
@d:     clc
        rts

; stat(r0 = path, r1 = buf[8]): type nlink size(3) ino dev major
sys_stat:
        jsr namei_r0
        bcs @r
        lda nm_dev
        ldx nm_ino
        jsr iget
        bcs @r
        ldy #0
        lda ci+I_TYPE
        sta (r1),y
        iny
        lda ci+I_NLINK
        sta (r1),y
        iny
        lda ci+I_SIZE
        sta (r1),y
        iny
        lda ci+I_SIZE+1
        sta (r1),y
        iny
        lda ci+I_SIZE+2
        sta (r1),y
        iny
        lda nm_ino
        sta (r1),y
        iny
        lda nm_dev
        sta (r1),y
        iny
        lda ci+I_MAJOR
        sta (r1),y
        clc
@r:     rts

; fsinfo(r0 = path, r1 = buf[8]): free blocks(2) total blocks(2)
;                                  free inodes, total inodes, dev
sys_fsinfo:
        jsr namei_r0
        bcs @r
        jsr is_uci
        beq @c64
        bpl @cbmf
        jmp uci_fsinfo
@cbmf:  lda nm_dev
        jsr cbm_fsinfo
        bcs @r
        tya
        ldy #1
        sta (r1),y
        txa
        dey
        sta (r1),y
        ldy #2
        lda #<664
        sta (r1),y
        iny
        lda #>664
        sta (r1),y
        iny
        lda #0
        sta (r1),y
        iny
        sta (r1),y
        iny
        lda nm_dev
        sta (r1),y
        clc
        rts
@c64:   lda nm_dev
        jsr fs_count_free
        bcs @r
        tya
        pha
        txa
        ldy #0
        sta (r1),y
        iny
        pla
        sta (r1),y
        iny
        ldx nm_dev
        lda sb_nblocks_lo,x
        sta (r1),y
        iny
        lda sb_nblocks_hi,x
        sta (r1),y
        lda nm_dev
        jsr fs_count_inodes
        bcs @r
        ldy #4
        txa
        sta (r1),y
        iny
        ldx nm_dev
        lda sb_ninodes,x
        sec
        sbc #1
        sta (r1),y
        iny
        lda nm_dev
        sta (r1),y
        clc
@r:     rts

; lseek(A = fd, X = whence, r0 + r1 lo = offset, signed 24 bits) -> r0 + r1 lo = the new
; position (r1 hi is kept; on an error r0 and r1 lo are undefined). A c64fs file or directory,
; or a UCI file; ESPIPE on anything else (a pipe, the console, null, a CBM DOS file, whose
; f_pos is a track and sector). EINVAL for an unknown whence and for a result below 0 or past
; 16 MB. On c64fs a position past the end is allowed: reads there return 0 and a write leaves a
; gap that reads as zeros (a hole, or bytes balloc zeroed; past 35,840 bytes a write is EFBIG).
; On UCI it is EINVAL: the host grows a file open for writing when it seeks past the end (the
; module seeks on a read too) and does not zero the gap.
.export sys_lseek
.assert FT_FILE = 1 && FT_DIR = 2, error, "sys_lseek takes the types below 3 as seekable"
.segment "CODEHI"
sys_lseek:
        stx sb5             ; whence
        jsr fd_get
        bcs @r
        stx sb6
        lda f_type,x        ; FT_FILE or FT_DIR (fd_get never gives FT_FREE)
        cmp #FT_DIR+1
        bcs @sp
        ldy f_dev,x
        lda dev_type,y
        beq @c64
        bpl @sp             ; a CBM DOS disk
        jsr uci_size        ; X = entry -> ci+I_SIZE; EINVAL on a directory
        bcc @w
@r:     rts
@sp:    lda #ESPIPE
        .byte $2c           ; (bit: skips the next lda)
@inv:   lda #EINVAL
        sec
        rts
@c64:   lda sb5
        cmp #SEEK_END
        bne @w
        lda f_dev,x         ; the size is in the inode
        pha
        lda f_ino,x
        tax
        pla
        jsr iget
        bcs @r
@w:     ldy #0              ; sb7 = the offset's sign extended: 0 or $FF
        lda r1
        bpl @p
        dey
@p:     sty sb7
        ldx sb6
        clc
        ldy sb5
        beq @chk            ; SEEK_SET: the offset itself
        dey
        beq @cur
        dey
        bne @inv
        ldx #$fd            ; SEEK_END: r0..r1 lo += the size (zero page wraps: $05+$FD = r0)
@e:     lda <(r0+3),x
        adc ci+I_SIZE+3-256,x
        sta <(r0+3),x
        inx
        bne @e
        beq @chk            ; (always)
@cur:   lda r0              ; SEEK_CUR
        adc f_pos0,x
        sta r0
        lda r0+1
        adc f_pos1,x
        sta r0+1
        lda r1
        adc f_pos2,x
        sta r1
@chk:   lda sb7             ; the fourth byte must come out 0
        adc #0
        bne @inv            ; $FF: below 0; 1: past 16 MB
        ldx sb6
        ldy f_dev,x
        lda dev_type,y
        bpl @st
        lda ci+I_SIZE       ; UCI: no further than the end
        cmp r0
        lda ci+I_SIZE+1
        sbc r0+1
        lda ci+I_SIZE+2
        sbc r1
        bcc @inv
@st:    lda r0
        sta f_pos0,x
        lda r0+1
        sta f_pos1,x
        lda r1
        sta f_pos2,x
        clc
        rts
