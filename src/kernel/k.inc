; Breadbin kernel internal definitions
.include "../../include/breadbin.inc"

KSTART  = $A300     ; must match KRAM in kernel.cfg: the user pool is $0800-KSTART-1
MAXPROC = 8
NFD     = 8         ; fds per process
NFILE   = 24        ; system open-file table
NPIPE   = 4
.ifdef NBUF_VALUE         ; make NBUF=n passes -D NBUF_VALUE=n (the NBUF experiment; default 6)
NBUF    = NBUF_VALUE
.else
NBUF    = 6         ; block cache buffers
.endif
NDEV    = 5         ; 0 drive 8, 1 REU, 2-4 drives 9-11
NMNT    = 4         ; mount table entries
FS_C64  = 0
FS_CBM  = 1
FT_CBMW = 7         ; open-file type: write to a CBM DOS file
ZPSAVE  = $3E       ; bytes $02-$3F saved per process
STKSAVE = 128        ; max saved stack bytes per process (the owner sets this)
SAVESZ  = ZPSAVE + STKSAVE   ; bytes of a slot page that hold the saved zero page and stack
CWDLEN  = 48
NAMELEN = 11
PCWD    = 192       ; offset of the cwd in a slot page (proc.s: p_save)
PNAME   = 240       ; offset of the name in a slot page
SLICE   = 3         ; ticks per time slice

; process states
PS_FREE    = 0
PS_READY   = 1
PS_BLOCKED = 2
PS_ZOMBIE  = 3

; wait channels
CH_TICK  = $01      ; woken every tick
CH_KEY   = $04      ; woken when the keyboard buffer is not empty
CH_ROOT  = $08      ; woken when the boot disk is back in its drive (cache op 8)
CH_SLEEP = $02      ; woken when ticks reach p_wk (sleep)
CH_CHILD = $80      ; | parent slot
CH_PIPE  = $40      ; | pipe index

; file types (open-file table)
FT_FREE   = 0
FT_FILE   = 1
FT_DIR    = 2
FT_PIPER  = 3
FT_PIPEW  = 4
FT_CON    = 5
FT_NULL   = 6

; device majors
MAJ_NULL = 0
MAJ_CON  = 1

; c64fs
SB_MAGIC_LEN = 5
C64FS_VERSION = 2       ; superblock byte 5 (magic "C64F2", fs.s): upstream's format 2
INO_SIZE   = 64         ; on disk, 4 a block: bytes 32-39 are upstream's mtime and ctime
CI_SIZE    = 32         ; what ci holds (bytes 0-31); iput writes 32-63 as zero (no times)
NDIRECT    = 12
DIRENT     = 16
NAME_MAX   = 14
ROOT_INO   = 1
I_TYPE  = 0
I_NLINK = 1
I_SIZE  = 2
I_MAJOR = 5
I_DIRECT = 6
I_INDIR = 30

; ZP scratch saved per process ($08-$1F); r0-r2 are $02-$07
; Only a syscall may clobber $08-$1F, never the IRQ path: the p-code VM keeps its eval stack
; there and saves it around each syscall (src/pvm/pvm.s, docs/design/pvm.md).
r3 = $08
s0 = $0A
s1 = $0C
s2 = $0E
s3 = $10
s4 = $12
sb0 = $14
sb1 = $15
sb2 = $16
sb3 = $17
sb4 = $18
sb5 = $19
sb6 = $1A
sb7 = $1B
k_entry = $1E

; KERNAL
ST     = $90

; ---- shared symbols ----
; zero page globals (main.s)
.globalzp cur, in_kernel, need_resched, slice, ticks, p1, p2, p3, p4
.globalzp k_a, k_x, k_n, tmp0, tmp1, tmp2, tmp3, stop_prev, intr_pending

; main.s
.global kmain, panic, pool_first, pool_last, irq_exit
; kbd.s
.global kbd_init, kbd_scan, key_get
; iec.s
.global iec_ch_open, iec_ch_close, iec_out_begin, iec_out_byte, iec_out_end
.global iec_in_begin, iec_in_byte, iec_in_end
; con.s
.global con_init, con_putc, con_puts_ax, con_write, con_read, con_hex, con_dec
.global con_cursor_tick, con_eof
; proc.s
.global irq, sched, block_on, wakeup, proc_exit, sys_exit, sys_wait, sys_kill
.global sys_getpid, sys_yield, sys_sleep, sys_procinfo, sys_time
.global p_state, p_pid, p_ppid, p_flags, p_chan, p_sp, p_mpage, p_mlen
.global p_sig, p_exit, p_fd, p_cwdino, p_cwddev, p_save
.global next_pid, proc_init, slot_save_ptr, check_signal
.global slot_ptr, cwd_get, cwd_put, io_on
; mem.s
.global page_alloc, page_alloc_hi, page_free, mem_init, sys_meminfo, free_pages, total_pages
; blk.s
.global blk_init, bread, b_dn, bdirty, bdirty_d, bflush_all, buf_ptr, reu_banks, rd_banks, dev_present
.global iec_open, iec_close, ts_block, iec_command, cur_dev_set, dev_drive, dev_type
.global bget_buf, binval, ejected
; fs.s
.global fs_mount, iget, iput, ci, ci_dev, ci_ino, bmap, namei, nameiparent, namei_r0
.global fs_name, dir_lookup, dir_add, dir_remove, ialloc, itrunc, balloc
.global fs_read, fs_write, f_off, f_cnt, f_buf, dir_empty, fs_mkfs_reu
.global mnt_active, mnt_ino, sb_nblocks, sb_ninodes, fs_count_free
; file.s
.global file_init, fd_get, oft_alloc, oft_ref, oft_unref, fd_alloc
.global f_type, f_ref, f_flags, f_dev, f_ino, f_pos0, f_pos1, f_pos2, f_pipe
.global sys_open, sys_close, sys_read, sys_write, sys_pipe, sys_mkdir
.global sys_rmdir, sys_unlink, sys_rename, sys_chdir, sys_getcwd, sys_stat
.global sys_fsinfo, con_file
; exec.s
.global sys_spawn, spawn_kernel
; util
.global strlen_r0, copy_name
