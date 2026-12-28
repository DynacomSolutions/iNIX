#!/usr/bin/env python3
"""Exercise the lshost demand loop with a host compiler and fake Mach queues."""

import os
from pathlib import Path
import re
import subprocess
import tempfile


source = Path(__file__).with_name("fixtures").joinpath("lshost.c").read_text()


def function(name):
    match = re.search(rf"^static [^\n]+\b{name}\([^)]*\)\n\{{.*?^\}}",
                      source, re.MULTILINE | re.DOTALL)
    if match is None:
        raise ValueError(f"Cannot extract lshost function {name}")
    return match[0]


stubs = r"""
#define _GNU_SOURCE
#include <assert.h>
#include <fcntl.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

typedef int mach_port_t;
typedef int *mach_port_info_t;
typedef unsigned mach_port_type_t;
typedef int kern_return_t;
typedef int mach_msg_type_number_t;
typedef struct { unsigned mps_msgcount; } mach_port_status_t;

enum { MACH_PORT_NULL, MACH_PORT_RIGHT_RECEIVE, MACH_MSG_TYPE_MAKE_SEND,
       MACH_PORT_RECEIVE_STATUS, MACH_PORT_RECEIVE_STATUS_COUNT };
enum { KERN_SUCCESS = 0, MACH_PORT_TYPE_SEND = 1, MACH_PORT_TYPE_DEAD_NAME = 2, MACH_PORT_TYPE_RECEIVE = 4 };
static int g_set, g_ind_e;
static int mach_task_self(void) { return 1; }
static int ports, checks, starts, queued, searches;
static mach_port_t dead_port;
static time_t now = 100;
#define time(unused) now

static void mach_port_allocate(int task, int right, mach_port_t *port) { *port = ++ports; }
static void mach_port_deallocate(int task, int port) { assert(port != MACH_PORT_NULL); }
static void mach_port_insert_right(int task, int name, int port, int right) {}
static void mach_port_insert_member(int task, int port, int set) {}
static kern_return_t mach_port_type(int task, mach_port_t port, mach_port_type_t *type)
{
    *type = port == dead_port ? MACH_PORT_TYPE_DEAD_NAME : MACH_PORT_TYPE_SEND;
    return KERN_SUCCESS;
}

static int mach_port_get_attributes(int task, int port, int flavor,
                                    mach_port_info_t info, mach_msg_type_number_t *count)
{
    checks++;
    ((mach_port_status_t *)info)->mps_msgcount = (port == queued);
    return 0;
}

static struct ljob { int loaded, serves, prewarm, pid, done; const char *label, *eps, *nl; } lj[329];
static int nlj = 329;
static time_t g_ljob_started[329];

static pid_t ljob_start(struct ljob *job)
{
    starts++;
    job->done = 0;
    return job->pid = 42;
}

static int is_sink(const char *name) { return !strcmp(name, "sink"); }
static int is_indigo(const char *name) { return 0; }
static int is_xsvc(const char *name) { return !strcmp(name, "instance"); }
static struct sjob { int pid, done, xpcsvc; const char *svcs; } sj[4];
static int nsj;

static int csops_calls, pidpath_calls;
static int fake_csops_fail_pid;
static int fake_pid505_recovered;
static char fake_entitled_path[512], fake_unentitled_path[512];

static int csops(pid_t pid, unsigned int ops, void *useraddr, size_t usersize)
{
    (void)ops;
    (void)useraddr;
    (void)usersize;
    csops_calls++;
    if (pid == fake_csops_fail_pid) return -1;
    return 0;  /* simulator binary: no LC_CODE_SIGNATURE XML blob, falls back to binary scan */
}

static int proc_pidpath(int pid, void *buffer, unsigned int buffersize)
{
    pidpath_calls++;
    const char *src = NULL;
    if (pid == 501) src = fake_entitled_path;
    else if (pid == 502) src = fake_unentitled_path;
    else if (pid == 504) src = "/nonexistent/lshost-selftest-binary";
    else if (pid == 505 && fake_pid505_recovered) src = fake_entitled_path;
    else return 0;
    snprintf((char *)buffer, buffersize, "%s", src);
    return (int)strlen((char *)buffer);
}
"""

