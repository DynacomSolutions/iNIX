/* 10.INIX-694: an XPC service (XPCService, ServiceType System), the same job type as com.apple.MobileInstallationHelperService. Before
 * xpc_main it sends launchd the request the helper sends (routine 0x2ce, {self: true, type: 6}: the caller's own job) through libxpc's
 * pipe interface and writes launchd's whole reply to OUT_FILE (a compile-time path; the service has no stdout). Then xpc_main, which
 * answers every message with {pong: true}. Built by scripts/darwinuser/oracle694c.sh for the iOS simulator. Observation only: the
 * request is the helper's own (artifacts/inix-694/helper-service-checkin.txt), no other launchd routine is sent. */
#include <dlfcn.h>
#include <mach/mach.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <xpc/xpc.h>
extern mach_port_t bootstrap_port;
/* the iOS SDK marks xpc_main unavailable, but the simulator's libxpc exports it (as lshost.c reaches mach_msg on watchOS) */
extern void xpc694_main(xpc_connection_handler_t) __asm("_xpc_main") __attribute__((noreturn));
#ifndef OUT_FILE
#define OUT_FILE "/tmp/xpc694.txt"
#endif

static void line(FILE *f, const char *k, const char *s)
{
    fprintf(f, "xpc694: %s ", k);
    for (; s && *s; s++) fputc(*s == '\n' ? ' ' : *s, f);
    fputc('\n', f);
}

static void handler(xpc_connection_t c)
{
    xpc_connection_set_event_handler(c, ^(xpc_object_t m) {
        if (xpc_get_type(m) != XPC_TYPE_DICTIONARY) return;
        xpc_object_t r = xpc_dictionary_create_reply(m);
        if (!r) return;
        xpc_dictionary_set_bool(r, "pong", true);
        xpc_dictionary_set_int64(r, "pid", getpid());
        xpc_connection_send_message(c, r);
    });
    xpc_connection_resume(c);
}

int main(void)
{
    FILE *f = fopen(OUT_FILE, "a");
    if (!f) f = stderr;
    setvbuf(f, NULL, _IONBF, 0);
    fprintf(f, "xpc694: started pid %d ppid %d\n", getpid(), getppid());
    line(f, "env XPC_SERVICE_NAME", getenv("XPC_SERVICE_NAME"));
    line(f, "env XPC_FLAGS", getenv("XPC_FLAGS"));
    typedef void *(*pcreate_t)(mach_port_t, uint64_t);
    typedef int (*proutine_t)(void *, uint64_t, xpc_object_t, xpc_object_t *, uint64_t);
    pcreate_t pcreate = (pcreate_t)dlsym(RTLD_DEFAULT, "xpc_pipe_create_from_port");
    proutine_t proutine = (proutine_t)dlsym(RTLD_DEFAULT, "_xpc_pipe_interface_routine");
    fprintf(f, "xpc694: pipe %s routine %s\n", pcreate ? "yes" : "no", proutine ? "yes" : "no");
    if (pcreate && proutine) {
        void *pipe = pcreate(bootstrap_port, 0);
        xpc_object_t m = xpc_dictionary_create(NULL, NULL, 0), r = NULL;
        xpc_dictionary_set_bool(m, "self", true);
        xpc_dictionary_set_uint64(m, "type", 6);
        int e = proutine(pipe, 0x2ce, m, &r, 0);
        char *dsc = r ? xpc_copy_description(r) : NULL;
        fprintf(f, "xpc694: 0x2ce rc %d\n", e);
        line(f, "0x2ce reply", dsc ? dsc : "(none)");
        free(dsc);
        /* each top-level key, its XPC type name, so the shape is clear without parsing the description */
        if (r && xpc_get_type(r) == XPC_TYPE_DICTIONARY)
            xpc_dictionary_apply(r, ^bool(const char *k, xpc_object_t v) {
                fprintf(f, "xpc694: key %s type %s\n", k, xpc_type_get_name(xpc_get_type(v)));
                return true;
            });
    }
    fprintf(f, "xpc694: xpc_main\n");
    if (f != stderr) fclose(f);
    xpc694_main(handler);
}
