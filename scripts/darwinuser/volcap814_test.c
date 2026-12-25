/* 15.814: deterministic host unit test for dxrun/volcap.h.
 * Verifies standard macOS APFS volume format capabilities (case-insensitive, case-preserving,
 * path-from-ID preserved) and pathconf(_PC_CASE_SENSITIVE / _PC_CASE_PRESERVING) responses. */
#include <stdio.h>
#include <stdlib.h>

#include "volcap.h"

static void fail(const char *msg, unsigned long got, unsigned long want)
{
    fprintf(stderr, "volcap814_test: FAIL %s: got 0x%lx, want 0x%lx\n", msg, got, want);
    exit(1);
}

int main(void)
{
    uint32_t cap = dx_vol_cap_fmt();

    /* Case-sensitive bit must be clear so macOS apps (including Unreal Engine
     * FMacPlatformApplicationMisc::PreInit) see standard case-insensitive APFS. */
    if (cap & DX_VOL_CAP_FMT_CASE_SENSITIVE)
        fail("VOL_CAP_FMT_CASE_SENSITIVE must be clear", cap, cap & ~DX_VOL_CAP_FMT_CASE_SENSITIVE);

    /* Case-preserving and path-from-ID (10.INIX-855) must remain set. */
    uint32_t required = DX_VOL_CAP_FMT_PERSISTENTOBJECTIDS
                      | DX_VOL_CAP_FMT_SYMBOLICLINKS
                      | DX_VOL_CAP_FMT_HARDLINKS
                      | DX_VOL_CAP_FMT_JOURNAL
                      | DX_VOL_CAP_FMT_SPARSE_FILES
                      | DX_VOL_CAP_FMT_CASE_PRESERVING
                      | DX_VOL_CAP_FMT_FASTSTATFS
                      | DX_VOL_CAP_FMT_PATH_FROM_ID;
    if (cap != required)
        fail("dx_vol_cap_fmt() mask mismatch", cap, required);

    /* pathconf / fpathconf checks. */
    struct { int key; long want; const char *name; } cases[] = {
        { 4,  1024, "_PC_MAX_CANON" },
        { 5,  1024, "_PC_PATH_MAX" },
        { 6,  255,  "_PC_NAME_MAX" },
        { 11, 0,    "_PC_CASE_SENSITIVE" },
        { 12, 1,    "_PC_CASE_PRESERVING" },
        { 18, 64,   "_PC_FILESIZEBITS" },
        { 26, 64,   "_PC_XATTR_SIZE_BITS" },
        { 99, -22,  "unknown _PC_ key" },
    };
    for (size_t i = 0; i < sizeof cases / sizeof cases[0]; i++) {
        long got = dx_pathconf_val(cases[i].key);
        if (got != cases[i].want)
            fail(cases[i].name, (unsigned long)got, (unsigned long)cases[i].want);
    }

    printf("volcap814_test: ok (cap=0x%x, _PC_CASE_SENSITIVE=0, _PC_CASE_PRESERVING=1)\n", cap);
    return 0;
}
