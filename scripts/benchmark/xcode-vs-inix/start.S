// Standalone Darwin entry and write(2) for dxrun without an Apple root.
.text
.globl _start
_start:
    bl _main
    mov x16, #1
    svc #0x80
    brk #0

.globl _write
_write:
    mov x16, #4
    svc #0x80
    ret
