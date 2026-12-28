// Freestanding ARM64 regression probe for Darwin lseek(2) SEEK_HOLE (3) / SEEK_DATA (4)
// under dxrun (mo-i5mkt6). No SDK, libc, Darwin root, or Apple files are needed.
// dxrun_lseek_test.py wraps __text with pac676.py and checks the binary reply.
.text
.globl _start
_start:
    // Stack layout:
    //   sp + 0    .. sp + 255 : reply buffer (16 x uint64_t = 128 bytes used)
    //   sp + 256  .. sp + 4351: 4096-byte copy buffer
    sub sp, sp, #4096
    sub sp, sp, #256
    mov x29, sp

    // --- (a) Dense Mach-O .dylib: /dense.dylib ---
    adr x0, path_dense
    mov x1, #0                  // O_RDONLY
    mov x2, #0
    mov x16, #5                 // DS_open
    svc #0x80
    b.cs fail
    mov x19, x0                 // x19 = dense fd

    // dense SEEK_END (2) -> reply[0], err -> reply[1]
    mov x0, x19
    mov x1, #0
    mov x2, #2
    mov x16, #199               // DS_lseek
    svc #0x80
    cset x8, cs
    stp x0, x8, [x29, #0]
    cbnz x8, fail
    mov x21, x0                 // x21 = dense st_size

    // dense SEEK_HOLE (3) -> reply[2], err -> reply[3]
    mov x0, x19
    mov x1, #0
    mov x2, #3
    mov x16, #199
    svc #0x80
    cset x8, cs
    stp x0, x8, [x29, #16]

    // dense SEEK_DATA (4) -> reply[4], err -> reply[5]
    mov x0, x19
    mov x1, #0
    mov x2, #4
    mov x16, #199
    svc #0x80
    cset x8, cs
    stp x0, x8, [x29, #32]

    // (d) invalid whence (5) -> reply[6], err -> reply[7]
    mov x0, x19
    mov x1, #0
    mov x2, #5
    mov x16, #199
    svc #0x80
    cset x8, cs
    stp x0, x8, [x29, #48]

    // Upper 32 bits ignored (0x100000003 -> w2 = 3, SEEK_HOLE) -> reply[8], err -> reply[9]
    mov x0, x19
    mov x1, #0
    mov x2, #3
    movk x2, #1, lsl #32
    mov x16, #199
    svc #0x80
    cset x8, cs
    stp x0, x8, [x29, #64]

    // (c1) Copy /dense.dylib -> /dense_copy.dylib using libcopyfile-style loop
    adr x0, path_dense_copy
    mov x1, #0x601              // O_WRONLY | O_CREAT | O_TRUNC
    mov x2, #0x1a4              // 0644
    mov x16, #5
    svc #0x80
    b.cs fail
    mov x20, x0                 // x20 = dst fd
    mov x0, x19
    mov x1, x20
    mov x2, x21
    bl sparse_copy
    mov x0, x20
    mov x16, #6                 // DS_close
    svc #0x80
    mov x0, x19
    mov x16, #6
    svc #0x80

    // (c2) Copy /link.dylib (symlink -> /dense.dylib) -> /link_copy.dylib
    adr x0, path_link
    mov x1, #0                  // O_RDONLY
    mov x2, #0
    mov x16, #5
    svc #0x80
    b.cs fail
    mov x19, x0
    mov x0, x19
    mov x1, #0
    mov x2, #2                  // SEEK_END
    mov x16, #199
    svc #0x80
    b.cs fail
    mov x21, x0
    adr x0, path_link_copy
    mov x1, #0x601              // O_WRONLY | O_CREAT | O_TRUNC
    mov x2, #0x1a4              // 0644
    mov x16, #5
    svc #0x80
    b.cs fail
    mov x20, x0
    mov x0, x19
    mov x1, x20
    mov x2, x21
    bl sparse_copy
    mov x0, x20
    mov x16, #6
    svc #0x80
    mov x0, x19
    mov x16, #6
    svc #0x80

    // --- (b) Sparse file: /sparse.bin (64K hole, 64K data, 64K hole) ---
    adr x0, path_sparse
    mov x1, #0                  // O_RDONLY
    mov x2, #0
    mov x16, #5
    svc #0x80
    b.cs fail
    mov x19, x0

    // sparse SEEK_HOLE (3) at 0 -> reply[10], err -> reply[11]
    mov x0, x19
    mov x1, #0
    mov x2, #3
    mov x16, #199
    svc #0x80
    cset x8, cs
    stp x0, x8, [x29, #80]

    // sparse SEEK_DATA (4) at 0 -> reply[12], err -> reply[13]
    mov x0, x19
    mov x1, #0
    mov x2, #4
    mov x16, #199
    svc #0x80
    cset x8, cs
    stp x0, x8, [x29, #96]

    // sparse SEEK_HOLE (3) at 65536 -> reply[14], err -> reply[15]
    mov x0, x19
    mov x1, #0x10000
    mov x2, #3
    mov x16, #199
    svc #0x80
    cset x8, cs
    stp x0, x8, [x29, #112]

    // sparse SEEK_DATA (4) at 131072 -> reply[16], err -> reply[17]
    mov x0, x19
    mov x1, #0x20000
    mov x2, #4
    mov x16, #199
    svc #0x80
    cset x8, cs
    stp x0, x8, [x29, #128]

    mov x0, x19
    mov x16, #6
    svc #0x80

    // Write 144 bytes (18 x uint64_t) to stdout (fd 1)
    mov x0, #1
    mov x1, x29
    mov x2, #144
    mov x16, #4                 // DS_write
    svc #0x80
    b.cs fail
    mov x0, #0
    mov x16, #1                 // DS_exit
    svc #0x80

// sparse_copy(x0=sfd, x1=dfd, x2=size)
// Uses ftruncate + Darwin SEEK_DATA (4) / SEEK_HOLE (3) + pread/pwrite.
sparse_copy:
    stp x22, x23, [sp, #-48]!
    stp x24, x25, [sp, #16]
    stp x26, x30, [sp, #32]
    mov x22, x0                 // sfd
    mov x23, x1                 // dfd
    mov x24, x2                 // size
    mov x0, x23
    mov x1, x24
    mov x16, #201               // DS_ftruncate
    svc #0x80
    b.cs fail
    mov x25, #0                 // pos = 0
1:
    cmp x25, x24
    b.ge 4f
    mov x0, x22
    mov x1, x25
    mov x2, #4                  // Darwin SEEK_DATA
    mov x16, #199
    svc #0x80
    b.cs 4f                     // ENXIO -> trailing hole
    mov x25, x0                 // data_off
    mov x0, x22
    mov x1, x25
    mov x2, #3                  // Darwin SEEK_HOLE
    mov x16, #199
    svc #0x80
    b.cs fail
    mov x26, x0                 // hole_off
2:
    cmp x25, x26
    b.ge 1b
    mov x8, #4096
    sub x9, x26, x25            // want = hole_off - cur
    cmp x9, x8
    csel x2, x9, x8, lo
    mov x0, x22
    add x1, x29, #256           // buf
    mov x3, x25
    mov x16, #153               // DS_pread
    svc #0x80
    b.cs fail
    cbz x0, 4f
    mov x2, x0                  // bytes read
    mov x0, x23
    add x1, x29, #256
    mov x3, x25
    mov x16, #154               // DS_pwrite
    svc #0x80
    b.cs fail
    add x25, x25, x0
    b 2b
4:
    ldp x26, x30, [sp, #32]
    ldp x24, x25, [sp, #16]
    ldp x22, x23, [sp], #48
    ret

fail:
    mov x0, #1
    mov x16, #1                 // DS_exit(1)
    svc #0x80

path_dense:      .asciz "/Users/dense.dylib"
path_dense_copy: .asciz "/Users/dense_copy.dylib"
path_link:       .asciz "/Users/link.dylib"
path_link_copy:  .asciz "/Users/link_copy.dylib"
path_sparse:     .asciz "/Users/sparse.bin"
.p2align 2
