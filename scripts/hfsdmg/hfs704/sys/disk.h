/* iNIX shim (INIX-605): the Darwin disk ioctls fsck_hfs issues. inix_compat.c answers them for a regular image file. */
#pragma once
#include <stdint.h>
#define DKIOCGETBLOCKSIZE  0x49580001UL
#define DKIOCGETBLOCKCOUNT 0x49580002UL
#define DKIOCGETFEATURES   0x49580003UL
#define DKIOCUNMAP         0x49580004UL
#define DKIOCSYNCHRONIZECACHE 0x49580005UL
#define DK_FEATURE_UNMAP 0x00000010
typedef struct { uint64_t offset; uint64_t length; } dk_extent_t;
typedef struct { dk_extent_t *extents; uint32_t extentsCount; uint32_t options; } dk_unmap_t;
