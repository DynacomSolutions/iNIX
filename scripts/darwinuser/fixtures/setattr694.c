/* 10.INIX-694: replay the setattrlist call that MobileInstallationHelperService makes when it stages an app
 * (-[MIFileManager _bulkSetPropertiesForPath:existingFD:UID:GID:mode:flags:dataProtectionClass:removeACL:error:]), with the attribute
 * words, buffer bytes and options seen under dxrun, and record what the Mac kernel does with it.
 *   setattr694 PATH COMMON OPTIONS BUFHEX
 * COMMON is the attrlist commonattr word (hex), OPTIONS the setattrlist options (hex), BUFHEX the attribute buffer as hex bytes.
 * Prints the caller's ids, then before and after the call: stat (uid, gid, mode, flags) and getattrlist of OWNERID, GRPID, ACCESSMASK,
 * FLAGS and EXTENDED_SECURITY (the ACL as acl_to_text), and the call's result and errno. */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/attr.h>
#include <sys/stat.h>
#include <sys/acl.h>

static void show(const char *when, const char *path)
{
    struct stat st;
    if (lstat(path, &st)) { printf("%s: lstat errno %d\n", when, errno); return; }
    printf("%s: stat uid %u gid %u mode %o flags %x\n", when, st.st_uid, st.st_gid, st.st_mode & 07777, st.st_flags);
    struct attrlist al = { .bitmapcount = ATTR_BIT_MAP_COUNT,
                           .commonattr = ATTR_CMN_OWNERID | ATTR_CMN_GRPID | ATTR_CMN_ACCESSMASK | ATTR_CMN_FLAGS | ATTR_CMN_EXTENDED_SECURITY };
    static unsigned char b[8192];
    if (getattrlist(path, &al, b, sizeof b, FSOPT_NOFOLLOW)) { printf("%s: getattrlist errno %d\n", when, errno); return; }
    const unsigned char *p = b + 4;
    unsigned uid, gid, mask, fl; memcpy(&uid, p, 4); memcpy(&gid, p + 4, 4); memcpy(&mask, p + 8, 4); memcpy(&fl, p + 12, 4);
    attrreference_t ref; memcpy(&ref, p + 16, sizeof ref);
    printf("%s: getattrlist owner %u group %u accessmask %o flags %x extsec length %u\n", when, uid, gid, mask, fl, ref.attr_length);
    acl_t acl = acl_get_link_np(path, ACL_TYPE_EXTENDED);
    if (acl) { char *t = acl_to_text(acl, NULL); printf("%s: acl %s\n", when, t ? t : "(text failed)"); if (t) acl_free(t); acl_free(acl); }
    else printf("%s: acl none (errno %d)\n", when, errno);
}

int main(int argc, char **argv)
{
    if (argc < 5) return 2;
    const char *path = argv[1], *hx = argv[4];
    struct attrlist al = { .bitmapcount = ATTR_BIT_MAP_COUNT, .commonattr = (attrgroup_t)strtoul(argv[2], NULL, 16) };
    unsigned long opt = strtoul(argv[3], NULL, 16);
    static unsigned char buf[4096]; size_t n = 0;
    for (const char *q = hx; q[0] && q[1] && n < sizeof buf; ) {
        if (q[0] == ' ') { q++; continue; }
        char t[3] = { q[0], q[1], 0 }; buf[n++] = (unsigned char)strtoul(t, NULL, 16); q += 2;
    }
    printf("ids: uid %u euid %u gid %u egid %u\n", getuid(), geteuid(), getgid(), getegid());
    printf("call: common %x options %lx size %zu\n", al.commonattr, opt, n);
    show("before", path);
    int r = setattrlist(path, &al, buf, n, (unsigned)opt);
    printf("setattrlist -> %d errno %d (%s)\n", r, r ? errno : 0, r ? strerror(errno) : "ok");
    show("after", path);
    return 0;
}
