/* Regression test for mo-i5mkt6: Darwin SEEK_HOLE (3) / SEEK_DATA (4) translation in dxrun lseek. */
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "dxrun/lseek.h"

enum {
    D_SEEK_SET = 0,
    D_SEEK_CUR = 1,
    D_SEEK_END = 2,
    D_SEEK_HOLE = 3,
    D_SEEK_DATA = 4,
};

static off_t darwin_lseek(int fd, off_t off, int darwin_whence)
{
    int linux_whence = dx_lseek_whence(darwin_whence);
    if (linux_whence < 0) {
        errno = EINVAL;
        return -1;
    }
    return lseek(fd, off, linux_whence);
}

static void write_dense_macho(const char *path, size_t size)
{
    unsigned char *buf = malloc(size);
    assert(buf != NULL);
    for (size_t i = 0; i < size; i++) {
        buf[i] = (unsigned char)((i * 37u + 13u) | 1u);
    }
    /* Minimal 64-bit Mach-O MH_DYLIB header prefix (little-endian). */
    uint32_t hdr[8] = {
        0xfeedfacfu, /* MH_MAGIC_64 */
        0x0100000cu, /* CPU_TYPE_ARM64 */
        0x00000000u, /* CPU_SUBTYPE_ARM64_ALL */
        0x00000006u, /* MH_DYLIB */
        0u, 0u, 0u, 0u
    };
    memcpy(buf, hdr, sizeof hdr);

    int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    assert(fd >= 0);
    size_t off = 0;
    while (off < size) {
        ssize_t n = pwrite(fd, buf + off, size - off, (off_t)off);
        assert(n > 0);
        off += (size_t)n;
    }
    assert(close(fd) == 0);
    free(buf);
}

static void sparse_copy_like_libcopyfile(const char *src_path, const char *dst_path)
{
    int sfd = open(src_path, O_RDONLY);
    assert(sfd >= 0);
    struct stat st;
    assert(fstat(sfd, &st) == 0);
    off_t size = st.st_size;

    int dfd = open(dst_path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    assert(dfd >= 0);
    assert(ftruncate(dfd, size) == 0);

    unsigned char buf[4096];
    off_t pos = 0;
    while (pos < size) {
        off_t data_off = darwin_lseek(sfd, pos, D_SEEK_DATA);
        if (data_off < 0) {
            assert(errno == ENXIO);
            break;
        }
        off_t hole_off = darwin_lseek(sfd, data_off, D_SEEK_HOLE);
        assert(hole_off > data_off && hole_off <= size);
        off_t cur = data_off;
        while (cur < hole_off) {
            size_t want = (size_t)(hole_off - cur);
            if (want > sizeof buf) want = sizeof buf;
            ssize_t r = pread(sfd, buf, want, cur);
            assert(r > 0);
            ssize_t w = pwrite(dfd, buf, (size_t)r, cur);
            assert(w == r);
            cur += r;
        }
        pos = hole_off;
    }
    assert(close(dfd) == 0);
    assert(close(sfd) == 0);
}

static void assert_files_equal(const char *a, const char *b)
{
    int fa = open(a, O_RDONLY), fb = open(b, O_RDONLY);
    assert(fa >= 0 && fb >= 0);
    struct stat sa, sb;
    assert(fstat(fa, &sa) == 0 && fstat(fb, &sb) == 0);
    assert(sa.st_size == sb.st_size);
    unsigned char ba[4096], bb[4096];
    off_t off = 0;
    while (off < sa.st_size) {
        ssize_t ra = pread(fa, ba, sizeof ba, off);
        ssize_t rb = pread(fb, bb, sizeof bb, off);
        assert(ra > 0 && ra == rb);
        assert(memcmp(ba, bb, (size_t)ra) == 0);
        off += ra;
    }
    uint32_t magic = 0;
    assert(pread(fb, &magic, sizeof magic, 0) == sizeof magic);
    assert(magic == 0xfeedfacfu);
    assert(close(fa) == 0 && close(fb) == 0);
}

int main(int argc, char **argv)
{
    const char *dir = argc > 1 ? argv[1] : ".";
    char dense[512], dense_copy[512], link_path[512], link_copy[512], sparse[512];
    snprintf(dense, sizeof dense, "%s/dense.dylib", dir);
    snprintf(dense_copy, sizeof dense_copy, "%s/dense_copy.dylib", dir);
    snprintf(link_path, sizeof link_path, "%s/link.dylib", dir);
    snprintf(link_copy, sizeof link_copy, "%s/link_copy.dylib", dir);
    snprintf(sparse, sizeof sparse, "%s/sparse.bin", dir);

    const off_t chunk = 65536;
    write_dense_macho(dense, (size_t)chunk);
    unlink(link_path);
    assert(symlink(dense, link_path) == 0);

    /* (a) Dense file: SEEK_HOLE(3) -> st_size, SEEK_DATA(4) -> 0. */
    int fd = open(dense, O_RDONLY);
    assert(fd >= 0);
    assert(darwin_lseek(fd, 0, D_SEEK_SET) == 0);
    assert(darwin_lseek(fd, 16, D_SEEK_CUR) == 16);
    assert(darwin_lseek(fd, 0, D_SEEK_END) == chunk);
    assert(darwin_lseek(fd, 0, D_SEEK_HOLE) == chunk);
    assert(darwin_lseek(fd, 0, D_SEEK_DATA) == 0);
    /* (d) Invalid whence -> EINVAL. */
    errno = 0;
    assert(darwin_lseek(fd, 0, 5) == -1 && errno == EINVAL);
    errno = 0;
    assert(darwin_lseek(fd, 0, -1) == -1 && errno == EINVAL);
    assert(close(fd) == 0);

    /* (b) Sparse file: leading hole + data + trailing hole. */
    int sfd = open(sparse, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    assert(sfd >= 0);
    assert(ftruncate(sfd, chunk * 3) == 0);
    unsigned char data_block[4096];
    memset(data_block, 0x5a, sizeof data_block);
    for (off_t off = chunk; off < chunk * 2; off += (off_t)sizeof data_block) {
        assert(pwrite(sfd, data_block, sizeof data_block, off) == (ssize_t)sizeof data_block);
    }
    assert(close(sfd) == 0);

    sfd = open(sparse, O_RDONLY);
    assert(sfd >= 0);
    /* tmpfs/ext4/xfs support holes; if filesystem reports no holes, verify dense fallback offsets. */
    off_t first_hole = darwin_lseek(sfd, 0, D_SEEK_HOLE);
    if (first_hole == 0) {
        assert(darwin_lseek(sfd, 0, D_SEEK_DATA) == chunk);
        assert(darwin_lseek(sfd, chunk, D_SEEK_HOLE) == chunk * 2);
        errno = 0;
        assert(darwin_lseek(sfd, chunk * 2, D_SEEK_DATA) == -1 && errno == ENXIO);
    } else {
        assert(first_hole == chunk * 3);
        assert(darwin_lseek(sfd, 0, D_SEEK_DATA) == 0);
    }
    assert(close(sfd) == 0);

    /* (c) libcopyfile-equivalent sparse copy loop on dense Mach-O and symlink target. */
    sparse_copy_like_libcopyfile(dense, dense_copy);
    assert_files_equal(dense, dense_copy);
    sparse_copy_like_libcopyfile(link_path, link_copy);
    assert_files_equal(dense, link_copy);

    printf("dxrun_lseek_test: ok (dense hole/data, sparse=%s, copyfile-loop byte-identical, invalid whence EINVAL)\n",
           first_hole == 0 ? "hole-aware" : "dense-fs");
    return 0;
}
