/* 10.INIX-730, 10.INIX-694, 15.815: Darwin setattrlist(2) / fsetattrlist(2) / setattrlistat(2)
 * attribute list and buffer parser.
 *
 * Shared between dxrun (bsd.c) and the host unit test scripts/darwinuser/setattrlist815_test.c.
 *
 * Darwin's libsystem_c implements utimensat(2) via setattrlistat (syscall 524) and futimens(2)
 * via fsetattrlist (syscall 229). .NET 10 System.IO.FileStatus.SetAccessOrWriteTimeCore calls
 * utimensat / futimens / setattrlist to set ATTR_CMN_MODTIME, ATTR_CMN_ACCTIME and
 * ATTR_CMN_CRTIME. Attribute values in attrBuf are packed strictly in ascending attribute bit
 * order (sys/attr.h). */
#ifndef DX_SETATTRLIST_H
#define DX_SETATTRLIST_H

#include <stddef.h>
#include <stdint.h>

#define DX_ATTR_BIT_MAP_COUNT          5u
#define DX_ATTR_CMN_CRTIME             0x00000200u
#define DX_ATTR_CMN_MODTIME            0x00000400u
#define DX_ATTR_CMN_CHGTIME            0x00000800u
#define DX_ATTR_CMN_ACCTIME            0x00001000u
#define DX_ATTR_CMN_BKUPTIME           0x00002000u
#define DX_ATTR_CMN_FNDRINFO           0x00004000u
#define DX_ATTR_CMN_OWNERID            0x00008000u
#define DX_ATTR_CMN_GRPID              0x00010000u
#define DX_ATTR_CMN_ACCESSMASK         0x00020000u
#define DX_ATTR_CMN_FLAGS              0x00040000u
#define DX_ATTR_CMN_EXTENDED_SECURITY  0x00400000u

#define DX_ATTR_CMN_SUPPORTED_SETMASK \
    (DX_ATTR_CMN_CRTIME | DX_ATTR_CMN_MODTIME | DX_ATTR_CMN_CHGTIME | \
     DX_ATTR_CMN_ACCTIME | DX_ATTR_CMN_BKUPTIME | DX_ATTR_CMN_FNDRINFO | \
     DX_ATTR_CMN_OWNERID | DX_ATTR_CMN_GRPID | DX_ATTR_CMN_ACCESSMASK | \
     DX_ATTR_CMN_FLAGS | DX_ATTR_CMN_EXTENDED_SECURITY)

#define DX_FSOPT_NOFOLLOW              0x00000001u
#define DX_FSOPT_NOFOLLOW_ANY          0x00000800u

#define DX_LINUX_UTIME_OMIT            ((1L << 30) - 2)

#define DX_KAUTH_FILESEC_MAGIC         0x012cc16du
#define DX_KAUTH_FILESEC_NOACL         0xffffffffu

struct dx_setattrlist_req {
    int64_t ts[4];   /* [0..1] = atime {sec, nsec}, [2..3] = mtime {sec, nsec} */
    int has_times;
    int has_flags;
    uint32_t uid;    /* ~0u if unset */
    uint32_t gid;    /* ~0u if unset */
    uint32_t mode;   /* ~0u if unset */
    uint32_t flags;
    int nofollow;
};

static inline void dx_sal_copy(void *dst, const void *src, size_t n)
{
    uint8_t *d = (uint8_t *)dst;
    const uint8_t *s = (const uint8_t *)src;
    for (size_t i = 0; i < n; i++) d[i] = s[i];
}

/* Parse a Darwin struct attrlist (six u32 words: bitmapcount|reserved, common, vol, dir, file, fork)
 * and its packed attribute buffer into OUT. Returns 0 on success, -14 (-EFAULT) on NULL buffer when
 * attributes are requested, or -22 (-EINVAL) on unsupported or malformed input. */
