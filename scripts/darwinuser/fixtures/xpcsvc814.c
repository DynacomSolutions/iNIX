/* 14.INIX-814 (G3): a bundled XPC service started through launchd's routine 0x2c6, as WebKit's helpers are. One source, two programs:
 *   xpcsvc814           the client (a macOS app's main program): xpc_connection_create("com.inix.xpcsvc814", NULL), sends {ping: 814}, waits for the
 *                       reply; the same for "com.inix.xpcsvc814.fw" (a framework's service). Prints "xpcsvc814: reply ok ..." per service that
 *                       answered, else "xpcsvc814: FAIL ..." (exit 1). Then "xpcsvc814: main thread ok service NAME" when the service ran its
 *                       main queue on the main thread, in the main run loop: its Info.plist says RunLoopType NSRunLoop (the plist of one service is XML, of the other
 *                       binary), which launchd passes in the xpcservice-dict; without it libxpc runs dispatch_main (WebKit's services trap).
 *   xpcsvc814 -service  built as <app>/Contents/XPCServices/com.inix.xpcsvc814.xpc/Contents/MacOS/com.inix.xpcsvc814 (-DXPCSVC814_SERVICE): xpc_main;
 *                       answers every message with {pong: ping, pid, service: XPC_SERVICE_NAME}.
 *   xpcsvc814 (-DXPCSVC814_MULTI)  the client of the _MultipleInstances service com.inix.xpcsvc814.mi: pings it on two instance UUIDs and on the first
 *                       again; "xpcsvc814: instances ok" when the pids differ and the repeated one is the first.
 * scripts/darwinuser/xpcsvc814_linux.sh builds the app and runs it under lshost and machbroker. */
#include <CoreFoundation/CoreFoundation.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <uuid/uuid.h>
#include <xpc/xpc.h>

#define SVC "com.inix.xpcsvc814"        /* <app>/Contents/XPCServices/NAME.xpc */
#define SVC_MI "com.inix.xpcsvc814.mi"  /* an app service whose Info.plist sets _MultipleInstances (-DXPCSVC814_MULTI builds the client for it) */
#define SVC_FW "com.inix.xpcsvc814.fw"  /* <app>/Contents/Frameworks/F814.framework/Versions/A/XPCServices/NAME.xpc */

#ifdef XPCSVC814_SERVICE
/* A block on the main queue runs on the main thread. With RunLoopType NSRunLoop the main CFRunLoop drains the queue (it has a current mode); with
 * the default, libxpc runs dispatch_main, which drains it with no run loop (no current mode). WebKit's initialisation checks the former. */
static int on_main_runloop;
static void handler(xpc_connection_t c)
{
    dispatch_sync(dispatch_get_main_queue(), ^{
        CFStringRef mode = CFRunLoopCopyCurrentMode(CFRunLoopGetMain());
        on_main_runloop = pthread_main_np() && mode;
        if (mode) CFRelease(mode);
    });
    xpc_connection_set_event_handler(c, ^(xpc_object_t m) {
        if (xpc_get_type(m) != XPC_TYPE_DICTIONARY) return;
        xpc_object_t r = xpc_dictionary_create_reply(m);
        if (!r) return;
        xpc_dictionary_set_int64(r, "pong", xpc_dictionary_get_int64(m, "ping"));
        xpc_dictionary_set_int64(r, "pid", getpid());
        xpc_dictionary_set_bool(r, "main", on_main_runloop);
        xpc_dictionary_set_string(r, "service", getenv("XPC_SERVICE_NAME") ? getenv("XPC_SERVICE_NAME") : "");
        xpc_connection_send_message(c, r);
    });
    xpc_connection_resume(c);
}

int main(void)
{
    xpc_main(handler);
}
#else
/* WebKit (ProcessLauncher) sets a bootstrap dictionary on the connection before it resumes it; libxpc then sends launchd routine 0x2c6 with
 * that dictionary. The call is libxpc's SPI. */
extern void xpc_connection_set_bootstrap(xpc_connection_t, xpc_object_t);
extern void xpc_connection_set_instance(xpc_connection_t, const unsigned char *uuid);

static long long g_pid;   /* the pid the last reply named */
static int ping(const char *name, const unsigned char *inst)
{
    xpc_connection_t c = xpc_connection_create(name, NULL);
    if (inst) xpc_connection_set_instance(c, inst);
    xpc_object_t langs = xpc_array_create(NULL, 0), entry = xpc_dictionary_create(NULL, NULL, 0), boot = xpc_dictionary_create(NULL, NULL, 0);
    xpc_array_set_string(langs, XPC_ARRAY_APPEND, "en");
    xpc_dictionary_set_value(entry, "MainBundleLanguages", langs);
    xpc_dictionary_set_value(boot, "_NSBundleEntry", entry);
    xpc_connection_set_bootstrap(c, boot);
    xpc_connection_set_event_handler(c, ^(xpc_object_t e) { (void)e; });
    xpc_connection_resume(c);
    xpc_object_t m = xpc_dictionary_create(NULL, NULL, 0);
    xpc_dictionary_set_int64(m, "ping", 814);
    xpc_object_t r = xpc_connection_send_message_with_reply_sync(c, m);
    if (xpc_get_type(r) == XPC_TYPE_DICTIONARY && xpc_dictionary_get_int64(r, "pong") == 814 && xpc_dictionary_get_int64(r, "pid") != getpid()
        && !strcmp(xpc_dictionary_get_string(r, "service"), name)) {
        g_pid = xpc_dictionary_get_int64(r, "pid");
        printf("xpcsvc814: reply ok service %s\n", name);
        if (!xpc_dictionary_get_bool(r, "main")) { printf("xpcsvc814: FAIL %s its main queue did not run in the main run loop (RunLoopType)\n", name); return 1; }
        printf("xpcsvc814: main thread ok service %s\n", name);
        return 0;
    }
    char *d = xpc_copy_description(r);
    printf("xpcsvc814: FAIL no reply from %s: %s\n", name, d ? d : "?");
    return 1;
}

#ifdef XPCSVC814_MULTI
/* _MultipleInstances: launchd runs one job for each instance UUID of xpc_connection_set_instance (WebKit: one WebContent process per page).
 * Two UUIDs must give two service processes, and the first UUID again the first process. */
int main(void)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    uuid_t a = { 0x81, 4, 1 }, b = { 0x81, 4, 2 };
    if (ping(SVC_MI, a)) return 1;
    long long pa = g_pid;
    if (ping(SVC_MI, b)) return 1;
    long long pb = g_pid;
    if (ping(SVC_MI, a)) return 1;
    long long pc = g_pid;
    if (pa == pb || pa != pc) { printf("xpcsvc814: FAIL instances: first %lld second %lld first again %lld\n", pa, pb, pc); return 1; }
    printf("xpcsvc814: instances ok pids %lld %lld %lld\n", pa, pb, pc);
    return 0;
}
#else
int main(void)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    int bad = ping(SVC, NULL);
    bad |= ping(SVC_FW, NULL);
    return bad;
}
#endif
#endif
