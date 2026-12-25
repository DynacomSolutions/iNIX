/* iNIX shim (INIX-605): Darwin <sys/cdefs.h> attributes and types that Apple's hfs-704 fsck_hfs uses; forced in with -include. */
#pragma once
#include <sys/cdefs.h>
#include <sys/types.h>
#include <stdint.h>
#ifndef __printflike
#define __printflike(f, a) __attribute__((format(printf, f, a)))
#endif
#ifndef __unused
#define __unused __attribute__((unused))
#endif
typedef char uuid_string_t[37];
#include <stdio.h>
char *fgetln(FILE *, size_t *);  /* BSD libc; inix_compat.c */
#include <stdarg.h>
#include <limits.h>
#include <fcntl.h>
#ifndef O_EXLOCK
#define O_EXLOCK 0  /* Darwin open(2) lock flag; the image is a private temporary copy */
#endif
#ifndef O_SHLOCK
#define O_SHLOCK 0
#endif
#define F_FREEZE_FS 0x49580101  /* Darwin fcntls: fail with EINVAL on Linux, only reached for a mounted volume */
#define F_THAW_FS   0x49580102
#define F_FULLFSYNC 0x49580103
#define F_NOCACHE   0x49580104
#define ioctl inix_ioctl  /* DKIOC* on a regular file: inix_compat.c */
#include <signal.h>
#ifndef SIGINFO
#define SIGINFO SIGUSR1  /* Darwin status signal; nothing sends it here */
#endif
#define __APPLE_API_PRIVATE 1   /* as Darwin <sys/appleapiopts.h> sets it for system tools */
#define __APPLE_API_UNSTABLE 1
#ifndef XATTR_MAXNAMELEN
#define XATTR_MAXNAMELEN 127    /* Darwin <sys/xattr.h> */
#endif
int sysctlbyname(const char *, void *, size_t *, void *, size_t);  /* inix_compat.c: hw.memsize only */
#ifndef __cplusplus
typedef _Bool bool;  /* not <stdbool.h>: SRuntime.h declares true and false itself */
#endif
#ifndef TRUE
#define TRUE 1
#define FALSE 0
#endif
#define KAUTH_FILESEC_XATTR "com.apple.system.Security"  /* Darwin <sys/kauth.h> */
#ifndef UF_IMMUTABLE
#define UF_NODUMP 0x00000001     /* Darwin <sys/stat.h> BSD file flags */
#define UF_IMMUTABLE 0x00000002
#define UF_APPEND 0x00000004
#define UF_COMPRESSED 0x00000020
#define UF_HIDDEN 0x00008000
#define SF_IMMUTABLE 0x00020000
#define SF_APPEND 0x00040000
#endif