test = r"""
static void check_ax_registry(void)
{
    const char *name = "com.apple.iphone.axserver";
    int global = new_reg(name);
    int shell = register_scoped_service(name, 100);
    assert(global >= 0 && shell >= 0 && global != shell);
    reg[global].port = 101;
    reg[shell].port = 102;
    assert(final_client_ready(NULL));
    assert(!final_client_ready("missing"));
    assert(!final_client_ready(name));  /* preallocated, checker not running */
    reg[global].moved = 1;
    assert(final_client_ready(name));
    dead_port = reg[global].port;
    assert(!final_client_ready(name));
    dead_port = 0;
    reg[global].moved = 0;
    assert(!final_client_ready(name));  /* the service exited */

    int app = register_scoped_service(name, 200);
    assert(app >= 0 && app != global && app != shell);
    reg[app].port = 103;

    assert(lookup_ax_service(name, name, name, 0, 100) == shell);
    assert(lookup_ax_service(name, name, name, 1, 200) == app);
    assert(lookup_ax_service(name, name, name, 1, 0) == -1);
    assert(lookup_ax_service(name, name, name, 1, (unsigned long long)INT_MAX + 1) == -1);

    /* ROUTINE_LOOKUP_DOMAIN (0x400000cf): targetpid != 0 is scoped even when flags == 0;
     * targetpid == 0 is unscoped (shell/global) even when flags & BOOTSTRAP_FLAG_PER_PID (0x1). */
    assert(ax_lookup_scoped(ROUTINE_LOOKUP_DOMAIN, 0, 200) == 1);
    assert(ax_lookup_scoped(ROUTINE_LOOKUP_DOMAIN, BOOTSTRAP_FLAG_PER_PID, 0) == 0);
    assert(resolve_ax_lookup(name, name, name, ROUTINE_LOOKUP_DOMAIN, 0, 200, 0, 100) == app);
    assert(resolve_ax_lookup(name, name, name, ROUTINE_LOOKUP_DOMAIN, BOOTSTRAP_FLAG_PER_PID, 0, 0, 100) == shell);
    assert(resolve_ax_lookup(name, name, name, ROUTINE_LOOKUP_DOMAIN, 0, 999, 0, 100) == -1);
    assert(resolve_ax_lookup(name, name, name, ROUTINE_LOOKUP, BOOTSTRAP_FLAG_PER_PID, 0, 200, 100) == app);
    assert(resolve_ax_lookup(name, name, name, ROUTINE_LOOKUP, BOOTSTRAP_FLAG_PER_PID, 0, 0, 100) == -1);
    assert(resolve_ax_lookup(name, name, name, ROUTINE_LOOKUP, 0, 0, 0, 100) == shell);

    dead_port = reg[shell].port;
    assert(lookup_ax_service(name, name, name, 0, 100) == global);
    assert(resolve_ax_lookup(name, name, name, ROUTINE_LOOKUP_DOMAIN, BOOTSTRAP_FLAG_PER_PID, 0, 0, 100) == global);
    assert(lookup_ax_service(name, name, name, 1, 100) == -1);
    assert(lookup_ax_service(name, name, name, 1, 200) == app);
    assert(register_scoped_service(name, 300) == shell);
    reg[shell].port = 104;
    assert(lookup_ax_service(name, name, name, 1, 300) == shell);
    assert(lookup_ax_service(name, name, name, 1, 100) == -1);
    assert(lookup_ax_service(name, name, name, 0, 100) == global);
    assert(lookup_ax_service(name, name, name, 1, 200) == app);

    dead_port = reg[global].port;
    assert(lookup_ax_service(name, name, name, 0, 100) == -1);
    int aliased = lookup_ax_service(name, "sink", "aliased", 0, 100);
    assert(aliased >= 0 && aliased == find_reg("aliased"));
}

static void check_housekeeping_and_entitlements(const char *ent_path, const char *unent_path)
{
    snprintf(fake_entitled_path, sizeof fake_entitled_path, "%s", ent_path);
    snprintf(fake_unentitled_path, sizeof fake_unentitled_path, "%s", unent_path);

    /* Burst messages within 200 ms throttle housekeeping; idle timeout runs it at once. */
    long long last_ns = 0;
    int runs = 0;
    for (int i = 0; i <= 40000; i++) {
        long long t_ns = 1000000000LL + (long long)i * 20000LL;  /* 20 us apart = 800 ms total */
        if (housekeeping_due(1, &last_ns, t_ns)) runs++;
    }
    assert(runs == 5);  /* t=0, 200, 400, 600, 800 ms */
    assert(housekeeping_due(0, &last_ns, last_ns + 1000LL) == 1);

    /* Negative cache for unserved lookups avoids repeat scans and drops entries when registered later. */
    assert(!unserved_known("com.apple.missing.svc"));
    unserved_add("com.apple.missing.svc");
    unserved_add("com.apple.ext.late");
    assert(unserved_known("com.apple.missing.svc"));
    assert(unserved_known("com.apple.ext.late"));
    unserved_drop("com.apple.missing.svc");
    assert(!unserved_known("com.apple.missing.svc"));
    assert(unserved_known("com.apple.ext.late"));
    unserved_drop("com.apple.ext.late");
    assert(!unserved_known("com.apple.ext.late"));
    unserved_drop("com.apple.never.added");
    unserved_drop(NULL);

    /* An XPC service whose rkey == lname must not be masked by a stale unserved entry. */
    unserved_add("instance");
    assert(unserved_known("instance"));
    int xsvc = is_xsvc("instance");
    assert(xsvc == 1);
    assert((unserved_known("instance") && !xsvc) == 0);
    unserved_drop("instance");
    assert(!unserved_known("instance"));
    assert(service_entry("instance", "instance") >= 0);

    /* Entitlement cache: entitled and unentitled (pid, ver) are scanned once; unreadable fails closed uncached. */
    csops_calls = pidpath_calls = 0;
    fake_csops_fail_pid = 503;
    fake_pid505_recovered = 0;
    for (int i = 0; i < 1000; i++) {
        assert(lacks_job_manager(501, 501) == 0);
        assert(lacks_job_manager(502, 502) == 1);
    }
    assert(csops_calls == 2 && pidpath_calls == 2);

    /* New pidversion on the same pid re-checks entitlements. */
    assert(lacks_job_manager(501, 901) == 0);
    assert(csops_calls == 3 && pidpath_calls == 3);

    /* Dropping the pid on exit evicts all versions of that pid. */
    jm_cache_drop(501);
    assert(lacks_job_manager(501, 501) == 0);
    assert(csops_calls == 4 && pidpath_calls == 4);

    /* Unreadable process (csops error + proc_pidpath error) fails closed and is never cached. */
    assert(lacks_job_manager(503, 503) == 1);
    assert(lacks_job_manager(503, 503) == 1);
    assert(csops_calls == 6 && pidpath_calls == 6);

    /* dxrun fallback: csops() == 0 with empty blob plus open() failure fails closed and is never cached. */
    assert(lacks_job_manager(504, 504) == 1);
    assert(lacks_job_manager(504, 504) == 1);
    assert(csops_calls == 8 && pidpath_calls == 8);

    /* dxrun fallback: csops() == 0 with empty blob plus proc_pidpath() failure is not cached and recovers once readable. */
    assert(lacks_job_manager(505, 505) == 1);
    assert(lacks_job_manager(505, 505) == 1);
    assert(csops_calls == 10 && pidpath_calls == 10);
    fake_pid505_recovered = 1;
    assert(lacks_job_manager(505, 505) == 0);
    assert(lacks_job_manager(505, 505) == 0);
    assert(csops_calls == 11 && pidpath_calls == 11);

    /* 14.806: LSHOST_DENY_JOBS prefix matching and refused_logged repeat suppression. */
    unsetenv("LSHOST_DENY_JOBS");
    assert(job_denied("UIKitApplication:com.apple.chrono.WidgetRenderer-Default[1458][rb-legacy]") == 0);
    setenv("LSHOST_DENY_JOBS", "UIKitApplication:com.apple.chrono.WidgetRenderer-Default,com.apple.PosterBoard", 1);
    assert(job_denied("UIKitApplication:com.apple.chrono.WidgetRenderer-Default[1458][rb-legacy]") == 1);
    assert(job_denied("com.apple.PosterBoard.ext") == 1);
    assert(job_denied("UIKitApplication:uk.co.dynacom.inix.screenprobe[0d5b][rb-legacy]") == 0);
    assert(job_denied("") == 0);
    assert(job_denied(NULL) == 0);
    unsetenv("LSHOST_DENY_JOBS");

    /* 14.806: LSHOST_LOWPRIO_JOBS deprioritises matching jobs without denying them. */
    unsetenv("LSHOST_LOWPRIO_JOBS");
    assert(job_lowprio("UIKitApplication:com.apple.chrono.WidgetRenderer-Default[1458][rb-legacy]") == 0);
    setenv("LSHOST_LOWPRIO_JOBS", "UIKitApplication:com.apple.chrono.WidgetRenderer-Default,com.apple.PosterBoard", 1);
    assert(job_lowprio("UIKitApplication:com.apple.chrono.WidgetRenderer-Default[1458][rb-legacy]") == 1);
    assert(job_lowprio("com.apple.PosterBoard") == 1);
    assert(job_lowprio("UIKitApplication:uk.co.dynacom.inix.screenprobe[0d5b][rb-legacy]") == 0);
    assert(job_lowprio("") == 0);
    assert(job_lowprio(NULL) == 0);
    {
        char *env[8];
        int ne = 0;
        env[ne++] = "XPC_SERVICE_NAME=UIKitApplication:com.apple.chrono.WidgetRenderer-Default[1458]";
        apply_lowprio_env("UIKitApplication:com.apple.chrono.WidgetRenderer-Default[1458]", env, &ne, 8);
        assert(ne == 4);
        assert(!strcmp(env[1], "DXRUN_NICE=19"));
        assert(!strcmp(env[2], "DXRUN_NCPU=1"));
        assert(!strcmp(env[3], "DXRUN_CPU_PIN=last"));

        /* Respect pre-existing DXRUN_NICE / DXRUN_NCPU / DXRUN_CPU_PIN values. */
        ne = 0;
        env[ne++] = "DXRUN_NICE=12";
        apply_lowprio_env("com.apple.PosterBoard", env, &ne, 8);
        assert(ne == 3);
        assert(!strcmp(env[0], "DXRUN_NICE=12"));
        assert(!strcmp(env[1], "DXRUN_NCPU=1"));
        assert(!strcmp(env[2], "DXRUN_CPU_PIN=last"));

        /* Non-matching job gets no lowprio variables. */
        ne = 0;
        env[ne++] = "XPC_SERVICE_NAME=com.apple.SpringBoard";
        apply_lowprio_env("com.apple.SpringBoard", env, &ne, 8);
        assert(ne == 1);
    }
    unsetenv("LSHOST_LOWPRIO_JOBS");

    /* mo-4zvmmv: LSHOST_NOLOG_JOBS turns os_log off in the jobs it lists, and only there. */
    {
        char *env[4];
        int ne = 0;
        apply_nolog_env("UIKitApplication:com.apple.clockface[1a2b][rb-legacy]", env, &ne, 4);
        assert(ne == 0);
        setenv("LSHOST_NOLOG_JOBS", "com.apple.other,UIKitApplication:com.apple.clockface", 1);
        apply_nolog_env("UIKitApplication:com.apple.clockface[1a2b][rb-legacy]", env, &ne, 4);
        assert(ne == 1 && !strcmp(env[0], "OS_ACTIVITY_MODE=disable"));
        ne = 0;
        apply_nolog_env("UIKitApplication:uk.co.dynacom.inix.simprobe[1a2b][rb-legacy]", env, &ne, 4);
        assert(ne == 0);
        env[ne++] = "OS_ACTIVITY_MODE=debug";
        apply_nolog_env("com.apple.other", env, &ne, 4);
        assert(ne == 1 && !strcmp(env[0], "OS_ACTIVITY_MODE=debug"));
        unsetenv("LSHOST_NOLOG_JOBS");
    }

    /* Repeat refusals for the same base label (ignoring [xxxx] suffix) are suppressed after the first log. */
    assert(refused_logged("UIKitApplication:com.apple.chrono.WidgetRenderer-Default[1458][rb-legacy]") == 0);
    assert(refused_logged("UIKitApplication:com.apple.chrono.WidgetRenderer-Default[2a9b][rb-legacy]") == 1);
    assert(refused_logged("com.apple.PosterBoard.PhotosPosterProvider") == 0);
    assert(refused_logged("com.apple.PosterBoard.PhotosPosterProvider") == 1);
    assert(refused_logged("com.apple.PosterBoard.OtherProvider") == 0);
}

static size_t xenc_u32(unsigned char *b, size_t n, unsigned v)
{
    memcpy(b + n, &v, 4);
    return n + 4;
}

static size_t xenc_key(unsigned char *b, size_t n, const char *k)
{
    size_t l = strlen(k) + 1;
    memcpy(b + n, k, l);
    n += l;
    while (n & 3u) b[n++] = 0;
    return n;
}

static size_t xenc_str(unsigned char *b, size_t n, const char *s)
{
    unsigned l = (unsigned)strlen(s) + 1;
    n = xenc_u32(b, n, 0x9000);
    n = xenc_u32(b, n, l);
    memcpy(b + n, s, l);
    n += l;
    while (n & 3u) b[n++] = 0;
    return n;
}

static size_t xenc_bool(unsigned char *b, size_t n, unsigned v)
{
    n = xenc_u32(b, n, 0x2000);
    return xenc_u32(b, n, v ? 1u : 0u);
}

static size_t xenc_data(unsigned char *b, size_t n, const unsigned char *d, unsigned l)
{
    n = xenc_u32(b, n, 0x8000);
    n = xenc_u32(b, n, l);
    memcpy(b + n, d, l);
    n += l;
    while (n & 3u) b[n++] = 0;
    return n;
}

static size_t xenc_begin(unsigned char *b, size_t n, unsigned ty, unsigned cnt, size_t *len_at)
{
    n = xenc_u32(b, n, ty);
    *len_at = n;
    n = xenc_u32(b, n, 0);
    return xenc_u32(b, n, cnt);
}

static void xenc_end(unsigned char *b, size_t n, size_t len_at)
{
    unsigned len = (unsigned)(n - len_at - 4);
    memcpy(b + len_at, &len, 4);
}

static void check_pluginkit_extensions(void)
{
    /* 1. PlugInKit MauiAUSP 0x3ef overlay: no _ManagedBy_Services, no CFBundleIdentifier,
     * no _MultipleInstances; identity at RunningBoardLaunchedIdentity.i; _AdditionalSubServices. */
    unsigned char buf[2048];
    size_t n = 0, ov_l = 0, xs_l = 0, ap_l = 0, rb_l = 0, id_l = 0, sub_l = 0;
    n = xenc_begin(buf, n, 0xf000, 1, &ov_l);
    n = xenc_key(buf, n, "XPCService");
    n = xenc_begin(buf, n, 0xf000, 2, &xs_l);
    n = xenc_key(buf, n, "_AdditionalProperties");
    n = xenc_begin(buf, n, 0xf000, 1, &ap_l);
    n = xenc_key(buf, n, "RunningBoard");
    n = xenc_begin(buf, n, 0xf000, 1, &rb_l);
    n = xenc_key(buf, n, "RunningBoardLaunchedIdentity");
    n = xenc_begin(buf, n, 0xf000, 1, &id_l);
    n = xenc_key(buf, n, "i");
    n = xenc_str(buf, n, "com.apple.ax.MauiTTSSupport.MauiAUSP");
    xenc_end(buf, n, id_l);
    xenc_end(buf, n, rb_l);
    xenc_end(buf, n, ap_l);
    n = xenc_key(buf, n, "_AdditionalSubServices");
    n = xenc_begin(buf, n, 0xf000, 3, &sub_l);
    n = xenc_key(buf, n, "apple-extension-service");
    n = xenc_bool(buf, n, 1);
    n = xenc_key(buf, n, "disabled-subsvc");
    n = xenc_bool(buf, n, 0);
    n = xenc_key(buf, n, "extra-subsvc");
    n = xenc_bool(buf, n, 1);
    xenc_end(buf, n, sub_l);
    xenc_end(buf, n, xs_l);
    xenc_end(buf, n, ov_l);

    const unsigned char *e = buf + n;
    const unsigned char *xs = xfind(buf, e, "XPCService");
    assert(xs != NULL);
    const char *lbl = xext_label(buf, xs, NULL, e, "/System/Library/ExtensionKit/Extensions/MauiAUSP.appex/MauiAUSP");
    assert(lbl && !strcmp(lbl, "com.apple.ax.MauiTTSSupport.MauiAUSP"));
    assert(xext_is_multi(xs, NULL, e) == 0);
    char *svcs = xdict_subsvcs(xfind(xs, e, "_AdditionalSubServices"), e, lbl);
    assert(svcs && !strcmp(svcs, "com.apple.ax.MauiTTSSupport.MauiAUSP.apple-extension-service,com.apple.ax.MauiTTSSupport.MauiAUSP.extra-subsvc"));
    free(svcs);

    setenv("LSHOST_EXTENSIONS", "com.apple.speech.,com.apple.ax.,com.apple.texttospeech.,com.apple.TextToSpeech.", 1);
    assert(ext_allowed(lbl) == 1);
    assert(ext_allowed("com.apple.speech.MacinTalkFramework.MacinTalkAUSP") == 1);
    assert(ext_allowed("com.apple.texttospeech.SiriAUSP") == 1);
    assert(ext_allowed("MauiAUSP") == 0);
    unsetenv("LSHOST_EXTENSIONS");

    /* 2. ExtensionKit multi-instance overlay: data-typed RunningBoardLaunchedIdentity, _MultipleInstances=true,
     * _ManagedBy_Services takes precedence over everything. */
    n = 0;
    size_t mbs_l = 0;
    unsigned char raw_plist[8] = { 'b','p','l','i','s','t','0','0' };
    n = xenc_begin(buf, n, 0xf000, 2, &ov_l);
    n = xenc_key(buf, n, "CFBundleIdentifier");
    n = xenc_str(buf, n, "com.apple.fallback.bid");
    n = xenc_key(buf, n, "XPCService");
    n = xenc_begin(buf, n, 0xf000, 3, &xs_l);
    n = xenc_key(buf, n, "_MultipleInstances");
    n = xenc_bool(buf, n, 1);
    n = xenc_key(buf, n, "_ManagedBy_Services");
    n = xenc_begin(buf, n, 0xe000, 1, &mbs_l);
    n = xenc_str(buf, n, "com.apple.Health.Sleep.SleepWidgetExtension");
    xenc_end(buf, n, mbs_l);
    n = xenc_key(buf, n, "_AdditionalProperties");
    n = xenc_begin(buf, n, 0xf000, 1, &ap_l);
    n = xenc_key(buf, n, "RunningBoard");
    n = xenc_begin(buf, n, 0xf000, 1, &rb_l);
    n = xenc_key(buf, n, "RunningBoardLaunchedIdentity");
    n = xenc_data(buf, n, raw_plist, sizeof raw_plist);
    xenc_end(buf, n, rb_l);
    xenc_end(buf, n, ap_l);
    xenc_end(buf, n, xs_l);
    xenc_end(buf, n, ov_l);

    e = buf + n;
    xs = xfind(buf, e, "XPCService");
    const unsigned char *mbs = xfind(xs, e, "_ManagedBy_Services");
    assert(!strcmp(xext_label(buf, xs, mbs, e, "/app/SleepWidgetExtension"), "com.apple.Health.Sleep.SleepWidgetExtension"));
    assert(!strcmp(xext_label(buf, xs, NULL, e, "/app/SleepWidgetExtension"), "com.apple.fallback.bid"));
    assert(!strcmp(xext_label(NULL, xs, NULL, e, "/app/SleepWidgetExtension"), "SleepWidgetExtension"));
    assert(xext_is_multi(xs, mbs, e) == 1);
    assert(xext_is_multi(xs, NULL, e) == 1);
    assert(xext_is_multi(NULL, mbs, e) == 1);
    assert(xext_is_multi(NULL, NULL, e) == 0);

    /* 3. 0x32c ROUTINE_LOOKUP_EXT subservice resolution: prefer "<name>.<subservice>" when registered/served. */
    char out[256];
    int sub_reg = new_reg("com.apple.ax.MauiTTSSupport.MauiAUSP.apple-extension-service");
    assert(sub_reg >= 0);
    assert(!strcmp(ext_lookup_name(out, sizeof out, "com.apple.ax.MauiTTSSupport.MauiAUSP", "apple-extension-service"),
                   "com.apple.ax.MauiTTSSupport.MauiAUSP.apple-extension-service"));
    assert(!strcmp(ext_lookup_name(out, sizeof out, "com.apple.ax.MauiTTSSupport.MauiAUSP", "nonexistent-sub"),
                   "com.apple.ax.MauiTTSSupport.MauiAUSP"));
    assert(!strcmp(ext_lookup_name(out, sizeof out, "com.apple.ax.MauiTTSSupport.MauiAUSP", NULL),
                   "com.apple.ax.MauiTTSSupport.MauiAUSP"));
    assert(!strcmp(ext_lookup_name(out, sizeof out, "com.apple.ax.MauiTTSSupport.MauiAUSP", ""),
                   "com.apple.ax.MauiTTSSupport.MauiAUSP"));
}

/* mo-4zvmmv: the MachServices of an app job that runningboardd submits (0x3e8) are served while the app runs, as launchd registers them */
static unsigned put_name(unsigned char *q, const char *key, unsigned type, unsigned value)
{
    unsigned n = (unsigned)((strlen(key) + 4) & ~3u);
    memset(q, 0, n); strcpy((char *)q, key);
    memcpy(q + n, &type, 4); memcpy(q + n + 4, &value, 4);
    return n + 8;
}
static void check_app_services(void)
{
    unsigned char d[512]; unsigned at = 12, type = 0xf000, count = 3;
    at += put_name(d + at, "com.example.app.service", 0x2000, 1);
    at += put_name(d + at, "com.example.app.off", 0x2000, 0);
    at += put_name(d + at, "com.example.app.options", 0xf000, 4);  /* a dictionary value: its length word, then a count of 0 */
    memset(d + at, 0, 4); at += 4;
    unsigned bytes = at - 8;
    memcpy(d, &type, 4); memcpy(d + 4, &bytes, 4); memcpy(d + 8, &count, 4);
    char *names = xdict_names(d, d + at);
    assert(!strcmp(names, "com.example.app.service,com.example.app.options"));
    char *none = xdict_names(NULL, d + at), *cut = xdict_names(d, d + 20);
    assert(!*none && !*cut);  /* a job without MachServices, and a cut message */
    free(none); free(cut);

    assert(!served("com.example.app.service") && service_entry("com.example.app.service", "com.example.app.service") == -1);
    sj[0].pid = 300; sj[0].svcs = names; nsj = 1;
    assert(served("com.example.app.service") && served("com.example.app.options") && !served("com.example.app.off") && !served("com.example.app"));
    int e = service_entry("com.example.app.service", "com.example.app.service");
    assert(e >= 0 && reg[e].loaded_job == -1);
    reg[e].moved = 1; reg[e].cpid = 300;
    int old = reg[e].port;
    sjob_names_reset(301);
    assert(reg[e].moved && reg[e].port == old);  /* another job's exit */
    sj[0].done = 1;
    sjob_names_reset(300);
    assert(!reg[e].moved && reg[e].port != old && !served("com.example.app.service"));
    sj[0].done = 0; sj[0].xpcsvc = 1;
    assert(!served("com.example.app.service"));  /* an XPC service job has its own path (is_xsvc) */
    nsj = 0; free(names);
}

static void check_until_gone(const char *path)
{
    char v[600];
    unsetenv("LSHOST_UNTIL_GONE");
    assert(!until_gone_begin("com.apple.containermanagerd", 0) && !until_gone_waits(1, 0));
    setenv("LSHOST_UNTIL_GONE", "no-path", 1);
    assert(!until_gone_begin("no-path", 0) && !until_gone_waits(1, 0));
    snprintf(v, sizeof v, "com.apple.containermanagerd=%s", path);
    setenv("LSHOST_UNTIL_GONE", v, 1);
    /* Only the label itself: the other daemon's label starts with it, and a service without a label is no match. */
    assert(!until_gone_begin("com.apple.containermanagerd.system", 0) && !until_gone_begin("com.apple.container", 0) && !until_gone_begin(NULL, 0));
    assert(!until_gone_waits(1, 0));

    assert(access(path, F_OK) == 0);
    assert(until_gone_begin("com.apple.containermanagerd", 5000000));
    assert(until_gone_waits(1, 5000000) && until_gone_waits(1, 900000000000LL));  /* no time limit */
    assert(!until_gone_waits(0, 900000000000LL) && !g_until_gone);  /* the service ended: the start goes on, once and for all */
    assert(!until_gone_waits(1, 900000000000LL));

    assert(until_gone_begin("com.apple.containermanagerd", 0) && until_gone_waits(1, 0));
    assert(rmdir(path) == 0);
    assert(!until_gone_waits(1, 1000000) && !g_until_gone);
}

int main(int argc, char **argv)
{
    assert(argc == 4);
    lj[0] = (struct ljob){1, 0, 0, 0, 1, "disabled-job", "auto", ""};
    for (int i = 1; i < 328; i++) {
        lj[i] = (struct ljob){1, 1, 0, 0, 1, "other-job", "service.other", ""};
    }
    lj[328] = (struct ljob){1, 1, 0, 0, 1, "late-job", "auto,manual", "manual"};

    assert(service_entry(NULL, NULL) == -1);
    assert(service_entry("unknown", "unknown") == -1);
    int automatic = service_entry("auto", "auto");
    int manual = service_entry("manual", "manual");
    assert(service_entry("sink", "sink") >= 0);
    int instance = service_entry("instance", "instance@one");
    assert(instance >= 0);
    assert(service_entry("not-an-xpc-service", "instance@two") == -1);
    int dynamic = new_reg("dynamic");
    assert(dynamic >= 0);
    reg[dynamic].moved = 1;
    reg[dynamic].port = 99;
    assert(automatic >= 0 && manual >= 0);

    for (int i = 0; i < 32; i++) {
        char name[32];
        snprintf(name, sizeof name, "com.apple.lsd.port%d", i);
        assert(service_entry(name, name) >= 0);
    }

    searches = 0;
    for (int i = 0; i < 1000; i++) {
        assert(service_entry("auto", "auto") == automatic);
        assert(service_entry("instance", "instance@one") == instance);
        assert(service_entry("dynamic", "dynamic") == dynamic);
        demand_check();
    }
    assert(checks == 1000 && starts == 0 && searches == 0);
    assert(demand_watch_active() == 1);

    queued = reg[manual].port;
    demand_check();
    assert(starts == 0);
    queued = reg[automatic].port;
    demand_check();
    demand_check();
    assert(starts == 1);  /* A running job must not be started again. */
    assert(demand_watch_active() == 0);

    reg[automatic].moved = 1;
    reg[automatic].cpid = lj[328].pid;
    lj[328].done = 1;
    ljob_names_reset(lj[328].pid);
    assert(!reg[automatic].moved && reg[automatic].port != queued);
    assert(demand_watch_active() == 1);
    queued = reg[automatic].port;
    demand_check();
    assert(starts == 1);  /* The reset receive right still uses the restart throttle. */
    now += 10;
    demand_check();
    assert(starts == 2 && searches == 0);
    /* Prewarm launches one marked loaded job per pass and clears its prewarm flag. */
    lj[1].prewarm = 1;
    lj[2].prewarm = 1;
    prewarm_check();
    assert(starts == 3 && lj[1].prewarm == 0 && lj[1].pid == 42 && lj[2].prewarm == 1);
    prewarm_check();
    assert(starts == 4 && lj[2].prewarm == 0 && lj[2].pid == 42);
    prewarm_check();
    assert(starts == 4);
    check_ax_registry();
    check_housekeeping_and_entitlements(argv[1], argv[2]);
    check_pluginkit_extensions();
    check_app_services();
    check_until_gone(argv[3]);
    puts("lshost demand self-test passed");
}
"""

