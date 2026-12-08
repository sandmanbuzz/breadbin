"""py65 runs the two undocumented NMOS opcodes src/lib uses (it treats an unknown one as a silent no-op):
ANC #imm ($0B: AND, then C = N) and LAX (zp),Y ($B3: LDA and LDX at once). Import it before running."""
try:
    from py65.devices.mpu6502 import MPU
except ImportError:      # the tests skip
    MPU = None


def _anc(cpu):
    cpu.opAND(cpu.ProgramCounter)
    cpu.p = (cpu.p & ~cpu.CARRY) | (cpu.CARRY if cpu.p & cpu.NEGATIVE else 0)
    cpu.pc += 1


def _lax(cpu):
    cpu.opLDA(cpu.IndirectYAddr)
    cpu.x = cpu.a
    cpu.pc += 1


if MPU is not None:
    for _op, _fn, _cycles, _extra, _dis in ((0x0B, _anc, 2, 0, ("ANC", "imm")), (0xB3, _lax, 5, 1, ("LAX", "iny"))):
        MPU.instruct[_op], MPU.cycletime[_op], MPU.extracycles[_op], MPU.disassemble[_op] = _fn, _cycles, _extra, _dis