static inline long dx_setattrlist_parse(const uint32_t *al, const uint8_t *b, uint64_t size,
                                        uint64_t opt, struct dx_setattrlist_req *out)
{
    if (!al || !out || (al[0] & 0xffffu) != DX_ATTR_BIT_MAP_COUNT) return -22;
    uint32_t cm = al[1];
    if (al[2] || al[3] || al[4] || al[5] || (cm & ~DX_ATTR_CMN_SUPPORTED_SETMASK)) return -22;
    if (cm && !b) return -14;

    out->ts[0] = 0;
    out->ts[1] = DX_LINUX_UTIME_OMIT;
    out->ts[2] = 0;
    out->ts[3] = DX_LINUX_UTIME_OMIT;
    out->has_times = 0;
    out->has_flags = 0;
    out->uid = ~0u;
    out->gid = ~0u;
    out->mode = ~0u;
    out->flags = 0;
    out->nofollow = (opt & (DX_FSOPT_NOFOLLOW | DX_FSOPT_NOFOLLOW_ANY)) != 0;

    uint64_t o = 0;
    for (uint32_t bit = DX_ATTR_CMN_CRTIME; bit <= DX_ATTR_CMN_EXTENDED_SECURITY; bit <<= 1) {
        if (!(cm & bit)) continue;
        uint64_t len = bit <= DX_ATTR_CMN_BKUPTIME ? 16
                     : bit == DX_ATTR_CMN_FNDRINFO ? 32
                     : bit == DX_ATTR_CMN_EXTENDED_SECURITY ? 8 : 4;
        if (o + len > size) return -22;
        if (bit == DX_ATTR_CMN_EXTENDED_SECURITY) {
            /* attrreference_t { i32 offset from this reference, u32 length } to a kauth_filesec:
             * u32 magic 0x012cc16d, guid owner, guid group (16 bytes each), then acl: u32 entrycount,
             * u32 flags; entrycount 0xffffffff (KAUTH_FILESEC_NOACL) removes the ACL. */
            int32_t ro;
            uint32_t rl;
            dx_sal_copy(&ro, b + o, 4);
            dx_sal_copy(&rl, b + o + 4, 4);
            if (ro < 8 || rl < 44 || (uint64_t)ro > size - o || (uint64_t)rl > size - o - (uint64_t)ro) return -22;
            const uint8_t *fs = b + o + ro;
            uint32_t mg, ec;
            dx_sal_copy(&mg, fs, 4);
            dx_sal_copy(&ec, fs + 36, 4);
            if (mg != DX_KAUTH_FILESEC_MAGIC || ec != DX_KAUTH_FILESEC_NOACL) return -22;
        } else if (bit <= DX_ATTR_CMN_BKUPTIME) {
            int64_t sec, nsec;
            dx_sal_copy(&sec, b + o, 8);
            dx_sal_copy(&nsec, b + o + 8, 8);
            if (nsec < 0 || nsec >= 1000000000L) return -22;
            if (bit == DX_ATTR_CMN_MODTIME) {
                out->ts[2] = sec;
                out->ts[3] = nsec;
                out->has_times = 1;
            } else if (bit == DX_ATTR_CMN_ACCTIME) {
                out->ts[0] = sec;
                out->ts[1] = nsec;
                out->has_times = 1;
            }
        } else if (bit == DX_ATTR_CMN_OWNERID) {
            dx_sal_copy(&out->uid, b + o, 4);
        } else if (bit == DX_ATTR_CMN_GRPID) {
            dx_sal_copy(&out->gid, b + o, 4);
        } else if (bit == DX_ATTR_CMN_ACCESSMASK) {
            dx_sal_copy(&out->mode, b + o, 4);
        } else if (bit == DX_ATTR_CMN_FLAGS) {
            dx_sal_copy(&out->flags, b + o, 4);
            out->has_flags = 1;
        }
        o += len;
    }
    return 0;
}

#endif /* DX_SETATTRLIST_H */