registry = source[source.index("#define MAXSVC"):source.index("/* 10.INIX-694: LSHOST_SINK")]
jm_cache = source[source.index("#define JOB_MANAGER_KEY"):source.index("/* 10.INIX-694: XPC service jobs")]
unserved = source[source.index("#define MAX_UNSERVED"):source.index("static long long mono_ns")]
refused = source[source.index("#define MAX_REFUSED_LOG"):source.index("static void unserved_drop")]
hk_match = re.search(r"^#define HOUSEKEEPING_INTERVAL_NS .*$", source, re.MULTILINE)
assert hk_match is not None, "Cannot find HOUSEKEEPING_INTERVAL_NS in lshost.c"
hk_macro = hk_match[0]
until_gone = source[source.index("static const char *g_until_gone;"):source.index("/* 14.INIX-830: a loaded job's MachServices after it has exited")]
routine_macros = "\n".join(
    re.search(rf"^#define {macro}\b.*$", source, re.MULTILINE)[0]
    for macro in ("ROUTINE_LOOKUP", "ROUTINE_LOOKUP_EXT", "ROUTINE_LOOKUP_DOMAIN", "BOOTSTRAP_FLAG_PER_PID")
)
sdup_line = re.search(r"^static char \*sdup\(.*$", source, re.MULTILINE)[0]
xstr_line = re.search(r"^static const char \*xstr\(.*$", source, re.MULTILINE)[0]
lookup = function("ljob_of_name").replace("{", "{\n    searches++;", 1)
functions = ("ljob_is_nonlaunching", "is_app_service", "served", "find_scoped_reg", "find_reg", "new_reg", "add_service_port", "service_entry",
             "port_is_dead", "final_client_ready", "lookup_ax_service", "ax_lookup_scoped", "resolve_ax_lookup", "register_scoped_service",
             "demand_watch_active", "demand_check", "prewarm_check", "housekeeping_due", "ljob_names_reset", "sjob_names_reset", "job_denied",
             "label_listed", "env_defaults", "job_lowprio", "apply_lowprio_env", "apply_nolog_env",
             "xsize", "xfind", "xdict_names", "xdict_subsvcs", "xext_label", "xext_is_multi", "ext_lookup_name")
