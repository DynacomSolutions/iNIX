/* 15.815: deterministic host unit test for dxrun/sysvsem.h (Darwin <-> Linux SysV semaphore ABI). */
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/ipc.h>
#include <sys/sem.h>
#include "sysvsem.h"

#define CHECK(cond, msg) do { \
    if (!(cond)) { \
        fprintf(stderr, "sysvsem815_test: FAIL: %s (line %d)\n", msg, __LINE__); \
        exit(1); \
    } \
} while (0)

int main(void)
{
    /* 1. Verify Darwin arm64 and Linux aarch64 ABI struct sizes and offsets. */
    CHECK(sizeof(struct dx_darwin_ipc_perm) == 24, "darwin ipc_perm size == 24");
    CHECK(sizeof(struct dx_darwin_semid_ds) == 72, "darwin semid_ds size == 72");
    CHECK(offsetof(struct dx_darwin_semid_ds, sem_perm) == 0, "darwin sem_perm offset == 0");
    CHECK(offsetof(struct dx_darwin_semid_ds, sem_base) == 24, "darwin sem_base offset == 24");
    CHECK(offsetof(struct dx_darwin_semid_ds, sem_nsems) == 28, "darwin sem_nsems offset == 28");
    CHECK(offsetof(struct dx_darwin_semid_ds, sem_otime) == 32, "darwin sem_otime offset == 32");
    CHECK(offsetof(struct dx_darwin_semid_ds, sem_pad1) == 40, "darwin sem_pad1 offset == 40");
    CHECK(offsetof(struct dx_darwin_semid_ds, sem_ctime) == 44, "darwin sem_ctime offset == 44");
    CHECK(offsetof(struct dx_darwin_semid_ds, sem_pad2) == 52, "darwin sem_pad2 offset == 52");
    CHECK(offsetof(struct dx_darwin_semid_ds, sem_pad3) == 56, "darwin sem_pad3 offset == 56");

    CHECK(sizeof(struct dx_linux_ipc64_perm) == 48, "linux ipc64_perm size == 48");
    CHECK(sizeof(struct dx_linux_semid64_ds) == 88, "linux semid64_ds size == 88");
    CHECK(offsetof(struct dx_linux_semid64_ds, sem_otime) == 48, "linux sem_otime offset == 48");
    CHECK(offsetof(struct dx_linux_semid64_ds, sem_ctime) == 56, "linux sem_ctime offset == 56");
    CHECK(offsetof(struct dx_linux_semid64_ds, sem_nsems) == 64, "linux sem_nsems offset == 64");

    /* 2. Verify all 10 Darwin -> Linux semctl command translations and invalid inputs. */
    CHECK(dx_semctl_cmd(DX_D_IPC_RMID) == IPC_RMID, "IPC_RMID mapping");
    CHECK(dx_semctl_cmd(DX_D_IPC_SET)  == IPC_SET,  "IPC_SET mapping");
    CHECK(dx_semctl_cmd(DX_D_IPC_STAT) == IPC_STAT, "IPC_STAT mapping");
    CHECK(dx_semctl_cmd(DX_D_GETNCNT)  == GETNCNT,  "GETNCNT mapping");
    CHECK(dx_semctl_cmd(DX_D_GETPID)   == GETPID,   "GETPID mapping");
    CHECK(dx_semctl_cmd(DX_D_GETVAL)   == GETVAL,   "GETVAL mapping");
    CHECK(dx_semctl_cmd(DX_D_GETALL)   == GETALL,   "GETALL mapping");
    CHECK(dx_semctl_cmd(DX_D_GETZCNT)  == GETZCNT,  "GETZCNT mapping");
    CHECK(dx_semctl_cmd(DX_D_SETVAL)   == SETVAL,   "SETVAL mapping");
    CHECK(dx_semctl_cmd(DX_D_SETALL)   == SETALL,   "SETALL mapping");
    CHECK(dx_semctl_cmd(-1) == -1, "negative cmd rejected");
    CHECK(dx_semctl_cmd(10) == -1, "unknown cmd 10 rejected");
    CHECK(dx_semctl_cmd(99) == -1, "unknown cmd 99 rejected");

    /* 3. Verify Linux <-> Darwin semid_ds round-trip conversion. */
    struct dx_linux_semid64_ds lsrc = {0};
    lsrc.sem_perm.key  = 0x12345678;
    lsrc.sem_perm.uid  = 501;
    lsrc.sem_perm.gid  = 20;
    lsrc.sem_perm.cuid = 502;
    lsrc.sem_perm.cgid = 21;
    lsrc.sem_perm.mode = 0660;
    lsrc.sem_perm.seq  = 7;
    lsrc.sem_otime     = 1700000001;
    lsrc.sem_ctime     = 1700000002;
    lsrc.sem_nsems     = 3;

    struct dx_darwin_semid_ds dds;
    dx_semid_ds_to_darwin(&lsrc, &dds);
    CHECK(dds.sem_perm._key == 0x12345678, "to_darwin key");
    CHECK(dds.sem_perm.uid  == 501,        "to_darwin uid");
    CHECK(dds.sem_perm.gid  == 20,         "to_darwin gid");
    CHECK(dds.sem_perm.cuid == 502,        "to_darwin cuid");
    CHECK(dds.sem_perm.cgid == 21,         "to_darwin cgid");
    CHECK(dds.sem_perm.mode == 0660,       "to_darwin mode");
    CHECK(dds.sem_perm._seq == 7,          "to_darwin seq");
    CHECK(dds.sem_otime     == 1700000001, "to_darwin otime");
    CHECK(dds.sem_ctime     == 1700000002, "to_darwin ctime");
    CHECK(dds.sem_nsems     == 3,          "to_darwin nsems");

    struct dx_linux_semid64_ds ldst;
    dx_semid_ds_from_darwin(&dds, &ldst);
    CHECK(ldst.sem_perm.key  == lsrc.sem_perm.key,  "from_darwin key");
    CHECK(ldst.sem_perm.uid  == lsrc.sem_perm.uid,  "from_darwin uid");
    CHECK(ldst.sem_perm.gid  == lsrc.sem_perm.gid,  "from_darwin gid");
    CHECK(ldst.sem_perm.cuid == lsrc.sem_perm.cuid, "from_darwin cuid");
    CHECK(ldst.sem_perm.cgid == lsrc.sem_perm.cgid, "from_darwin cgid");
    CHECK(ldst.sem_perm.mode == lsrc.sem_perm.mode, "from_darwin mode");
    CHECK(ldst.sem_perm.seq  == lsrc.sem_perm.seq,  "from_darwin seq");
    CHECK(ldst.sem_otime     == lsrc.sem_otime,     "from_darwin otime");
    CHECK(ldst.sem_ctime     == lsrc.sem_ctime,     "from_darwin ctime");
    CHECK(ldst.sem_nsems     == lsrc.sem_nsems,     "from_darwin nsems");

    /* 4. Live Linux kernel SysV semaphore round-trip with IPC_PRIVATE and cleanup. */
    int id = semget(IPC_PRIVATE, 2, IPC_CREAT | 0600);
    CHECK(id >= 0, "semget(IPC_PRIVATE, 2)");
    int ok = 0;
    if (semctl(id, 0, dx_semctl_cmd(DX_D_SETVAL), 5) == 0 &&
        semctl(id, 0, dx_semctl_cmd(DX_D_GETVAL)) == 5) {
        struct sembuf sb = { 0, -2, IPC_NOWAIT };
        if (semop(id, &sb, 1) == 0 &&
            semctl(id, 0, dx_semctl_cmd(DX_D_GETVAL)) == 3) {
            unsigned short vals[2] = { 11, 22 };
            unsigned short out[2] = { 0, 0 };
            if (semctl(id, 0, dx_semctl_cmd(DX_D_SETALL), vals) == 0 &&
                semctl(id, 0, dx_semctl_cmd(DX_D_GETALL), out) == 0 &&
                out[0] == 11 && out[1] == 22) {
                ok = 1;
            }
        }
    }
    int rm = semctl(id, 0, dx_semctl_cmd(DX_D_IPC_RMID));
    CHECK(ok, "live semctl/semop round-trip");
    CHECK(rm == 0, "live IPC_RMID cleanup");

    printf("sysvsem815_test: ok (darwin_ds=72, linux_ds=88, 10 cmds + round-trip + live kernel ok)\n");
    return 0;
}
