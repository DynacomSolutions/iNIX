// 10.INIX-703: a Linux aarch64 test of patch 0001 (no Apple code, no C library). Exit code: 0 when every check holds, else the number
// of the first check that failed. qemu-aarch64 -cpu neoverse-n2 pacprctl
//   1  PR_PAC_GET_ENABLED_KEYS (61) answers 0xf: all four address keys on at exec
//   2  with the keys on, PACIA changes the pointer
//   3  PR_PAC_SET_ENABLED_KEYS (60) keys=0xf enabled=0 answers 0
//   4  GET then answers 0
//   5  with IA off, PACIA leaves the pointer as it was
//   6  with IA off, AUTIA of a pointer with a junk bit in the code field still answers success: the pointer is returned unchanged
//   7  SET keys=APIA enabled=APIA answers 0, GET answers 1 (only IA back on)
//   8  with IA on again, PACIA changes the pointer
//   9  SET with a key outside the mask (APGA, 0x10) answers -EINVAL
//  10  SET with enabled not a subset of keys answers -EINVAL
//  11  GET with a nonzero arg2 answers -EINVAL
        .text
        .globl  _start
_start:
        mov     x0, #61
        bl      prctl0
        cmp     x0, #0xf
        mov     x27, #1
        b.ne    fail
        adr     x19, _start
        mov     x20, #0x703
        mov     x21, x19
        pacia   x21, x20
        cmp     x21, x19
        mov     x27, #2
        b.eq    fail
        mov     x0, #60
        mov     x1, #0xf
        mov     x2, #0
        bl      prctl
        mov     x27, #3
        cbnz    x0, fail
        mov     x0, #61
        bl      prctl0
        mov     x27, #4
        cbnz    x0, fail
        mov     x21, x19
        pacia   x21, x20
        cmp     x21, x19
        mov     x27, #5
        b.ne    fail
        orr     x21, x19, #0x0040000000000000
        autia   x21, x20
        orr     x22, x19, #0x0040000000000000
        cmp     x21, x22
        mov     x27, #6
        b.ne    fail
        mov     x0, #60
        mov     x1, #1
        mov     x2, #1
        bl      prctl
        mov     x27, #7
        cbnz    x0, fail
        mov     x0, #61
        bl      prctl0
        cmp     x0, #1
        b.ne    fail
        mov     x21, x19
        pacia   x21, x20
        cmp     x21, x19
        mov     x27, #8
        b.eq    fail
        mov     x0, #60
        mov     x1, #0x10
        mov     x2, #0
        bl      prctl
        cmn     x0, #22
        mov     x27, #9
        b.ne    fail
        mov     x0, #60
        mov     x1, #1
        mov     x2, #3
        bl      prctl
        cmn     x0, #22
        mov     x27, #10
        b.ne    fail
        mov     x0, #61
        mov     x1, #1
        mov     x2, #0
        bl      prctl
        cmn     x0, #22
        mov     x27, #11
        b.ne    fail
        mov     x27, #0
fail:
        mov     x0, x27
        mov     x8, #93                   // exit
        svc     #0
prctl0:
        mov     x1, #0
        mov     x2, #0
prctl:
        mov     x3, #0
        mov     x4, #0
        mov     x8, #167                  // prctl
        svc     #0
        ret
