/* 10.INIX-738 (render plan R2): what runningboardd says about the app's own process, asked through RunningBoardServices as UIKit and
 * FrontBoard ask it. Built for the iOS simulator, packed as an app (scripts/darwinuser/rbs738.sh) and started by `simctl launch` on the Mac
 * and by sim-launch on Linux. One line per fact, on stdout, unbuffered; pids and addresses are left for the comparer to replace.
 *   rbsprobe [SECONDS]      wait SECONDS (default 8) after the queries, then exit 0
 * Only class and selector names are used, through the Objective-C runtime; a missing class or selector prints "missing". */
#import <Foundation/Foundation.h>
#include <dlfcn.h>
#include <mach/mach.h>
extern mach_port_t bootstrap_port;
#include <xpc/xpc.h>
#include <objc/message.h>
#include <objc/runtime.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

static const char *d(id o) { return o ? [[[o description] stringByReplacingOccurrencesOfString:@"\n" withString:@" "] UTF8String] : "(nil)"; }

static id call0(id o, const char *sel)
{
    SEL s = sel_registerName(sel);
    if (!o || ![o respondsToSelector:s]) { printf("rbs: missing -%s\n", sel); return nil; }
    return ((id (*)(id, SEL))objc_msgSend)(o, s);
}

static long calll(id o, const char *sel, int *ok)
{
    SEL s = sel_registerName(sel);
    *ok = o && [o respondsToSelector:s];
    if (!*ok) { printf("rbs: missing -%s\n", sel); return 0; }
    return ((long (*)(id, SEL))objc_msgSend)(o, s);
}

