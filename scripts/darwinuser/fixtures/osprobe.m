/* 14.INIX-830: what launchd and RunningBoard say about a launchd daemon's process (SpringBoard, the CoreSimulator bridge, backboardd, ...).
 * A simulator command-line tool, run inside the booted device with `simctl spawn` on the Mac (scripts/darwinuser/osservice830.sh) and as an
 * lshost client on Linux. For each pid: RunningBoard's handle and identity, LASSProperties4RB, and launchd's raw 0x2c8 {pid} reply.
 *   osprobe [-o FILE] [-l MACH_SERVICE] [-e STREAM,STREAM...] label=LABEL... PID[=NAME]... | self[=NAME]   (-o: append the lines to FILE; a launchd_sim job's StandardOutPath is rooted)
 *     (self: this process, as a launchd daemon asks about itself)
 *     (-e: set an event-stream handler for each STREAM, as a daemon does (xpc_set_event_stream_handler, <xpc/xpc.h>): 14.INIX-838, whether
 *     launchd then lists the stream as an endpoint with Active true, and a stream the plist has no LaunchEvents for, as a run-time one)
 * One line per fact, prefixed "osp: NAME ". Only class and selector names are used, through the Objective-C runtime. */
#import <Foundation/Foundation.h>
#include <dlfcn.h>
#include <mach/mach.h>
#include <objc/message.h>
#include <objc/runtime.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <xpc/xpc.h>
extern mach_port_t bootstrap_port;

static const char *d(id o) { return o ? [[[o description] stringByReplacingOccurrencesOfString:@"\n" withString:@" "] UTF8String] : "(nil)"; }

