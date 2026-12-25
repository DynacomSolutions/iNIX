/* 10.INIX-751: the probe job of the launchd user agent lane (scripts/darwinuser/launchd751.sh). launchd (or iNIX's launchctl stand-in)
 * starts it from a job plist. It records what the job sees, reaches the network as a consumer's host agent does, and then keeps running:
 *   agent751 serve PORT      print the environment names, cwd, stdin kind and identity; connect to 127.0.0.1:PORT, send "hello <label>",
 *                            read one reply line, print "attested and ready"; then wait. SIGTERM: print "got SIGTERM" and exit 0.
 *   agent751 exit CODE       print the same start record and exit with CODE at once (a job that is not kept alive)
 * Every line goes to stdout, unbuffered, so StandardOutPath shows each line as it is written. */
#include <arpa/inet.h>
#include <errno.h>
#include <netinet/in.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

extern char **environ;

static volatile sig_atomic_t term;
static void on_term(int s) { (void)s; term = 1; }

static int cmp(const void *a, const void *b) { return strcmp(*(char *const *)a, *(char *const *)b); }

static void start_record(void)
{
    char cwd[1024];
    struct stat st;
    printf("start pid=%d ppid=%d uid=%d euid=%d\n", getpid(), getppid(), getuid(), geteuid());
    printf("cwd=%s\n", getcwd(cwd, sizeof cwd) ? cwd : "?");
    printf("stdin=%s\n", fstat(0, &st) != 0 ? "closed" : S_ISCHR(st.st_mode) ? "chr" : S_ISFIFO(st.st_mode) ? "fifo" : S_ISREG(st.st_mode) ? "file" : "other");
    int n = 0;
    for (char **e = environ; *e; e++) n++;
    char **names = calloc(n + 1, sizeof *names);
    for (int i = 0; i < n; i++) {
        size_t k = strcspn(environ[i], "=");
        names[i] = strndup(environ[i], k);
    }
    qsort(names, n, sizeof *names, cmp);
    printf("env");
    for (int i = 0; i < n; i++) printf(" %s", names[i]);
    printf("\n");
    const char *v = getenv("PROBE_VALUE");
    printf("PROBE_VALUE=%s\n", v ? v : "(unset)");
    v = getenv("XPC_SERVICE_NAME");
    printf("XPC_SERVICE_NAME=%s\n", v ? v : "(unset)");
}

int main(int argc, char **argv)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    if (argc < 3) { fprintf(stderr, "usage: agent751 serve PORT | exit CODE\n"); return 2; }
    start_record();
    if (strcmp(argv[1], "exit") == 0) { printf("exiting %d\n", atoi(argv[2])); return atoi(argv[2]); }
    signal(SIGTERM, on_term);
    int s = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in a = { .sin_family = AF_INET, .sin_port = htons((unsigned short)atoi(argv[2])) };
#ifdef __APPLE__
    a.sin_len = sizeof a;
#endif
    inet_pton(AF_INET, "127.0.0.1", &a.sin_addr);
    if (s < 0 || connect(s, (struct sockaddr *)&a, sizeof a) != 0) { printf("connect failed errno=%d\n", errno); return 1; }
    const char *label = getenv("XPC_SERVICE_NAME");
    char msg[256];
    int m = snprintf(msg, sizeof msg, "hello %s\n", label ? label : "?");
    if (write(s, msg, (size_t)m) != m) { printf("send failed errno=%d\n", errno); return 1; }
    char buf[256];
    size_t got = 0;
    while (got < sizeof buf - 1) {
        ssize_t r = read(s, buf + got, 1);
        if (r <= 0 || buf[got] == '\n') break;
        got++;
    }
    buf[got] = 0;
    printf("reply=%s\n", buf);
    close(s);
    printf("attested and ready\n");
    while (!term) pause();
    printf("got SIGTERM\n");
    return 0;
}