with tempfile.TemporaryDirectory(prefix="lshost-demand-") as directory:
    src = Path(directory) / "demand.c"
    binary = src.with_suffix("")
    ent = Path(directory) / "runningboardd"
    unent = Path(directory) / "SpringBoard"
    ent.write_bytes(b"\x00" * 65536 + b"<!DOCTYPE plist><plist><dict><key>com.apple.private.xpc.launchd.job-manager</key><true/></dict></plist>")
    unent.write_bytes(b"\x00" * 65536 + b"<!DOCTYPE plist><plist><dict><key>com.apple.other</key><true/></dict></plist>")
    src.write_text("\n".join((stubs, routine_macros, registry, function("in_list"), lookup, hk_macro, until_gone, jm_cache, unserved, refused,
                              sdup_line, xstr_line, *(function(name) for name in functions), test)))
    subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-O1", str(src), "-o", str(binary)],
                   check=True)
    env = {key: value for key, value in os.environ.items() if key != "LSHOST_NAMES"}
    marker = Path(directory) / "marker"
    marker.mkdir()
    subprocess.run([str(binary), str(ent), str(unent), str(marker)], check=True, env=env)

# mo-4zvmmv: a name of LSHOST_NOROUTINE is served, and each of its requests gets MIG_BAD_ID at once; a sink's request stays without an answer.
refuse_test = r"""
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned mach_port_t;
typedef int kern_return_t;
typedef struct { unsigned msgh_bits, msgh_size; mach_port_t msgh_remote_port, msgh_local_port, msgh_voucher_port; int msgh_id; } mach_msg_header_t;
typedef struct { unsigned char int_rep; } NDR_record_t;
typedef struct { mach_msg_header_t Head; NDR_record_t NDR; kern_return_t RetCode; } mig_reply_error_t;
static const NDR_record_t NDR_record = {1};
enum { MACH_PORT_NULL = 0, KERN_SUCCESS = 0, MIG_BAD_ID = -303, MACH_SEND_MSG = 1, MACH_SEND_TIMEOUT = 16 };
#define MACH_MSGH_BITS(remote, local) ((remote) | (local) << 8)
#define MACH_MSGH_BITS_REMOTE(bits) ((bits) & 31)
static mig_reply_error_t sent;
static int sends, send_result;
static mach_port_t destroyed;
static kern_return_t mach_msg(mach_msg_header_t *h, int options, unsigned size, unsigned limit, mach_port_t port, unsigned timeout, mach_port_t notify)
{
    assert(options == (MACH_SEND_MSG | MACH_SEND_TIMEOUT) && size == sizeof sent && !limit && !port && !timeout && !notify);
    memcpy(&sent, h, size); sends++;
    return send_result;
}
static void mach_msg_destroy(mach_msg_header_t *h) { destroyed = h->msgh_remote_port; }
""" + "\n".join((function("in_list"), re.search(r"^static int is_indigo\(.*$", source, re.MULTILINE)[0], re.search(r"^static int hid_live\(.*$", source, re.MULTILINE)[0],
                 re.search(r"^static int is_noroutine\(.*$", source, re.MULTILINE)[0], function("is_sink"), function("refuse_routine"))) + r"""
int main(void)
{
    unsetenv("LSHOST_INDIGO");
    setenv("LSHOST_SINK", "com.example.log", 1);
    unsetenv("LSHOST_NOROUTINE");
    assert(is_sink("com.example.log") && !is_noroutine("com.example.log") && !is_sink("com.example.power"));
    setenv("LSHOST_NOROUTINE", "com.example.other,com.example.power", 1);
    assert(is_sink("com.example.power") && is_noroutine("com.example.power") && !is_noroutine("com.example.log") && !is_noroutine("com.example.pow"));
    mach_msg_header_t h = {MACH_MSGH_BITS(18, 17), 36, 77, 88, 0, 73022};
    refuse_routine(&h);
    assert(sends == 1 && sent.Head.msgh_id == 73122 && sent.Head.msgh_remote_port == 77 && sent.Head.msgh_bits == 18 && !sent.Head.msgh_local_port);
    assert(sent.RetCode == MIG_BAD_ID && sent.NDR.int_rep == 1 && destroyed == MACH_PORT_NULL);   /* the reply took the right */
    send_result = 0x10000004; h.msgh_remote_port = 78;
    refuse_routine(&h);
    assert(sends == 2 && destroyed == 78);   /* not sent: the right is given back */
    h.msgh_remote_port = MACH_PORT_NULL;
    refuse_routine(&h);
    assert(sends == 2);                      /* a message without a reply port */
    puts("lshost refused routine self-test passed");
}
"""
with tempfile.TemporaryDirectory(prefix="lshost-refuse-") as directory:
    src = Path(directory) / "refuse.c"
    src.write_text(refuse_test)
    subprocess.run([os.environ.get("CC", "cc"), "-std=gnu11", "-O1", "-Wall", "-Werror", str(src), "-o", str(src.with_suffix(""))], check=True)
    subprocess.run([str(src.with_suffix(""))], check=True)
