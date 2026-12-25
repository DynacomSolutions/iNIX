/* 15.815: deterministic host unit test for dxrun/setattrlist.h.
 * Verifies Darwin attrlist parsing (bit-ordered packing, timespec validation,
 * owner/group/mode/flags, KAUTH_FILESEC_NOACL removal, FSOPT_NOFOLLOW, error cases)
 * and live Linux utimensat application for .NET 10 SetLastWriteTimeUtc / SetLastAccessTimeUtc
 * via setattrlistat (Darwin syscall 524). */
#define _GNU_SOURCE
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "setattrlist.h"

static void fail(const char *msg, long got, long want)
{
    fprintf(stderr, "setattrlist815_test: FAIL %s: got %ld, want %ld\n", msg, got, want);
    exit(1);
}

static void check(const char *msg, long got, long want)
{
    if (got != want) fail(msg, got, want);
}

static void put64(uint8_t *p, int64_t v) { memcpy(p, &v, 8); }
static void put32(uint8_t *p, uint32_t v) { memcpy(p, &v, 4); }

static void test_modtime_only(void)
{
    uint32_t al[6] = { DX_ATTR_BIT_MAP_COUNT, DX_ATTR_CMN_MODTIME, 0, 0, 0, 0 };
    uint8_t buf[16];
    put64(buf + 0, 1734200000L);
    put64(buf + 8, 123456789L);

    struct dx_setattrlist_req req;
    check("modtime_only rc", dx_setattrlist_parse(al, buf, sizeof buf, 0, &req), 0);
    check("modtime_only has_times", req.has_times, 1);
    check("modtime_only atime omit", req.ts[1], DX_LINUX_UTIME_OMIT);
    check("modtime_only mtime sec", req.ts[2], 1734200000L);
    check("modtime_only mtime nsec", req.ts[3], 123456789L);
    check("modtime_only uid unset", (long)req.uid, (long)~0u);
    check("modtime_only gid unset", (long)req.gid, (long)~0u);
    check("modtime_only mode unset", (long)req.mode, (long)~0u);
    check("modtime_only has_flags", req.has_flags, 0);
    check("modtime_only nofollow", req.nofollow, 0);
}

static void test_acctime_only(void)
{
    uint32_t al[6] = { DX_ATTR_BIT_MAP_COUNT, DX_ATTR_CMN_ACCTIME, 0, 0, 0, 0 };
    uint8_t buf[16];
    put64(buf + 0, 1734200100L);
    put64(buf + 8, 987654321L);

    struct dx_setattrlist_req req;
    check("acctime_only rc", dx_setattrlist_parse(al, buf, sizeof buf, DX_FSOPT_NOFOLLOW, &req), 0);
    check("acctime_only has_times", req.has_times, 1);
    check("acctime_only atime sec", req.ts[0], 1734200100L);
    check("acctime_only atime nsec", req.ts[1], 987654321L);
    check("acctime_only mtime omit", req.ts[3], DX_LINUX_UTIME_OMIT);
    check("acctime_only nofollow", req.nofollow, 1);
}

static void test_modtime_and_acctime_bit_order(void)
{
    /* ATTR_CMN_MODTIME (0x400) precedes ATTR_CMN_ACCTIME (0x1000) in attrBuf,
     * while Linux utimensat puts atime at ts[0..1] and mtime at ts[2..3]. */
    uint32_t al[6] = { DX_ATTR_BIT_MAP_COUNT, DX_ATTR_CMN_MODTIME | DX_ATTR_CMN_ACCTIME, 0, 0, 0, 0 };
    uint8_t buf[32];
    put64(buf + 0,  1700000001L); /* mtime.tv_sec */
    put64(buf + 8,  111000000L);  /* mtime.tv_nsec */
    put64(buf + 16, 1700000002L); /* atime.tv_sec */
    put64(buf + 24, 222000000L);  /* atime.tv_nsec */

    struct dx_setattrlist_req req;
    check("both_times rc", dx_setattrlist_parse(al, buf, sizeof buf, 0, &req), 0);
    check("both_times has_times", req.has_times, 1);
    check("both_times atime sec", req.ts[0], 1700000002L);
    check("both_times atime nsec", req.ts[1], 222000000L);
    check("both_times mtime sec", req.ts[2], 1700000001L);
    check("both_times mtime nsec", req.ts[3], 111000000L);
}