int main(int argc, char **argv)
{
    @autoreleasepool {
        int a0 = 1;
        if (argc > 2 && !strcmp(argv[1], "-o")) { if (!freopen(argv[2], "a", stdout)) return 3; dup2(fileno(stdout), 2); a0 = 3; }
        mach_port_t ckp = MACH_PORT_NULL;
        if (argc > a0 + 1 && !strcmp(argv[a0], "-l")) {  /* check in the job's Mach service first, as a daemon does */
            typedef kern_return_t (*ck_t)(mach_port_t, const char *, mach_port_t *);
            ck_t ck = (ck_t)dlsym(RTLD_DEFAULT, "bootstrap_check_in");
            kern_return_t kr = ck ? ck(bootstrap_port, argv[a0 + 1], &ckp) : -1;
            setvbuf(stdout, NULL, _IONBF, 0);
            printf("osp: check-in %s kr 0x%x\n", argv[a0 + 1], kr);
            a0 += 2;
        }
        if (argc > a0 + 1 && !strcmp(argv[a0], "-e")) {
            typedef void (*seh_t)(const char *, dispatch_queue_t, xpc_handler_t);
            seh_t seh = (seh_t)dlsym(RTLD_DEFAULT, "xpc_set_event_stream_handler");  /* by name: no dependence on the SDK header */
            char *ls = strdup(argv[a0 + 1]);
            for (char *q = ls, *t; (t = strsep(&q, ",")); )
                if (*t) { if (seh) seh(t, dispatch_get_main_queue(), ^(xpc_object_t ev) { (void)ev; }); printf("osp: event-stream handler %s %s\n", t, seh ? "set" : "missing"); }
            free(ls); fflush(stdout);
            a0 += 2;
            sleep(1);  /* launchd learns of the handler from a message: let it arrive before the probe asks */
        }
        setvbuf(stdout, NULL, _IONBF, 0);
        printf("osp: start\n");
        dlopen("/System/Library/PrivateFrameworks/RunningBoardServices.framework/RunningBoardServices", RTLD_NOW);
        Class H = NSClassFromString(@"RBSProcessHandle"), I = NSClassFromString(@"RBSProcessIdentifier"), P = NSClassFromString(@"LASSProperties4RB");
        typedef void *(*pcreate_t)(mach_port_t, uint64_t);
        typedef int (*proutine_t)(void *, uint64_t, xpc_object_t, xpc_object_t *, uint64_t);
        pcreate_t pcreate = (pcreate_t)dlsym(RTLD_DEFAULT, "xpc_pipe_create_from_port");
        proutine_t proutine = (proutine_t)dlsym(RTLD_DEFAULT, "_xpc_pipe_interface_routine");
        void *pipe = pcreate ? pcreate(bootstrap_port, 0) : NULL;
        printf("osp: self pid %d classes handle %s identifier %s properties %s pipe %s\n", getpid(), H ? "yes" : "no", I ? "yes" : "no",
               P ? "yes" : "no", pipe && proutine ? "yes" : "no");
        for (int i = a0; i < argc; i++) {
            if (!strncmp(argv[i], "start=", 6)) {  /* 14.INIX-830: runningboardd's on-demand start (Mac oracle 43675922611): 0x3ed by label, then
                                                       0x3f1, 0x3ee (starts the job) and 0x3e9 by its handle; an entitled caller only */
                const char *lb = argv[i] + 6;
                if (!pipe || !proutine) { printf("osp: start %s no pipe\n", lb); continue; }
                xpc_object_t m = xpc_dictionary_create(NULL, NULL, 0), r = NULL;
                xpc_dictionary_set_uint64(m, "handle", 0);
                xpc_dictionary_set_uint64(m, "type", 7);
                xpc_dictionary_set_string(m, "label", lb);
                int e = proutine(pipe, 0x3ed, m, &r, 0);
                const uint8_t *u = r ? xpc_dictionary_get_uuid(r, "job-handle") : NULL;
                printf("osp: start %s 0x3ed rc %d handle %s error %lld\n", lb, e, u ? "yes" : "no", r ? xpc_dictionary_get_int64(r, "error") : -1);
                if (!u) continue;
                uint8_t h[16]; memcpy(h, u, 16);
                const uint64_t ids[] = { 0x3f1, 0x3ee, 0x3e9, 0x3ee };
                for (unsigned k = 0; k < sizeof ids / sizeof *ids; k++) {
                    xpc_object_t q = xpc_dictionary_create(NULL, NULL, 0), a = NULL;
                    xpc_dictionary_set_uuid(q, "job-handle", h);
                    int e2 = proutine(pipe, ids[k], q, &a, 0);
                    xpc_object_t at = a ? xpc_dictionary_get_value(a, "attrs") : NULL;
                    printf("osp: start %s 0x%llx rc %d error %lld job-state %llu pid %lld label %s XPCExtensionPID %lld service-type %llu monitor %s\n",
                           lb, (unsigned long long)ids[k], e2, a ? xpc_dictionary_get_int64(a, "error") : -1,
                           a ? xpc_dictionary_get_uint64(a, "job-state") : 0, a ? xpc_dictionary_get_int64(a, "pid") : 0,
                           at && xpc_dictionary_get_string(at, "label") ? xpc_dictionary_get_string(at, "label") : "-",
                           at ? xpc_dictionary_get_int64(at, "XPCExtensionPID") : -1, at ? xpc_dictionary_get_uint64(at, "service-type") : 0,
                           a && xpc_dictionary_get_value(a, "monitor") ? "yes" : "no");
                    if (ids[k] == 0x3e9) usleep(300000);
                }
                continue;
            }
            if (!strncmp(argv[i], "label=", 6)) {  /* 14.INIX-830: launchd's 0x2cf {handle 0, name, type 7}, the look-up runningboardd sends */
                if (!pipe || !proutine) { printf("osp: label %s no pipe\n", argv[i] + 6); continue; }
                xpc_object_t m = xpc_dictionary_create(NULL, NULL, 0), r = NULL;
                xpc_dictionary_set_uint64(m, "handle", 0);
                xpc_dictionary_set_string(m, "name", argv[i] + 6);
                xpc_dictionary_set_uint64(m, "type", 7);
                int e = proutine(pipe, 0x2cf, m, &r, 0);
                char *dsc = r ? xpc_copy_description(r) : NULL;
                printf("osp: label %s wire 0x2cf rc %d reply %s\n", argv[i] + 6, e,
                       dsc ? [[@(dsc) stringByReplacingOccurrencesOfString:@"\n" withString:@" "] UTF8String] : "(none)");
                free(dsc);
                continue;
            }
            char name[128] = "";
            int pid = !strncmp(argv[i], "self", 4) ? getpid() : atoi(argv[i]);
            const char *eq = strchr(argv[i], '=');
            snprintf(name, sizeof name, "%s", eq ? eq + 1 : argv[i]);
            if (pid <= 0) { printf("osp: %s no pid\n", name); continue; }
            id ident = [(id)I respondsToSelector:sel_registerName("identifierWithPid:")]
                ? ((id (*)(id, SEL, int))objc_msgSend)((id)I, sel_registerName("identifierWithPid:"), pid) : nil;
            NSError *he = nil;
            if (pid == getpid() && [(id)H respondsToSelector:sel_registerName("currentProcess")])
                printf("osp: %s currentProcess %s\n", name, d(((id (*)(id, SEL))objc_msgSend)((id)H, sel_registerName("currentProcess"))));
            id h = [(id)H respondsToSelector:sel_registerName("handleForIdentifier:error:")]
                ? ((id (*)(id, SEL, id, NSError **))objc_msgSend)((id)H, sel_registerName("handleForIdentifier:error:"), ident, &he) : nil;
            printf("osp: %s handle %s error %s\n", name, d(h), he ? d(he) : "none");
            id idy = h && [h respondsToSelector:sel_registerName("identity")] ? ((id (*)(id, SEL))objc_msgSend)(h, sel_registerName("identity")) : nil;
            printf("osp: %s identity %s\n", name, d(idy));
            NSError *pe = nil;
            id props = P && [(id)P respondsToSelector:sel_registerName("propertiesForPid:error:")]
                ? ((id (*)(id, SEL, int, NSError **))objc_msgSend)((id)P, sel_registerName("propertiesForPid:error:"), pid, &pe) : nil;
            printf("osp: %s properties %s error %s\n", name, props ? "yes" : "(nil)", pe ? d(pe) : "none");
            const char *ks[] = { "label", "instance", "program", "processType", "keepAlive", "runAtLoad", "enableTransactions", "enablePressuredExit",
                                 "serviceType", "path", "hostPID", "requestedJetsamPriority", "additionalProperties", "endpoints", "xpcBundle" };
            for (unsigned k = 0; props && k < sizeof ks / sizeof *ks; k++) {
                SEL s = sel_registerName(ks[k]);
                if (![props respondsToSelector:s]) { printf("osp: %s prop %s missing\n", name, ks[k]); continue; }
                const char *rt = [[props methodSignatureForSelector:s] methodReturnType];
                if (rt[0] == '@') printf("osp: %s prop %s %s\n", name, ks[k], d(((id (*)(id, SEL))objc_msgSend)(props, s)));
                else printf("osp: %s prop %s %ld\n", name, ks[k], ((long (*)(id, SEL))objc_msgSend)(props, s));
            }
            if (pipe && proutine) {
                xpc_object_t m = xpc_dictionary_create(NULL, NULL, 0), r = NULL;
                xpc_dictionary_set_int64(m, "pid", pid);
                int e = proutine(pipe, 0x2c8, m, &r, 0);
                char *dsc = r ? xpc_copy_description(r) : NULL;
                printf("osp: %s wire 0x2c8 rc %d reply %s\n", name, e, dsc ? [[@(dsc) stringByReplacingOccurrencesOfString:@"\n" withString:@" "] UTF8String] : "(none)");
                free(dsc);
            }
        }
        printf("osp: done\n");
    }
    return 0;
}