serve = source[source.index("static int serve_one(void)"):]
assert 0 < serve.index("is_noroutine(reg[e].name)) { refuse_routine(&m.h); return 1; }") < serve.index("sink_free(&m.h); return 1;\n    }\n    unsigned id"), \
    "serve_one must refuse before it keeps a sink's message"

# Regression guard: lshost must stagger service spawns (one per serve_one() pass)
# rather than burst-spawning all launchDaemons in a while loop before serve_one() runs.
main_body = source[source.index("int main("):]
assert "if (cur < 0 && next < ng && (next < nsvc ||" in main_body, "lshost main must spawn one service per serve_one() pass"
assert "while (cur < 0 && next < ng && (next < nsvc ||" not in main_body, "lshost main must not burst-spawn all services before serve_one()"
assert "&& !until_gone_waits(svc[gate] > 0, mono_ns())" in main_body, "lshost main must not start a program while LSHOST_UNTIL_GONE waits"
assert "&& (next != ng - 1 || final_client_ready(final_after))" in main_body, "only the final client waits for the service"
assert "if (next < nsvc && until_gone_begin(jlabel, mono_ns())) gate = next;" in main_body, "lshost main must begin the wait when it starts the service"
assert "g_ind_client || g_until_gone ? 20 :" in source, "lshost must look at the path of LSHOST_UNTIL_GONE every 20 ms"
assert "lshost: ended before client ran: service %s pid %d exited status 0x%x" in main_body, "lshost must log early service exit at shutdown tail"
assert "setvbuf(stderr, NULL, _IOLBF, 0);" in main_body, "lshost must line-buffer stderr"
assert "demand_watch_active() ? 200 : 1000" in source, "lshost idle demand_watch_active timeout must be 200 ms"
assert "HOUSEKEEPING_INTERVAL_NS (200LL * 1000LL * 1000LL)" in source, "lshost housekeeping interval must be 200 ms"