static void test_all_common_attrs_packed(void)
{
    uint32_t cm = DX_ATTR_CMN_CRTIME | DX_ATTR_CMN_MODTIME | DX_ATTR_CMN_CHGTIME |
                  DX_ATTR_CMN_ACCTIME | DX_ATTR_CMN_BKUPTIME | DX_ATTR_CMN_FNDRINFO |
                  DX_ATTR_CMN_OWNERID | DX_ATTR_CMN_GRPID | DX_ATTR_CMN_ACCESSMASK |
                  DX_ATTR_CMN_FLAGS;
    uint32_t al[6] = { DX_ATTR_BIT_MAP_COUNT, cm, 0, 0, 0, 0 };
    uint8_t buf[128];
    memset(buf, 0, sizeof buf);
    put64(buf + 0,   1600000000L); put64(buf + 8,   100L); /* CRTIME */
    put64(buf + 16,  1600000010L); put64(buf + 24,  200L); /* MODTIME */
    put64(buf + 32,  1600000020L); put64(buf + 40,  300L); /* CHGTIME */
    put64(buf + 48,  1600000030L); put64(buf + 56,  400L); /* ACCTIME */
    put64(buf + 64,  1600000040L); put64(buf + 72,  500L); /* BKUPTIME */
    /* FNDRINFO: 32 bytes at offset 80..111 */
    put32(buf + 112, 501u);    /* OWNERID */
    put32(buf + 116, 20u);     /* GRPID */
    put32(buf + 120, 0644u);   /* ACCESSMASK */
    put32(buf + 124, 0x8000u); /* FLAGS (UF_HIDDEN) */

    struct dx_setattrlist_req req;
    check("all_common rc", dx_setattrlist_parse(al, buf, sizeof buf, DX_FSOPT_NOFOLLOW_ANY, &req), 0);
    check("all_common has_times", req.has_times, 1);
    check("all_common atime sec", req.ts[0], 1600000030L);
    check("all_common atime nsec", req.ts[1], 400L);
    check("all_common mtime sec", req.ts[2], 1600000010L);
    check("all_common mtime nsec", req.ts[3], 200L);
    check("all_common uid", (long)req.uid, 501L);
    check("all_common gid", (long)req.gid, 20L);
    check("all_common mode", (long)req.mode, 0644L);
    check("all_common has_flags", req.has_flags, 1);
    check("all_common flags", (long)req.flags, 0x8000L);
    check("all_common nofollow", req.nofollow, 1);

    /* Truncated by 1 byte must fail with -EINVAL. */
    check("all_common truncated", dx_setattrlist_parse(al, buf, sizeof buf - 1, 0, &req), -22);
}

