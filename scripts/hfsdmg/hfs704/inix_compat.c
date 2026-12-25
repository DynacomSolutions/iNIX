/* iNIX shim (INIX-605): Darwin libc and kernel calls Apple's hfs-704 fsck_hfs makes, for checking an image file on Linux.
   Built without inix_compat.h, so ioctl here is glibc's. */
#define _GNU_SOURCE
#include <errno.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <unistd.h>
#include <linux/fs.h>
#include "sys/disk.h"
#include "sys/sysctl.h"
struct statfs; struct statfs_darwin;

/* BSD fgetln: a line without a terminating NUL, valid until the next call. */
char *fgetln(FILE *f, size_t *len)
{
	static char *buf; static size_t cap; ssize_t n = getline(&buf, &cap, f);
	if (n <= 0) { *len = 0; return NULL; }
	*len = (size_t)n; return buf;
}

/* DKIOCGETBLOCKSIZE and DKIOCGETBLOCKCOUNT for a regular file (512-byte blocks, as a Darwin disk image device) or a Linux block device.
   DKIOCGETFEATURES fails, so fsck_hfs never trims; DKIOCUNMAP and DKIOCSYNCHRONIZECACHE fail too. Anything else goes to the kernel. */
int inix_ioctl(int fd, unsigned long req, ...)
{
	va_list ap; va_start(ap, req); void *arg = va_arg(ap, void *); va_end(ap);
	struct stat st;
	if (req == DKIOCGETBLOCKSIZE || req == DKIOCGETBLOCKCOUNT) {
		if (fstat(fd, &st) != 0) return -1;
		uint64_t size; uint32_t bs = 512;
		if (S_ISREG(st.st_mode)) size = (uint64_t)st.st_size;
		else if (S_ISBLK(st.st_mode)) { int ss; if (ioctl(fd, BLKGETSIZE64, &size) != 0 || ioctl(fd, BLKSSZGET, &ss) != 0) return -1; bs = (uint32_t)ss; }
		else { errno = ENOTTY; return -1; }
		if (req == DKIOCGETBLOCKSIZE) *(uint32_t *)arg = bs; else *(uint64_t *)arg = size / bs;
		return 0;
	}
	if (req == DKIOCGETFEATURES || req == DKIOCUNMAP || req == DKIOCSYNCHRONIZECACHE) { errno = ENOTTY; return -1; }
	return ioctl(fd, req, arg);
}

/* Mounts: none is reported, which is true of the image file fsck_hfs is given here. */
int statfs(const char *p, struct statfs *s) { (void)p; (void)s; errno = ENOENT; return -1; }
int fstatfs(int fd, struct statfs *s) { (void)fd; (void)s; errno = ENOENT; return -1; }
int getmntinfo(struct statfs **s, int flags) { (void)flags; *s = NULL; return 0; }
int getfsstat(struct statfs *s, int size, int flags) { (void)s; (void)size; (void)flags; return 0; }
int mount(const char *t, const char *d, int f, void *a) { (void)t; (void)d; (void)f; (void)a; errno = ENOTSUP; return -1; }

/* sysctl: hw.memsize (sizes the cache); nothing else exists, so the kernel journal replay is reported as unavailable. */
int sysctlbyname(const char *name, void *old, size_t *oldlen, void *new, size_t newlen)
{
	(void)new; (void)newlen;
	if (strcmp(name, "hw.memsize") == 0 && old && oldlen && *oldlen == sizeof(uint64_t)) {
		*(uint64_t *)old = (uint64_t)sysconf(_SC_PHYS_PAGES) * (uint64_t)sysconf(_SC_PAGESIZE); return 0;
	}
	errno = ENOENT; return -1;
}
int getvfsbyname(const char *n, struct vfsconf *v) { (void)n; (void)v; errno = ENOENT; return -1; }
int sysctl(int *m, unsigned int c, void *o, size_t *ol, void *nw, size_t nl) { (void)m; (void)c; (void)o; (void)ol; (void)nw; (void)nl; errno = ENOENT; return -1; }

/* Apple's build generates this with vers_string; fsck_hfs prints the PROJECT part. */
#ifndef INIX_HFS_PROJECT
#error "build with -DINIX_HFS_PROJECT=\"hfs-<tag>\""
#endif
const unsigned char fsck_hfsVersionString[] = "@(#)PROGRAM:fsck_hfs  PROJECT:" INIX_HFS_PROJECT "\n";

/* External journal device lookup goes through IOKit (dfalib/uuid.c, not built). There is no such device for an image file. */
int OpenDeviceByUUID(void *uuidp, char **namep) { (void)uuidp; (void)namep; errno = ENODEV; return -1; }
