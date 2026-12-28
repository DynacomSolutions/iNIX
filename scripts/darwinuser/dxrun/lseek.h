#ifndef DXRUN_LSEEK_H
#define DXRUN_LSEEK_H

/* Translate Darwin lseek(2) whence constants to Linux whence constants.
 * Darwin (<sys/unistd.h>): SEEK_SET=0, SEEK_CUR=1, SEEK_END=2, SEEK_HOLE=3, SEEK_DATA=4.
 * Linux  (<unistd.h>):     SEEK_SET=0, SEEK_CUR=1, SEEK_END=2, SEEK_DATA=3, SEEK_HOLE=4.
 * Returns -1 for any unsupported whence (caller returns -EINVAL). */
static inline int dx_lseek_whence(int darwin_whence)
{
    switch (darwin_whence) {
    case 0: /* SEEK_SET */
    case 1: /* SEEK_CUR */
    case 2: /* SEEK_END */
        return darwin_whence;
    case 3: /* Darwin SEEK_HOLE -> Linux SEEK_HOLE */
        return 4;
    case 4: /* Darwin SEEK_DATA -> Linux SEEK_DATA */
        return 3;
    default:
        return -1;
    }
}

#endif
