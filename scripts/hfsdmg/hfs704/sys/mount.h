/* iNIX shim (INIX-605): the part of Darwin <sys/mount.h> fsck_hfs uses. inix_compat.c reports no mounted file systems, which is true of an image file. */
#pragma once
#include <sys/types.h>
#include <sys/param.h>
#include <stdint.h>
#define MFSTYPENAMELEN 16
#ifndef MAXPATHLEN
#define MAXPATHLEN 1024
#endif
typedef struct { int32_t val[2]; } fsid_t_darwin;
struct statfs {
	uint32_t f_bsize; int32_t f_iosize; uint64_t f_blocks, f_bfree, f_bavail, f_files, f_ffree; fsid_t_darwin f_fsid;
	uid_t f_owner; uint32_t f_type, f_flags, f_fssubtype; char f_fstypename[MFSTYPENAMELEN]; char f_mntonname[MAXPATHLEN]; char f_mntfromname[MAXPATHLEN];
};
#define MNT_RDONLY 0x00000001
#define MNT_UPDATE 0x00010000
#define MNT_RELOAD 0x00040000
#define MNT_WAIT 1
#define MNT_NOWAIT 2
int statfs(const char *, struct statfs *);
int fstatfs(int, struct statfs *);
int getmntinfo(struct statfs **, int);
int getfsstat(struct statfs *, int, int);
int mount(const char *, const char *, int, void *);
