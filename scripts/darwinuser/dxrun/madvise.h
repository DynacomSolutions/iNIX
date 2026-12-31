#ifndef DXRUN_MADVISE_H
#define DXRUN_MADVISE_H

/* Translate Darwin madvise(2) advice constants to Linux madvise(2) advice.
 *
 * Darwin (<sys/mman.h>):
 *   MADV_NORMAL        = 0
 *   MADV_RANDOM        = 1
 *   MADV_SEQUENTIAL    = 2
 *   MADV_WILLNEED      = 3
 *   MADV_DONTNEED      = 4  (reclaim hint only; MUST preserve page contents)
 *   MADV_FREE          = 5  (pages may be discarded/zeroed)
 *   MADV_FREE_REUSABLE = 7  (pages may be discarded/zeroed)
 *   MADV_FREE_REUSE    = 8
 *   MADV_CAN_REUSE     = 9
 *   MADV_ZERO          = 11
 *
 * Linux (<asm-generic/mman-common.h>):
 *   MADV_DONTNEED      = 4  (destructive: discards/zeroes anonymous pages)
 *   MADV_COLD          = 20 (Linux 5.4+: deactivates pages without discarding)
 *
 * Returns a positive Linux advice constant for advices handled directly via
 * host madvise(2), or 0 for advices that need special handling or are no-ops. */
#define DX_LINUX_MADV_DONTNEED 4
#define DX_LINUX_MADV_COLD     20

static inline int dx_madvise_linux_advice(int darwin_adv)
{
    switch (darwin_adv) {
    case 4: /* Darwin MADV_DONTNEED -> Linux MADV_COLD (preserves contents) */
        return DX_LINUX_MADV_COLD;
    case 5: /* Darwin MADV_FREE -> Linux MADV_DONTNEED (discard allowed) */
    case 7: /* Darwin MADV_FREE_REUSABLE -> Linux MADV_DONTNEED (discard allowed) */
        return DX_LINUX_MADV_DONTNEED;
    default:
        return 0;
    }
}

#endif
