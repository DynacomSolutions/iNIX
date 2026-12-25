/* 15.815: Darwin arm64 <-> Linux aarch64 SysV semaphore ABI translation.
 * Shared by dxrun (bsd.c) and host unit tests (sysvsem815_test.c).
 * Constants and struct layouts follow Darwin <sys/ipc.h>, <sys/sem.h>
 * and Linux <asm-generic/ipcbuf.h>, <asm-generic/sembuf.h>. */
#ifndef DX_SYSVSEM_H
#define DX_SYSVSEM_H

#include <stdint.h>

/* Darwin semctl commands (<sys/sem.h>, <sys/ipc.h>) */
#define DX_D_IPC_RMID 0
#define DX_D_IPC_SET  1
#define DX_D_IPC_STAT 2
#define DX_D_GETNCNT  3
#define DX_D_GETPID   4
#define DX_D_GETVAL   5
#define DX_D_GETALL   6
#define DX_D_GETZCNT  7
#define DX_D_SETVAL   8
#define DX_D_SETALL   9

/* Linux semctl commands (<linux/ipc.h>, <linux/sem.h>) */
#define DX_L_IPC_RMID 0
#define DX_L_IPC_SET  1
#define DX_L_IPC_STAT 2
#define DX_L_GETPID   11
#define DX_L_GETVAL   12
#define DX_L_GETALL   13
#define DX_L_GETNCNT  14
#define DX_L_GETZCNT  15
#define DX_L_SETVAL   16
#define DX_L_SETALL   17

#pragma pack(push, 4)
struct dx_darwin_ipc_perm {
    uint32_t uid;
    uint32_t gid;
    uint32_t cuid;
    uint32_t cgid;
    uint16_t mode;
    uint16_t _seq;
    int32_t  _key;
};

struct dx_darwin_semid_ds {
    struct dx_darwin_ipc_perm sem_perm;
    int32_t  sem_base;
    uint16_t sem_nsems;
    int64_t  sem_otime;
    int32_t  sem_pad1;
    int64_t  sem_ctime;
    int32_t  sem_pad2;
    int32_t  sem_pad3[4];
};
#pragma pack(pop)

struct dx_linux_ipc64_perm {
    int32_t  key;
    uint32_t uid;
    uint32_t gid;
    uint32_t cuid;
    uint32_t cgid;
    uint32_t mode;
    uint16_t seq;
    uint16_t __pad2;
    uint64_t __unused1;
    uint64_t __unused2;
};

struct dx_linux_semid64_ds {
    struct dx_linux_ipc64_perm sem_perm;
    int64_t  sem_otime;
    int64_t  sem_ctime;
    uint64_t sem_nsems;
    uint64_t __unused3;
    uint64_t __unused4;
};

/* Translate a Darwin semctl command to the Linux semctl command, or -1 if unsupported. */
static inline int dx_semctl_cmd(int dcmd)
{
    switch (dcmd) {
    case DX_D_IPC_RMID: return DX_L_IPC_RMID;
    case DX_D_IPC_SET:  return DX_L_IPC_SET;
    case DX_D_IPC_STAT: return DX_L_IPC_STAT;
    case DX_D_GETNCNT:  return DX_L_GETNCNT;
    case DX_D_GETPID:   return DX_L_GETPID;
    case DX_D_GETVAL:   return DX_L_GETVAL;
    case DX_D_GETALL:   return DX_L_GETALL;
    case DX_D_GETZCNT:  return DX_L_GETZCNT;
    case DX_D_SETVAL:   return DX_L_SETVAL;
    case DX_D_SETALL:   return DX_L_SETALL;
    default:            return -1;
    }
}

static inline void dx_semid_ds_to_darwin(const struct dx_linux_semid64_ds *src,
                                         struct dx_darwin_semid_ds *dst)
{
    unsigned char *p = (unsigned char *)dst;
    for (unsigned long i = 0; i < sizeof *dst; i++) p[i] = 0;
    dst->sem_perm.uid  = src->sem_perm.uid;
    dst->sem_perm.gid  = src->sem_perm.gid;
    dst->sem_perm.cuid = src->sem_perm.cuid;
    dst->sem_perm.cgid = src->sem_perm.cgid;
    dst->sem_perm.mode = (uint16_t)(src->sem_perm.mode & 0xffffu);
    dst->sem_perm._seq = src->sem_perm.seq;
    dst->sem_perm._key = src->sem_perm.key;
    dst->sem_nsems     = (uint16_t)(src->sem_nsems & 0xffffu);
    dst->sem_otime     = src->sem_otime;
    dst->sem_ctime     = src->sem_ctime;
}

static inline void dx_semid_ds_from_darwin(const struct dx_darwin_semid_ds *src,
                                           struct dx_linux_semid64_ds *dst)
{
    unsigned char *p = (unsigned char *)dst;
    for (unsigned long i = 0; i < sizeof *dst; i++) p[i] = 0;
    dst->sem_perm.key  = src->sem_perm._key;
    dst->sem_perm.uid  = src->sem_perm.uid;
    dst->sem_perm.gid  = src->sem_perm.gid;
    dst->sem_perm.cuid = src->sem_perm.cuid;
    dst->sem_perm.cgid = src->sem_perm.cgid;
    dst->sem_perm.mode = src->sem_perm.mode;
    dst->sem_perm.seq  = src->sem_perm._seq;
    dst->sem_nsems     = src->sem_nsems;
    dst->sem_otime     = src->sem_otime;
    dst->sem_ctime     = src->sem_ctime;
}

#endif
