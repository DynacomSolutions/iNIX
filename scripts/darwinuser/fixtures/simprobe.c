/* 10.INIX-663: a plain iOS simulator program for comparing `simctl spawn` and `simctl launch` on the Mac with scripts/darwinuser/simctl.py
 * on Linux. It prints its arguments, working directory and whole environment (sorted), one line to stderr, and exits with the code in
 * its first argument (default 0). It is also the executable of the test app InixProbe.app (scripts/darwinuser/oracle663.sh). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

extern char **environ;

static int cmp(const void *a, const void *b) { return strcmp(*(char *const *)a, *(char *const *)b); }

int main(int argc, char **argv)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    printf("simprobe: argc %d\n", argc);
    for (int i = 1; i < argc; i++) printf("simprobe: arg %d %s\n", i, argv[i]);
    char cwd[1024];
    printf("simprobe: cwd %s\n", getcwd(cwd, sizeof cwd) ? cwd : "?");
    int n = 0;
    while (environ[n]) n++;
    char **e = malloc((size_t)(n + 1) * sizeof *e);
    memcpy(e, environ, (size_t)n * sizeof *e);
    qsort(e, (size_t)n, sizeof *e, cmp);
    for (int i = 0; i < n; i++) printf("simprobe: env %s\n", e[i]);
    fprintf(stderr, "simprobe: stderr line\n");
    return argc > 1 ? atoi(argv[1]) : 0;
}
