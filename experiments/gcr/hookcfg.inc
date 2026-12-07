; hookcfg.inc: the resident hook's memory (ld.s with HOOK; fast2.md, "Resident LOAD (loader lane F)").
; Everything lives where a program that LOADs does not look: the code and its tables under the KERNAL
; ($E000-$FFF9, run with $01 = %xxxxx101: RAM at $A000-$BFFF and $E000-$FFFF, I/O in), the drive side
; (boot.s and srv5's records) under I/O ($D000-), the stub in $02A7-$02FF. RAM at $FFFA-$FFFF is borrowed
; (the NMI and IRQ vectors while the KERNAL is out) and put back.
LIMIT = $d000                   ; a fast load ends below the I/O page (the KERNAL's own writes there hit I/O)
UT1   = $f900                   ; h4 sn's tables, rebuilt every load (mkut: the stream stages through them)
UT2   = $fa00
UT3   = $fb00
UT4   = $fc00
REC   = $fd92                   ; h4's records, 5 a block, 22 at most
DEST  = $fe                     ; the block's page
BUFP  = DEST * 256
IMGB  = $d000                   ; boot.s, then srv5's record stream, under I/O
STUB  = $02a7                   ; the ILOAD stub and the KERNAL trampoline ($02A7-$02FF)
SIG0  = $b4                     ; the resident part's first two bytes, checked by the stub
SIG1  = $d1
.ifdef BENCH
log   = $ff00                   ; blog's command log (196 bytes, below $FFFA)
.endif
