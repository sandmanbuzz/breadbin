; wait.inc: wait n cycles (n >= 2) with nops and one bit $00 for an odd n; flags change.
.macro wait n
        .if (n) & 1
        bit $00
        .repeat ((n) - 3) / 2
        nop
        .endrepeat
        .else
        .repeat (n) / 2
        nop
        .endrepeat
        .endif
.endmacro
