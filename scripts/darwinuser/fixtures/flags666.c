/* 10.INIX-666: chflags/fchflags keep BSD file flags and stat/fstat report them in st_flags (lsd sets UF_DATAVAULT
 * on its database directory, reopens it and checks the flag before it trusts the directory).
 *   flags666 DIR   prints "flags666: ok" */
#include <fcntl.h>
#include <stdio.h>
#include <sys/stat.h>
#include <unistd.h>

int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    char p[1024]; snprintf(p, sizeof p, "%s/flags666.d", argv[1]);
    rmdir(p);
    if (mkdir(p, 0755)) { perror("mkdir"); return 1; }
    int fd = open(p, O_RDONLY | O_DIRECTORY);
    if (fd < 0) { perror("open"); return 1; }
    if (fchflags(fd, 0x80)) { perror("fchflags"); return 1; }
    struct stat st;
    if (fstat(fd, &st) || st.st_flags != 0x80) { printf("flags666: fstat st_flags 0x%x\n", st.st_flags); return 1; }
    close(fd);
    if (chflags(p, 0x8) || stat(p, &st) || st.st_flags != 0x8) { printf("flags666: stat st_flags 0x%x\n", st.st_flags); return 1; }
    rmdir(p);
    printf("flags666: ok\n");
    return 0;
}
