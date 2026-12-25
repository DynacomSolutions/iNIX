/* 10.INIX-713: our own probe of the sandbox extension API on the Mac (observed behaviour only). It calls the libsandbox entry
 * points that Apple's open-source WebKit declares in Source/WTF/wtf/spi/darwin/SandboxSPI.h and prints what comes back: the
 * token, its length and fields, and what consume and release answer for good, altered and empty tokens. Nothing in it reads
 * Apple code; it is an ordinary client program. Build: clang -o sbext sbext.c -lbsm (libSystem exports the sandbox calls). */
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <bsm/libbsm.h>
#include <mach/mach.h>

char *sandbox_extension_issue_file(const char *extension_class, const char *path, uint32_t flags);
char *sandbox_extension_issue_generic(const char *extension_class, uint32_t flags);
char *sandbox_extension_issue_file_to_process(const char *extension_class, const char *path, uint32_t flags, audit_token_t);
int64_t sandbox_extension_consume(const char *extension_token);
int sandbox_extension_release(int64_t extension_handle);
extern const char *const APP_SANDBOX_READ;
extern const char *const APP_SANDBOX_READ_WRITE;

static void show(const char *what, char *t, int err)
{
    if (!t) { printf("%s: NULL errno %d (%s)\n", what, err, strerror(err)); return; }
    printf("%s: length %zu\n  token %s\n  fields", what, strlen(t), t);
    int n = 0; for (char *p = t, *q; p; p = q) { q = strchr(p, ';'); size_t l = q ? (size_t)(q - p) : strlen(p);
        printf(" [%d:%zu]", n++, l); if (q) q++; }
    printf(" (%d fields; separator ';')\n", n);
}

static void consume(const char *what, const char *t)
{
    errno = 0; int64_t h = sandbox_extension_consume(t); int e = errno;
    printf("consume %s: %lld errno %d (%s)\n", what, (long long)h, e, e ? strerror(e) : "-");
    if (h >= 0) { errno = 0; int r = sandbox_extension_release(h); e = errno; printf("  release %lld: %d errno %d\n", (long long)h, r, e); }
}

int main(int argc, char **argv)
{
    const char *dir = argc > 1 ? argv[1] : "/tmp";
    printf("APP_SANDBOX_READ \"%s\" APP_SANDBOX_READ_WRITE \"%s\"\n", APP_SANDBOX_READ, APP_SANDBOX_READ_WRITE);
    const char *classes[] = { "com.apple.app-sandbox.read", "com.apple.app-sandbox.read-write", "com.apple.sandbox.container" };
    char *tok[3];
    for (int i = 0; i < 3; i++) {
        char w[200]; errno = 0; tok[i] = sandbox_extension_issue_file(classes[i], dir, 0);
        snprintf(w, sizeof w, "issue_file(%s, %s, 0)", classes[i], dir); show(w, tok[i], errno);
    }
    errno = 0; char *again = sandbox_extension_issue_file(classes[1], dir, 0); show("issue_file again (read-write)", again, errno);
    if (again && tok[1]) printf("same as first: %s\n", strcmp(again, tok[1]) ? "no" : "yes");
    errno = 0; char *nx = sandbox_extension_issue_file(classes[1], "/nonexistent/inix713", 0); show("issue_file nonexistent path", nx, errno);
    errno = 0; char *rel = sandbox_extension_issue_file(classes[1], "relative/path", 0); show("issue_file relative path", rel, errno);
    for (uint32_t f = 1; f <= 4; f <<= 1) { char w[80]; errno = 0; char *t = sandbox_extension_issue_file(classes[1], dir, f);
        snprintf(w, sizeof w, "issue_file flags 0x%x", f); show(w, t, errno); free(t); }
    audit_token_t at; mach_msg_type_number_t n = TASK_AUDIT_TOKEN_COUNT;
    if (task_info(mach_task_self(), TASK_AUDIT_TOKEN, (task_info_t)&at, &n) == KERN_SUCCESS) {
        printf("own audit token pid %d pidversion %d\n", audit_token_to_pid(at), audit_token_to_pidversion(at));
        errno = 0; char *tp = sandbox_extension_issue_file_to_process(classes[2], dir, 0, at); show("issue_file_to_process(container, self)", tp, errno);
        if (tp) consume("to_process token", tp);
        free(tp);
    }
    for (int i = 0; i < 3; i++) if (tok[i]) { char w[80]; snprintf(w, sizeof w, "issued %s", classes[i]); consume(w, tok[i]); }
    if (tok[1]) {
        consume("same token a second time", tok[1]);
        char *bad = strdup(tok[1]); bad[0] = bad[0] == '0' ? '1' : '0'; consume("first character changed", bad);
        char *bad2 = strdup(tok[1]); size_t l = strlen(bad2); bad2[l - 1] = bad2[l - 1] == 'a' ? 'b' : 'a'; consume("last character changed", bad2);
        char *cut = strdup(tok[1]); cut[strlen(cut) / 2] = 0; consume("cut in half", cut);
    }
    consume("empty string", "");
    consume("garbage", "not-a-token");
    errno = 0; int r = sandbox_extension_release(123456789); printf("release unknown handle: %d errno %d\n", r, errno);
    return 0;
}
