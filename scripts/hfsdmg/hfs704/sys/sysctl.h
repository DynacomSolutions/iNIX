/* iNIX shim (INIX-605): Darwin sysctl names fsck_hfs uses. inix_compat.c answers hw.memsize; the rest fail (ENOENT), as for a kernel without HFS. */
#pragma once
#include <stddef.h>
#define CTL_VFS 3
struct vfsconf { unsigned int vfc_reserved1; char vfc_name[15]; int vfc_typenum; int vfc_refcount; int vfc_flags; unsigned int vfc_reserved2, vfc_reserved3; };
int getvfsbyname(const char *, struct vfsconf *);
int sysctl(int *, unsigned int, void *, size_t *, void *, size_t);