# 14.806 regression guards: 0x3ef refusal drops the reply port (main wire behaviour) with repeat log dedup under LSHOST_QUIET>=2,
# and opt-in 0x3e8 LSHOST_DENY_JOBS returns {job-handle, job-state: 3, spawn-error: EPERM} via reply_body.
ext_refuse = source[source.index("if (!ext_allowed(label))"):source.index("struct sjob *j = NULL;", source.index("if (!ext_allowed(label))"))]
assert "refused_logged(label)" in ext_refuse, "0x3ef refusal must deduplicate repeat logs under LSHOST_QUIET>=2"
assert "return 0;" in ext_refuse and "return 1;" not in ext_refuse, "0x3ef refusal must return 0 (drop reply port, as on main)"
deny_block = source[source.index("if (job_denied(label))"):source.index("if (nsj == MAXSJ) return 0;", source.index("if (job_denied(label))"))]
assert 'wik(&w, &nb, "job-state", 0x4000, 3);' in deny_block, "LSHOST_DENY_JOBS must reply with job-state 3"
assert 'wik(&w, &nb, "spawn-error", 0x3000, EPERM);' in deny_block, "LSHOST_DENY_JOBS must reply with spawn-error EPERM"
assert "reply_body(h->msgh_remote_port, rpid, rver, &w, nb, id);" in deny_block, "LSHOST_DENY_JOBS must call reply_body"
ljob_start_body = source[source.index("static pid_t ljob_start("):source.index("static mach_msg_type_name_t g_ddisp;")]
sjob_spawn_body = source[source.index("static pid_t sjob_spawn("):source.index("#define JOB_MANAGER_KEY")]
assert "apply_lowprio_env(j->label, env, &ne, 1022);" in ljob_start_body, "ljob_start must apply LSHOST_LOWPRIO_JOBS"
assert "apply_lowprio_env(j->label, env, &ne, 1022);" in sjob_spawn_body, "sjob_spawn must apply LSHOST_LOWPRIO_JOBS"
assert "apply_nolog_env(j->label, env, &ne, 1022);" in ljob_start_body, "ljob_start must apply LSHOST_NOLOG_JOBS"
assert "apply_nolog_env(j->label, env, &ne, 1022);" in sjob_spawn_body, "sjob_spawn must apply LSHOST_NOLOG_JOBS"

