/* 10.INIX-694: connect to an XPC service by name, as installd connects to com.apple.MobileInstallationHelperService
 * (xpc_connection_create, not a Mach service), send {ping: true} and print the reply or the error. Built for the iOS simulator by
 * scripts/darwinuser/oracle694c.sh and run there with `simctl spawn`.
 *   xpcclient694 NAME [mach]   with "mach": xpc_connection_create_mach_service instead
 * Exit 0 for a dictionary reply, 1 for an error or a timeout (10 s). */
#include <dispatch/dispatch.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <xpc/xpc.h>
/* unavailable in the iOS SDK, exported by the simulator's libxpc */
extern xpc_connection_t xpcclient694_mach(const char *, dispatch_queue_t, uint64_t) __asm("_xpc_connection_create_mach_service");

int main(int argc, char **argv)
{
    if (argc < 2) return 2;
    int mach = argc > 2 && !strcmp(argv[2], "mach");
    xpc_connection_t c = mach ? xpcclient694_mach(argv[1], NULL, 0) : xpc_connection_create(argv[1], NULL);
    xpc_connection_set_event_handler(c, ^(xpc_object_t e) {
        char *d = xpc_copy_description(e);
        printf("xpcclient694: event %s\n", d);
        free(d);
    });
    xpc_connection_resume(c);
    xpc_object_t m = xpc_dictionary_create(NULL, NULL, 0);
    xpc_dictionary_set_bool(m, "ping", true);
    dispatch_semaphore_t s = dispatch_semaphore_create(0);
    __block int rc = 1;
    xpc_connection_send_message_with_reply(c, m, dispatch_get_global_queue(0, 0), ^(xpc_object_t r) {
        char *d = xpc_copy_description(r);
        for (char *p = d; p && *p; p++) if (*p == '\n') *p = ' ';
        printf("xpcclient694: %s reply %s\n", mach ? "mach" : "service", d);
        free(d);
        rc = xpc_get_type(r) == XPC_TYPE_DICTIONARY ? 0 : 1;
        dispatch_semaphore_signal(s);
    });
    if (dispatch_semaphore_wait(s, dispatch_time(DISPATCH_TIME_NOW, 10 * NSEC_PER_SEC))) printf("xpcclient694: timeout\n");
    return rc;
}
