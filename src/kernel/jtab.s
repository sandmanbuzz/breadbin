; Breadbin syscall entry: the table, `enter` and the per-call address records live in the
; fixed page at $CF00
;
; Programs `jsr SYS_x` (SYS_BASE + 3*n). Each table entry is a `jsr enter`; the return address
; `enter` finds on the stack is that entry's last byte, $CF00 + 3*n + 2, so its low byte
; indexes the address record (3 bytes per call, same stride as the table) directly: no
; division, no per-call stub, and the caller's carry is never touched. `enter` marks the kernel
; busy and calls the handler. Handlers return carry/A/X/r-registers; `sys_return` acts on
; pending signals and deferred reschedules before going back to user code.
.include "k.inc"
.import sys_isatty, sys_conmode, sys_getuid, sys_setuid, sys_mount, sys_umount, sys_mntinfo, sys_diskio, sys_cache, sys_lseek, rgate, ejected
.import sys_sync, bflush_due

NSYS = 34               ; the page holds 3*NSYS (table) + 3*NSYS (records) + enter (about 36 bytes)

.export records
.segment "JUMPTAB"
.repeat NSYS
        jsr enter
.endrep

; enter: A, X, carry as the caller left them. Interrupts stay off until in_kernel is set,
; because k_a/k_x are shared.
enter:
        sei
        cld                     ; the kernel's adc/sbc are binary whatever the caller left in D
        sta k_a
        stx k_x
        pla                     ; low byte of the return address: 3*n + 2
        tax
        pla                     ; high byte
        inc in_kernel           ; 0 -> 1: user code always runs with in_kernel 0 (proc_entry,
                                ; sys_return and the IRQ path clear it) and no kernel code enters here
        lda #>(sys_return-1)
        pha
        lda #<(sys_return-1)
        pha
        lda records-1,x         ; record n is at records + 3*n, X = 3*n + 2
        pha
        lda records-2,x
        pha
        lda ejected         ; the boot disk is out: writers to it wait (rgate, blk.s)
        beq @go
        jsr rgate
@go:    ldx k_x
        lda k_a
        cli
        rts

; handler address - 1 (for rts), one 3-byte record per call; the third byte is the call's gate kind
; (rgate): 0 none, 1 write(fd), 2 open(flags), 3 a path call that changes the directory
records:
        .word sys_exit-1
        .byte 0
        .word sys_spawn-1
        .byte 0
        .word sys_wait-1
        .byte 0
        .word sys_kill-1
        .byte 0
        .word sys_getpid-1
        .byte 0
        .word sys_yield-1
        .byte 0
        .word sys_sleep-1
        .byte 0
        .word sys_open-1
        .byte 2
        .word sys_close-1
        .byte 0
        .word sys_read-1
        .byte 0
        .word sys_write-1
        .byte 1
        .word sys_pipe-1
        .byte 0
        .word sys_mkdir-1
        .byte 3
        .word sys_rmdir-1
        .byte 3
        .word sys_unlink-1
        .byte 3
        .word sys_rename-1
        .byte 3
        .word sys_chdir-1
        .byte 0
        .word sys_getcwd-1
        .byte 0
        .word sys_stat-1
        .byte 0
        .word sys_procinfo-1
        .byte 0
        .word sys_meminfo-1
        .byte 0
        .word sys_fsinfo-1
        .byte 0
        .word sys_time-1
        .byte 0
        .word sys_isatty-1
        .byte 0
        .word sys_conmode-1
        .byte 0
        .word sys_getuid-1
        .byte 0
        .word sys_setuid-1
        .byte 0
        .word sys_mount-1
        .byte 0
        .word sys_umount-1
        .byte 0
        .word sys_mntinfo-1
        .byte 0
        .word sys_diskio-1
        .byte 0
        .word sys_cache-1
        .byte 0
        .word sys_lseek-1
        .byte 0
        .word sys_sync-1
        .byte 0


; sys_return is reached only through the address `enter` pushes, so it need not share the
; page (it left it when the table grew to 33 calls). need_resched and
; in_kernel only ever hold 0 or 1, so `lsr` tests and clears each in one instruction; the
; carry it leaves is thrown away by the plp.
.segment "CODEHI"
sys_return:
        php
        cli                     ; (the flush below needs the clock; in_kernel holds off preemption)
        pha
        txa
        pha
        tya                     ; (Y too: the flush uses it)
        pha
        jsr bflush_due          ; changed blocks reach the disk within about 8.5 s (blk.s)
        pla
        tay
        sei
        jsr check_signal
        lsr need_resched
        bcc @out
        jsr sched
        jsr check_signal
@out:   lsr in_kernel
        pla
        tax
        pla
        plp
        rts