# mo-4zvmmv: 0x3e8 reads the job's MachServices before the app starts (its first check-in can come at once), and an app's exit frees its names
submit = source[source.index("} else if (id == ROUTINE_JOB_SUBMIT) {"):source.index("} else if (id == ROUTINE_PID_ATTRS) {")]
assert 0 < submit.index('j->svcs = xdict_names(xfind(pl, e, "MachServices"), e);') < submit.index("pid_t p = sjob_spawn(j, pl, e);"), "0x3e8 must register MachServices before the spawn"
assert "(!sj[i].xpcsvc && sj[i].svcs && *sj[i].svcs)) sjob_names_reset(gone);" in source, "an app job's exit must give its names new ports"

# PlugInKit 0x3ef / 0x3ee / 0x32c regression guards (MauiAUSP, MacinTalkAUSP, SiriAUSP).
assert "#define ROUTINE_LOOKUP_EXT 0x4000032c" in source, "lshost.c must handle 0x32c PlugInKit lookup"
assert "id == ROUTINE_LOOKUP || id == ROUTINE_LOOKUP_DOMAIN || id == ROUTINE_LOOKUP_EXT" in source, "serve_one must treat 0x32c as a lookup"
assert "if (j && (j->ext_inst || (j->ext && !j->multi)))" in source, "0x3ee must direct-start !multi PlugInKit extensions"
assert "if (j && (j->ext_inst || (j->ext && !j->multi)) && run && with_handle)" in source, "put_info must return job-handle for !multi PlugInKit extensions"
assert "else if (j->done) { j->pid = 0; j->runs = 0; }" in source, "0x3ef slot reuse must reset runs for exited !multi extensions"
assert "int live_ext = j->inst || !j->multi;" in source, "put_attrs must allocate/return XPCServiceEndpointPort for single-instance !multi extensions"
assert "if (r < 0 && live_ext) r = add_service_port(rkey);" in source, "put_attrs must allocate service port for live_ext"
assert "if (live_ext && r >= 0 && reg[r].port != MACH_PORT_NULL" in source, "put_attrs must include XPCServiceEndpointPort for live_ext"
assert "xsvc_dict_ext(j, items, items + strlen(items), sub_raw, e);" in source, "0x3ef must preserve _AdditionalSubServices in j->xsd"
assert 'wkey(&d, "_AdditionalSubServices");' in source, "xsvc_dict_ext must write _AdditionalSubServices into j->xsd"
assert "name = ext_lookup_name(ext_name, sizeof ext_name, orig_name, subsvc);" in source, "0x32c must resolve subservice endpoint via ext_lookup_name"
