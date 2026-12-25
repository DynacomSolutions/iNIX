/* 15.814: macOS volume capabilities (VOL_CAP_FMT_*) and pathconf(_PC_*) values.
 *
 * Shared between dxrun (fs.c, bsd.c) and the host unit test scripts/darwinuser/volcap814_test.c.
 * Standard macOS APFS ("Macintosh HD") is case-insensitive and case-preserving:
 * VOL_CAP_FMT_CASE_SENSITIVE (0x100) is clear, VOL_CAP_FMT_CASE_PRESERVING (0x200) is set,
 * _PC_CASE_SENSITIVE (11) returns 0, and _PC_CASE_PRESERVING (12) returns 1.
 *
 * Reporting VOL_CAP_FMT_CASE_SENSITIVE=1 caused Unreal Engine's FMacPlatformApplicationMisc::PreInit()
 * to show a blocking modal NSAlert ("case-sensitive filesystem") via -[NSAlert runModal], stalling
 * headless tools such as ShaderCompileWorker inside CFRunLoopRun. */
#ifndef DX_VOLCAP_H
#define DX_VOLCAP_H

#include <stdint.h>

#define DX_VOL_CAP_FMT_PERSISTENTOBJECTIDS 0x00000001u
#define DX_VOL_CAP_FMT_SYMBOLICLINKS       0x00000002u
#define DX_VOL_CAP_FMT_HARDLINKS           0x00000004u
#define DX_VOL_CAP_FMT_JOURNAL             0x00000008u
#define DX_VOL_CAP_FMT_SPARSE_FILES        0x00000040u
#define DX_VOL_CAP_FMT_CASE_SENSITIVE      0x00000100u
#define DX_VOL_CAP_FMT_CASE_PRESERVING     0x00000200u
#define DX_VOL_CAP_FMT_FASTSTATFS          0x00002000u
#define DX_VOL_CAP_FMT_PATH_FROM_ID        0x00004000u

static inline uint32_t dx_vol_cap_fmt(void)
{
    return DX_VOL_CAP_FMT_PERSISTENTOBJECTIDS
         | DX_VOL_CAP_FMT_SYMBOLICLINKS
         | DX_VOL_CAP_FMT_HARDLINKS
         | DX_VOL_CAP_FMT_JOURNAL
         | DX_VOL_CAP_FMT_SPARSE_FILES
         | DX_VOL_CAP_FMT_CASE_PRESERVING
         | DX_VOL_CAP_FMT_FASTSTATFS
         | DX_VOL_CAP_FMT_PATH_FROM_ID;
}

/* _PC_ names of xnu sys/unistd.h; 18 _PC_FILESIZEBITS and 26 _PC_XATTR_SIZE_BITS (coreservicesd, 10.INIX-688);
 * 11 _PC_CASE_SENSITIVE = 0, 12 _PC_CASE_PRESERVING = 1 (15.814). */
static inline long dx_pathconf_val(int name)
{
    switch (name) {
    case 4:  return 1024; /* _PC_MAX_CANON / _PC_PATH_MAX */
    case 5:  return 1024; /* _PC_PATH_MAX */
    case 6:  return 255;  /* _PC_NAME_MAX */
    case 11: return 0;    /* _PC_CASE_SENSITIVE */
    case 12: return 1;    /* _PC_CASE_PRESERVING */
    case 18: return 64;   /* _PC_FILESIZEBITS */
    case 26: return 64;   /* _PC_XATTR_SIZE_BITS */
    default: return -22;  /* -EINVAL */
    }
}

#endif /* DX_VOLCAP_H */