static void test_crtime_and_extended_security(void)
{
    uint32_t al_cr[6] = { DX_ATTR_BIT_MAP_COUNT, DX_ATTR_CMN_CRTIME, 0, 0, 0, 0 };
    uint8_t cr[16];
    put64(cr + 0, 1700000000L);
    put64(cr + 8, 0L);

    struct dx_setattrlist_req req;
    check("crtime_only rc", dx_setattrlist_parse(al_cr, cr, sizeof cr, 0, &req), 0);
    check("crtime_only has_times", req.has_times, 0);

    /* KAUTH_FILESEC_NOACL removal succeeds; setting an ACL fails -EINVAL. */
    uint32_t al_sec[6] = { DX_ATTR_BIT_MAP_COUNT, DX_ATTR_CMN_EXTENDED_SECURITY, 0, 0, 0, 0 };
    uint8_t sec[8 + 44];
    memset(sec, 0, sizeof sec);
    put32(sec + 0, 8u);                     /* attr_dataoffset */
    put32(sec + 4, 44u);                    /* attr_length */
    put32(sec + 8, DX_KAUTH_FILESEC_MAGIC); /* fsec_magic */
    put32(sec + 8 + 36, DX_KAUTH_FILESEC_NOACL);
    check("noacl rc", dx_setattrlist_parse(al_sec, sec, sizeof sec, 0, &req), 0);

    put32(sec + 8 + 36, 1u); /* non-NOACL entrycount */
    check("set_acl rc", dx_setattrlist_parse(al_sec, sec, sizeof sec, 0, &req), -22);

    /* Malformed EXTENDED_SECURITY: bad magic, ro < 8, rl > size - o - ro. */
    put32(sec + 8 + 36, DX_KAUTH_FILESEC_NOACL);
    put32(sec + 8, 0xdeadbeefu); /* bad fsec_magic */
    check("sec bad magic", dx_setattrlist_parse(al_sec, sec, sizeof sec, 0, &req), -22);

    put32(sec + 8, DX_KAUTH_FILESEC_MAGIC);
    put32(sec + 0, 4u); /* ro < 8 overlaps attrreference_t */
    check("sec ro < 8", dx_setattrlist_parse(al_sec, sec, sizeof sec, 0, &req), -22);

    put32(sec + 0, (uint32_t)-1); /* negative ro */
    check("sec ro < 0", dx_setattrlist_parse(al_sec, sec, sizeof sec, 0, &req), -22);

    put32(sec + 0, 8u);
    put32(sec + 4, 45u); /* rl > size - o - ro (45 > 44) */
    check("sec rl overflow", dx_setattrlist_parse(al_sec, sec, sizeof sec, 0, &req), -22);
}

static void test_error_cases(void)
{
    struct dx_setattrlist_req req;
    uint32_t bad_cnt[6] = { 4, DX_ATTR_CMN_MODTIME, 0, 0, 0, 0 };
    uint32_t bad_vol[6] = { DX_ATTR_BIT_MAP_COUNT, 0, 1, 0, 0, 0 };
    uint32_t bad_cm[6]  = { DX_ATTR_BIT_MAP_COUNT, 0x00000001u, 0, 0, 0, 0 };
    uint32_t mod_al[6]  = { DX_ATTR_BIT_MAP_COUNT, DX_ATTR_CMN_MODTIME, 0, 0, 0, 0 };
    uint8_t bad_ts[16] = { 0 };

    check("null al", dx_setattrlist_parse(NULL, bad_ts, sizeof bad_ts, 0, &req), -22);
    check("bad bitmapcount", dx_setattrlist_parse(bad_cnt, bad_ts, sizeof bad_ts, 0, &req), -22);
    check("bad volattr", dx_setattrlist_parse(bad_vol, bad_ts, sizeof bad_ts, 0, &req), -22);
    check("bad commonattr", dx_setattrlist_parse(bad_cm, bad_ts, sizeof bad_ts, 0, &req), -22);
    check("null buf", dx_setattrlist_parse(mod_al, NULL, sizeof bad_ts, 0, &req), -14);

    put64(bad_ts + 0, 1700000000L);
    put64(bad_ts + 8, DX_LINUX_UTIME_OMIT);
    check("invalid nsec (UTIME_OMIT)", dx_setattrlist_parse(mod_al, bad_ts, sizeof bad_ts, 0, &req), -22);

    put64(bad_ts + 8, -1L);
    check("negative nsec", dx_setattrlist_parse(mod_al, bad_ts, sizeof bad_ts, 0, &req), -22);

    put64(bad_ts + 8, 1000000000L);
    check("nsec 1000000000", dx_setattrlist_parse(mod_al, bad_ts, sizeof bad_ts, 0, &req), -22);

    put64(bad_ts + 8, 999999999L);
    check("nsec 999999999 rc", dx_setattrlist_parse(mod_al, bad_ts, sizeof bad_ts, 0, &req), 0);
    check("nsec 999999999 val", req.ts[3], 999999999L);

    uint32_t empty_al[6] = { DX_ATTR_BIT_MAP_COUNT, 0, 0, 0, 0, 0 };
    check("empty cm null buf rc", dx_setattrlist_parse(empty_al, NULL, 0, 0, &req), 0);
    check("empty cm has_times", req.has_times, 0);
    check("empty cm has_flags", req.has_flags, 0);
    check("empty cm uid unset", (long)req.uid, (long)~0u);
    check("empty cm gid unset", (long)req.gid, (long)~0u);
    check("empty cm mode unset", (long)req.mode, (long)~0u);
}