int main(int argc, char **argv)
{
    @autoreleasepool {
        /* one write per line: the log is shared with lshost, and an unbuffered printf of a long line went out in pieces with lshost's lines between */
        static char obuf[1 << 16]; setvbuf(stdout, obuf, _IOLBF, sizeof obuf);
        int wait = argc > 1 ? atoi(argv[1]) : 8;
        fprintf(stderr, "rbsprobe: started\n");
        printf("rbsprobe: bundle %s\n", [[[NSBundle mainBundle] bundleIdentifier] UTF8String] ?: "(none)");
        void *h = dlopen("/System/Library/PrivateFrameworks/RunningBoardServices.framework/RunningBoardServices", RTLD_NOW);
        printf("rbs: dlopen %s\n", h ? "ok" : dlerror());
        Class H = NSClassFromString(@"RBSProcessHandle"), I = NSClassFromString(@"RBSProcessIdentifier");
        printf("rbs: classes handle %s identifier %s\n", H ? "yes" : "no", I ? "yes" : "no");
        if (!H || !I) return 1;
        id cur = call0((id)H, "currentProcess");
        printf("rbs: currentProcess %s\n", d(cur));
        id ident = nil;
        SEL ws = sel_registerName("identifierWithPid:");
        if ([(id)I respondsToSelector:ws]) ident = ((id (*)(id, SEL, int))objc_msgSend)((id)I, ws, getpid());
        printf("rbs: identifier %s\n", d(ident));
        /* the daemon's answer: a handle looked up by pid, then its state */
        NSError *err = nil;
        id hd = nil;
        SEL hs = sel_registerName("handleForIdentifier:error:");
        if ([(id)H respondsToSelector:hs]) hd = ((id (*)(id, SEL, id, NSError **))objc_msgSend)((id)H, hs, ident, &err);
        printf("rbs: handleForIdentifier %s error %s\n", d(hd), err ? [[NSString stringWithFormat:@"%@ %ld", err.domain, (long)err.code] UTF8String] : "none");
        id who = hd ?: cur;
        printf("rbs: identity %s\n", d(call0(who, "identity")));
        printf("rbs: bundle identifier %s\n", d(call0(call0(who, "bundle"), "identifier")));
        int ok;
        long pid = calll(who, "pid", &ok);
        if (ok) printf("rbs: pid is self %s\n", pid == getpid() ? "yes" : "no");
        id st = call0(who, "currentState");
        printf("rbs: currentState %s\n", d(st));
        long ts = calll(st, "taskState", &ok);
        if (ok) printf("rbs: taskState %ld\n", ts);
        printf("rbs: endowmentNamespaces %s\n", d(call0(st, "endowmentNamespaces")));
        /* the launchd side, as RunningBoard reads it (libxpc's AppServerSupport: OSLaunchdJob and LASSProperties4RB): the app's own job
         * by pid, its description (which names the job handle's XPC type), its current job info, and the properties launchd gives for the pid */
        Class J = NSClassFromString(@"OSLaunchdJob"), P = NSClassFromString(@"LASSProperties4RB");
        printf("osl: classes job %s properties %s\n", J ? "yes" : "no", P ? "yes" : "no");
        SEL cj = sel_registerName("copyJobWithPid:");
        id job = J && [(id)J respondsToSelector:cj] ? ((id (*)(id, SEL, int))objc_msgSend)((id)J, cj, getpid()) : nil;
        printf("osl: job %s\n", d(job));
        if (job) {
            Ivar iv = class_getInstanceVariable(J, "_handle");
            id h = iv ? object_getIvar(job, iv) : nil;
            printf("osl: handle class %s value %s\n", h ? object_getClassName(h) : "(nil)", d(h));
            printf("osl: info %s\n", d(call0(job, "getCurrentJobInfo")));
        }
        /* the job object's instance variables and their type encodings (what _handle holds), and jobs found by manager and by label */
        unsigned niv = 0;
        Ivar *ivs = J ? class_copyIvarList(J, &niv) : NULL;
        for (unsigned i = 0; i < niv; i++) printf("osl: ivar %s %s\n", ivar_getName(ivs[i]), ivar_getTypeEncoding(ivs[i]));
        free(ivs);
        SEL mb = sel_registerName("copyJobsManagedBy:error:"), mb1 = sel_registerName("copyJobsManagedBy:");
        id managed = nil;
        if (J && [(id)J respondsToSelector:mb]) { NSError *me = nil; managed = ((id (*)(id, SEL, id, NSError **))objc_msgSend)((id)J, mb, @"com.apple.runningboard", &me); printf("osl: managed error %s\n", me ? d(me) : "none"); }
        else if (J && [(id)J respondsToSelector:mb1]) managed = ((id (*)(id, SEL, id))objc_msgSend)((id)J, mb1, @"com.apple.runningboard");
        printf("osl: managed %s\n", d(managed));
        if ([managed isKindOfClass:[NSArray class]] && [managed count]) {
            id mj = [managed firstObject];
            Ivar iv = class_getInstanceVariable(J, "_handle");
            id h = iv ? object_getIvar(mj, iv) : nil;
            printf("osl: managed handle class %s value %s\n", h ? object_getClassName(h) : "(nil)", d(h));
            printf("osl: managed info %s\n", d(call0(mj, "getCurrentJobInfo")));
        }
        SEL pp = sel_registerName("propertiesForPid:error:");
        if (P && [(id)P respondsToSelector:pp]) {
            NSError *pe = nil;
            id props = ((id (*)(id, SEL, int, NSError **))objc_msgSend)((id)P, pp, getpid(), &pe);
            printf("osl: properties %s error %s\n", d(props), pe ? d(pe) : "none");
            const char *ks[] = { "label", "instance", "program", "processType", "keepAlive", "runAtLoad", "enableTransactions", "enablePressuredExit",
                                 "serviceType", "path", "hostPID", "requestedJetsamPriority", "additionalProperties", "endpoints", "xpcBundle" };
            for (unsigned i = 0; props && i < sizeof ks / sizeof *ks; i++) {
                SEL ks_ = sel_registerName(ks[i]);
                if (![props respondsToSelector:ks_]) { printf("osl: prop %s missing\n", ks[i]); continue; }
                const char *rt = [[props methodSignatureForSelector:ks_] methodReturnType];
                if (rt[0] == '@') printf("osl: prop %s %s\n", ks[i], d(((id (*)(id, SEL))objc_msgSend)(props, ks_)));
                else printf("osl: prop %s %ld\n", ks[i], ((long (*)(id, SEL))objc_msgSend)(props, ks_));
            }
        }
        /* launchd's own replies to the routines runningboardd and the app send about this process, through libxpc's pipe interface:
         * 0x2c8 {pid} (attrs), 0x3f0 {pid}, 0x2ce {self, type 6} (the caller's own job, 10.INIX-694). Printed whole, for the stand-in's shape. */
        typedef void *(*pcreate_t)(mach_port_t, uint64_t);
        typedef int (*proutine_t)(void *, uint64_t, xpc_object_t, xpc_object_t *, uint64_t);
        pcreate_t pcreate = (pcreate_t)dlsym(RTLD_DEFAULT, "xpc_pipe_create_from_port");
        proutine_t proutine = (proutine_t)dlsym(RTLD_DEFAULT, "_xpc_pipe_interface_routine");
        printf("wire: pipe %s routine %s\n", pcreate ? "yes" : "no", proutine ? "yes" : "no");
        if (pcreate && proutine) {
            void *pipe = pcreate(bootstrap_port, 0);
            struct { unsigned id; int self; } rq[] = { { 0x2c8, 0 }, { 0x3f0, 0 }, { 0x2ce, 1 } };
            for (unsigned i = 0; i < sizeof rq / sizeof *rq; i++) {
                xpc_object_t m = xpc_dictionary_create(NULL, NULL, 0), r = NULL;
                if (rq[i].self) { xpc_dictionary_set_bool(m, "self", true); xpc_dictionary_set_uint64(m, "type", 6); }
                else xpc_dictionary_set_int64(m, "pid", getpid());
                int e = proutine(pipe, rq[i].id, m, &r, 0);
                char *dsc = r ? xpc_copy_description(r) : NULL;
                printf("wire: 0x%x rc %d reply %s\n", rq[i].id, e, dsc ? [[@(dsc) stringByReplacingOccurrencesOfString:@"\n" withString:@" "] UTF8String] : "(none)");
                free(dsc);
            }
        }
        printf("rbs: done\n");
        sleep(wait);
    }
    return 0;
}
