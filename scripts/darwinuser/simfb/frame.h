#ifndef INIX_SFB_FRAME_H
#define INIX_SFB_FRAME_H

#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/uio.h>
#include <unistd.h>

// The simulator and screenshot readers use little-endian SFBF fields.
static inline bool sfb_write_frame(const char *path, size_t width, size_t height,
                                   size_t stride, uint32_t format, const void *pixels,
                                   size_t available, uint64_t stamp)
{
    if (!pixels || !width || !height || height > UINT32_MAX || stride > UINT32_MAX ||
        width > stride / 4 || height > available / stride)
        return false;

    char temp[1048];
    int len = snprintf(temp, sizeof temp, "%s.part.XXXXXX", path);
    if (len <= 0 || (size_t)len >= sizeof temp) return false;
    int fd = mkstemp(temp);
    if (fd < 0) return false;

    uint32_t header[] = {0x46424653, (uint32_t)width, (uint32_t)height, (uint32_t)stride, format};
    const size_t pixel_bytes = height * stride;
    struct iovec iov[3] = {
        { .iov_base = header, .iov_len = sizeof header },
        { .iov_base = (void *)pixels, .iov_len = pixel_bytes },
        { .iov_base = &stamp, .iov_len = stamp ? sizeof stamp : 0 },
    };
    int iovcnt = stamp ? 3 : 2;
    int idx = 0;
    bool complete = true;
    while (idx < iovcnt) {
        ssize_t n = writev(fd, &iov[idx], iovcnt - idx);
        if (n < 0) {
            if (errno == EINTR) continue;
            complete = false;
            break;
        }
        if (n == 0) {
            complete = false;
            break;
        }
        size_t done = (size_t)n;
        while (idx < iovcnt && done >= iov[idx].iov_len) {
            done -= iov[idx].iov_len;
            idx++;
        }
        if (idx < iovcnt && done > 0) {
            iov[idx].iov_base = (uint8_t *)iov[idx].iov_base + done;
            iov[idx].iov_len -= done;
        }
    }
    if (close(fd) != 0) complete = false;
    if (complete && rename(temp, path) == 0) return true;
    unlink(temp);
    return false;
}

#endif
