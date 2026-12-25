/* 10.INIX-694: what ATTR_DIR_ENTRYCOUNT (with ATTR_DIR_LINKCOUNT and MOUNTSTATUS, common OBJTYPE) says for a directory, by path
 * (getattrlist) and by descriptor (fgetattrlist, as MobileInstallationHelperService's staging copy asks it: dir 0x6), next to st_nlink.
 *   entrycount694 DIR... */
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <sys/attr.h>
#include <sys/stat.h>
int main(int argc, char **argv)
{
    for (int i = 1; i < argc; i++) {
        struct attrlist al = { .bitmapcount = ATTR_BIT_MAP_COUNT, .commonattr = ATTR_CMN_OBJTYPE,
                               .dirattr = ATTR_DIR_LINKCOUNT | ATTR_DIR_ENTRYCOUNT | ATTR_DIR_MOUNTSTATUS };
        struct { unsigned len; unsigned type; unsigned link, ent, mnt; } __attribute__((packed)) b;
        struct stat st; lstat(argv[i], &st);
        int r = getattrlist(argv[i], &al, &b, sizeof b, 0);
        printf("%s: nlink %u; getattrlist %d linkcount %u entrycount %u mountstatus %u\n", argv[i], st.st_nlink, r, b.link, b.ent, b.mnt);
        int fd = open(argv[i], O_RDONLY | O_DIRECTORY);
        memset(&b, 0, sizeof b); r = fgetattrlist(fd, &al, &b, sizeof b, 0);
        printf("%s: fgetattrlist %d linkcount %u entrycount %u mountstatus %u\n", argv[i], r, b.link, b.ent, b.mnt);
        close(fd);
    }
    return 0;
}