static void test_live_utimensat(const char *dir)
{
    int dfd = open(dir, O_RDONLY | O_DIRECTORY);
    if (dfd < 0) fail("open test dir", dfd, 0);

    int fd = openat(dfd, "BaseInstallBundle.ini", O_CREAT | O_WRONLY | O_TRUNC, 0644);
    if (fd < 0) fail("create test file", fd, 0);
    close(fd);

    /* Set initial atime and mtime via ATTR_CMN_MODTIME | ATTR_CMN_ACCTIME. */
    uint32_t al_both[6] = { DX_ATTR_BIT_MAP_COUNT, DX_ATTR_CMN_MODTIME | DX_ATTR_CMN_ACCTIME, 0, 0, 0, 0 };
    uint8_t buf_both[32];
    put64(buf_both + 0,  1700000100L); put64(buf_both + 8,  100000000L);
    put64(buf_both + 16, 1700000200L); put64(buf_both + 24, 200000000L);

    struct dx_setattrlist_req req;
    check("live both parse", dx_setattrlist_parse(al_both, buf_both, sizeof buf_both, 0, &req), 0);
    struct timespec ts[2] = {
        { .tv_sec = req.ts[0], .tv_nsec = req.ts[1] },
        { .tv_sec = req.ts[2], .tv_nsec = req.ts[3] },
    };
    check("live both utimensat", utimensat(dfd, "BaseInstallBundle.ini", ts, 0), 0);

    struct stat st;
    check("live stat 1", fstatat(dfd, "BaseInstallBundle.ini", &st, 0), 0);
    check("live atime1 sec", st.st_atim.tv_sec, 1700000200L);
    check("live mtime1 sec", st.st_mtim.tv_sec, 1700000100L);

    /* Now update ONLY mtime (as .NET File.SetLastWriteTimeUtc does); atime must stay 1700000200. */
    uint32_t al_mod[6] = { DX_ATTR_BIT_MAP_COUNT, DX_ATTR_CMN_MODTIME, 0, 0, 0, 0 };
    uint8_t buf_mod[16];
    put64(buf_mod + 0, 1734200555L); put64(buf_mod + 8, 555000000L);
    check("live mod parse", dx_setattrlist_parse(al_mod, buf_mod, sizeof buf_mod, 0, &req), 0);
    ts[0].tv_sec = req.ts[0]; ts[0].tv_nsec = req.ts[1];
    ts[1].tv_sec = req.ts[2]; ts[1].tv_nsec = req.ts[3];
    check("live mod utimensat", utimensat(dfd, "BaseInstallBundle.ini", ts, 0), 0);

    check("live stat 2", fstatat(dfd, "BaseInstallBundle.ini", &st, 0), 0);
    check("live atime2 preserved", st.st_atim.tv_sec, 1700000200L);
    check("live mtime2 updated", st.st_mtim.tv_sec, 1734200555L);
    check("live mtime2 nsec", st.st_mtim.tv_nsec, 555000000L);

    unlinkat(dfd, "BaseInstallBundle.ini", 0);
    close(dfd);
}

int main(int argc, char **argv)
{
    test_modtime_only();
    test_acctime_only();
    test_modtime_and_acctime_bit_order();
    test_all_common_attrs_packed();
    test_crtime_and_extended_security();
    test_error_cases();
    if (argc > 1) test_live_utimensat(argv[1]);
    printf("setattrlist815_test: ok\n");
    return 0;
}
