/* 10.INIX-758: what macOS answers for the host identity and process arguments that a consumer's platform-macos tests read.
 * Built on the Mac (scripts/darwinuser/oracle758.sh) and on Linux (clang --target=arm64-apple-macos11, run under dxrun); the two
 * outputs are compared line by line. Environment strings of this process are counted, never printed. */
#include <CoreFoundation/CoreFoundation.h>
#include <IOKit/IOKitLib.h>
#include <mach/mach_vm.h>
#include <errno.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/sysctl.h>
#include <sys/wait.h>
#include <unistd.h>
#include <mach-o/dyld.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <uuid/uuid.h>

#include <mach/mach.h>
#include <mach/mach_vm.h>
#include <mach/mig.h>

/* the wire of io_registry_entry_get_properties_bin_buf (device.defs, id 2888), sent by hand: IOKit.framework does not export the client
 * stub. Reply (iokitmig.h): header, body, one OOL descriptor, NDR, bufsize (u64), propertiesCnt. */
#pragma pack(push, 4)
typedef struct { mach_msg_header_t h; NDR_record_t ndr; uint64_t buf, bufsize; } bb_req;
typedef struct { mach_msg_header_t h; mach_msg_body_t body; mach_msg_ool_descriptor_t d; NDR_record_t ndr; uint64_t bufsize; uint32_t cnt; uint8_t trailer[64]; } bb_rep;
#pragma pack(pop)
static void raw_bin_buf(const char *label, mach_port_t e, uint64_t buf, uint64_t bufsize)
{
    static uint64_t full;   /* the length of the property table: the out-of-line size of the first call */
    union { bb_req q; bb_rep r; } u; memset(&u, 0, sizeof u);   /* the request is sent from, and the reply received into, one buffer */
    bb_req *qp = &u.q; bb_rep *rp = &u.r;
    qp->h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, MACH_MSG_TYPE_MAKE_SEND_ONCE);
    qp->h.msgh_size = sizeof(bb_req); qp->h.msgh_remote_port = e; mach_port_t rp_port = MACH_PORT_NULL; mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &rp_port);   /* a plain port: the Mac kills a process that sends a hand-made message with a MIG reply port */
    qp->h.msgh_local_port = rp_port; qp->h.msgh_id = 2888;
    qp->ndr = NDR_record; qp->buf = buf; qp->bufsize = bufsize;
    kern_return_t kr = mach_msg(&qp->h, MACH_SEND_MSG | MACH_RCV_MSG, sizeof(bb_req), sizeof(bb_rep), qp->h.msgh_local_port, MACH_MSG_TIMEOUT_NONE, MACH_PORT_NULL);
    bb_rep r = *rp;
    mach_port_mod_refs(mach_task_self(), rp_port, MACH_PORT_RIGHT_RECEIVE, -1);
    if (!full) full = r.d.size;
    printf("  raw bin_buf %s: mach_msg kr %d reply_id %d size_ok %d complex %d descriptors %u\n", label, kr, r.h.msgh_id - 2888, r.h.msgh_size == sizeof r - sizeof r.trailer || (r.h.msgh_size >= 64 && r.h.msgh_size <= 72),
           (r.h.msgh_bits & MACH_MSGH_BITS_COMPLEX) != 0, r.body.msgh_descriptor_count);
    printf("    ool address_nonnull %d size_is_full %d copy %d type %d | bufsize_is_full %d bufsize_is_given %d cnt_is_full %d cnt_zero %d | ndr %d\n",
           r.d.address != 0, r.d.size == full, r.d.copy, r.d.type, r.bufsize == full, r.bufsize == bufsize, r.cnt == full, r.cnt == 0, r.ndr.mig_vers);
    if (r.d.address && r.d.size) { printf("    ool first_word %x\n", *(unsigned *)r.d.address); mach_vm_deallocate(mach_task_self(), (mach_vm_address_t)r.d.address, r.d.size); }
}

static void cfprint(const char *label, CFTypeRef v)
{
    char b[512] = "";
    if (!v) { printf("%s: (null)\n", label); return; }
    CFTypeID t = CFGetTypeID(v);
    if (t == CFStringGetTypeID()) { CFStringGetCString(v, b, sizeof b, kCFStringEncodingUTF8); printf("%s: string %zu\n", label, strlen(b)); }
    else if (t == CFDataGetTypeID()) printf("%s: data %ld\n", label, (long)CFDataGetLength(v));
    else if (t == CFNumberGetTypeID()) printf("%s: number\n", label);
    else if (t == CFBooleanGetTypeID()) printf("%s: bool\n", label);
    else if (t == CFDictionaryGetTypeID()) printf("%s: dict %ld\n", label, (long)CFDictionaryGetCount(v));
    else if (t == CFArrayGetTypeID()) printf("%s: array %ld\n", label, (long)CFArrayGetCount(v));
    else printf("%s: type %lu\n", label, (unsigned long)t);
}

static void keys(const void *k, const void *v, void *ctx)
{
    char b[256] = "", l[300]; (void)ctx;
    CFStringGetCString(k, b, sizeof b, kCFStringEncodingUTF8);
    snprintf(l, sizeof l, "  prop %s", b);
    cfprint(l, v);
}

static int is_uuid(const char *s)
{
    if (strlen(s) != 36) return 0;
    for (int i = 0; i < 36; i++) {
        if (i == 8 || i == 13 || i == 18 || i == 23) { if (s[i] != '-') return 0; }
        else if (!((s[i] >= '0' && s[i] <= '9') || (s[i] >= 'A' && s[i] <= 'F'))) return 0;
    }
    return 1;
}

extern char **environ;
static void procargs(const char *label, pid_t pid, int show)
{
    int mib[3] = { CTL_KERN, KERN_PROCARGS2, pid };
    size_t sz = 0;
    int r = sysctl(mib, 3, NULL, &sz, NULL, 0);
    printf("%s: size query rc %d errno %d size>0 %d\n", label, r, r ? errno : 0, sz > 0);
    if (r) return;
    char *b = malloc(sz); size_t got = sz;
    r = sysctl(mib, 3, b, &got, NULL, 0);
    printf("%s: read rc %d errno %d\n", label, r, r ? errno : 0);
    if (r) { free(b); return; }
    int argc; memcpy(&argc, b, 4);
    size_t o = 4; const char *exe = b + o; o += strlen(exe) + 1;
    size_t pad = 0; while (o < got && !b[o]) { o++; pad++; }
    printf("%s: argc %d exec_path_is_absolute %d pad_after_exec %zu end_of_exec_aligned8 %d\n", label, argc, exe[0] == '/', pad, (int)((4 + strlen(exe) + 1 + pad) % 8 == 0));
    int n = 0, envc = 0;
    if (!show) for (char **e = environ; *e; e++) envc++;
    if (!show) printf("%s: environ count %d\n", label, envc);
    while (o < got) {
        const char *s = b + o; size_t l = strlen(s);
        if (n < argc) printf("%s:   argv[%d] %s\n", label, n, s);
        else if (show) printf("%s:   str[%d] %s\n", label, n, s);
        else if (n >= argc + envc) { const char *eq = strchr(s, '='); printf("%s:   after env [%d] key %.*s\n", label, n, eq ? (int)(eq - s) : (int)l, s); }
        n++; o += l + 1;
        while (o < got && !b[o]) o++;
    }
    printf("%s: strings after exec_path %d (argc %d)\n", label, n, argc);
    free(b);
}

/* 10.INIX-758 follow-up: a parent and its child share one per-user temp directory (confstr _CS_DARWIN_USER_TEMP_DIR and TMPDIR). The
 * child (argv: --tmp PARENT_CONFSTR PARENT_TMPDIR FILE) says whether it sees the same directories and the file its parent made. No path is printed. */
extern char **environ;
static void tmp_dirs(char *cs, size_t n, const char **td) { cs[0] = 0; confstr(_CS_DARWIN_USER_TEMP_DIR, cs, n); const char *t = getenv("TMPDIR"); *td = t ? t : ""; }
static int tmp_child(char **argv)
{
    char cs[1024]; const char *td; tmp_dirs(cs, sizeof cs, &td);
    printf("tmpdir child: confstr_equals_parent %d TMPDIR_equals_parent %d sees_parents_file %d confstr_dir_exists %d\n",
           !strcmp(cs, argv[2]), !strcmp(td, argv[3]), access(argv[4], F_OK) == 0, access(cs, F_OK) == 0);
    return 0;
}
static void tmp_parent(void)
{
    char cs[1024], file[1100]; const char *td; tmp_dirs(cs, sizeof cs, &td);
    snprintf(file, sizeof file, "%s/probe758-tmp-%d", cs, getpid());
    int fd = open(file, O_CREAT | O_WRONLY, 0600); if (fd >= 0) close(fd);
    printf("tmpdir parent: confstr_nonempty %d confstr_ends_slash %d TMPDIR_set %d TMPDIR_equals_confstr %d file_made %d\n",
           cs[0] != 0, cs[0] && cs[strlen(cs) - 1] == '/', td[0] != 0, !strcmp(td, cs), fd >= 0);
    /* 10.INIX-922: the environment a Darwin process starts with. A runner's job on the Mac has the runner's PATH entries, then launchd's default
     * tail (Mac record docs/research/artifacts/inix-751/mac-oracle.txt, "default environment", /usr/bin:/bin:/usr/sbin:/sbin), so the raw value is
     * printed and the checks name what must hold on both: /bin and /sbin are on PATH, and TMPDIR is confstr's string under /var/folders. */
    const char *pa = getenv("PATH"); if (!pa) pa = "";
    printf("env PATH=%s\n", pa);
    int has_bin = 0, has_sbin = 0;
    for (const char *p = pa; ; ) {
        const char *q = strchr(p, ':'); size_t n = q ? (size_t)(q - p) : strlen(p);
        if (n == 4 && !strncmp(p, "/bin", 4)) has_bin = 1;
        if (n == 5 && !strncmp(p, "/sbin", 5)) has_sbin = 1;
        if (!q) break;
        p = q + 1;
    }
    printf("env PATH_has_bin %d PATH_has_sbin %d TMPDIR_under_var_folders %d TMPDIR_ends_T_slash %d\n", has_bin, has_sbin,
           !strncmp(td, "/var/folders/", 13), strlen(td) > 3 && !strcmp(td + strlen(td) - 3, "/T/"));
    char exe[4096]; uint32_t el = sizeof exe; _NSGetExecutablePath(exe, &el);
    char *av[] = { exe, "--tmp", cs, (char *)td, file, NULL }; pid_t c;
    int r = posix_spawn(&c, exe, NULL, NULL, av, environ);
    printf("tmpdir spawn rc %d\n", r);
    if (!r) waitpid(c, NULL, 0);
    /* a system tool (cat) opens the parent's file by its absolute path: exit 0 on the Mac */
    char *cat[] = { "cat", file, NULL }; int st = -1;
    r = posix_spawnp(&c, "cat", NULL, NULL, cat, environ);
    if (!r) { waitpid(c, &st, 0); }
    printf("tmpdir system cat of the parent's file: spawn rc %d exit %d\n", r, WIFEXITED(st) ? WEXITSTATUS(st) : -1);
    char *cat2[] = { "cat", file, NULL }; st = -1;
    r = posix_spawn(&c, "/bin/cat", NULL, NULL, cat2, environ);
    if (!r) { waitpid(c, &st, 0); }
    printf("tmpdir /bin/cat of the parent's file: spawn rc %d exit %d\n", r, WIFEXITED(st) ? WEXITSTATUS(st) : -1);
    unlink(file);
}

int main(int argc, char **argv)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    if (argc == 5 && !strcmp(argv[1], "--tmp")) return tmp_child(argv);
    io_service_t s = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching("IOPlatformExpertDevice"));
    printf("IOPlatformExpertDevice found %d\n", s != 0);
    char uu[64] = "";
    if (s) {
        io_name_t nm, cls; IORegistryEntryGetName(s, nm); IOObjectGetClass(s, cls);
        printf("  class %s conforms_IOService %d conforms_IOPlatformExpertDevice %d\n", cls, IOObjectConformsTo(s, "IOService"), IOObjectConformsTo(s, "IOPlatformExpertDevice"));
        printf("  name_nonempty %d\n", nm[0] != 0);
        io_registry_entry_t p = 0; kern_return_t kr = IORegistryEntryGetParentEntry(s, kIOServicePlane, &p);
        io_name_t pn = ""; if (!kr) IORegistryEntryGetName(p, pn);
        printf("  parent kr %d name %s\n", kr, pn);
        CFTypeRef u = IORegistryEntryCreateCFProperty(s, CFSTR("IOPlatformUUID"), kCFAllocatorDefault, 0);
        cfprint("  IOPlatformUUID", u);
        if (u && CFGetTypeID(u) == CFStringGetTypeID()) { CFStringGetCString(u, uu, sizeof uu, kCFStringEncodingUTF8); printf("  IOPlatformUUID is_uuid %d\n", is_uuid(uu)); }
        CFTypeRef u2 = IORegistryEntryCreateCFProperty(s, CFSTR("IOPlatformUUID"), kCFAllocatorDefault, 0);
        printf("  IOPlatformUUID stable %d\n", u && u2 && CFEqual(u, u2));
        CFTypeRef none = IORegistryEntryCreateCFProperty(s, CFSTR("NoSuchProperty758"), kCFAllocatorDefault, 0);
        printf("  missing property null %d\n", none == NULL);
        CFMutableDictionaryRef d = NULL; kr = IORegistryEntryCreateCFProperties(s, &d, kCFAllocatorDefault, 0);
        printf("  properties kr %d\n", kr);
        if (!kr && d) CFDictionaryApplyFunction(d, keys, NULL);
        {   /* the wire: out of line when there is no buffer or it is too small, else into the buffer. Uses the full length the CF call implies */
            static char big[65536];
            /* only under dxrun (PROBE758_RAW=1): the Mac kills (SIGKILL, runs 45607707933 and 45616463953) a process that sends this hand-made
             * message, whatever the reply port. The wire layout is the SDK header's (iokitmig.h), the one the Mac client reads */
            if (getenv("PROBE758_RAW")) {
                raw_bin_buf("no buffer", s, 0, 0);
                raw_bin_buf("big buffer", s, (uint64_t)big, sizeof big);
                raw_bin_buf("small buffer", s, (uint64_t)big, 16);
            }
        }
        io_iterator_t it = 0; kr = IOServiceGetMatchingServices(kIOMainPortDefault, IOServiceMatching("IOPlatformExpertDevice"), &it);
        int n = 0; io_object_t o; while (!kr && (o = IOIteratorNext(it))) { n++; IOObjectRelease(o); }
        printf("  matching services %d\n", n);
        io_service_t r = IORegistryGetRootEntry(kIOMainPortDefault); io_iterator_t ci = 0; int found = 0;
        if (!IORegistryEntryGetChildIterator(r, kIOServicePlane, &ci)) while ((o = IOIteratorNext(ci))) { if (IOObjectIsEqualTo(o, s)) found = 1; IOObjectRelease(o); }
        printf("  child of root %d\n", found);
    }
    uuid_t h; struct timespec ts = { 0, 0 };
    int r = gethostuuid(h, &ts);
    uuid_string_t hs = ""; if (!r) uuid_unparse_upper(h, hs);
    printf("gethostuuid rc %d equals_IOPlatformUUID %d\n", r, !r && !strcmp(hs, uu));
    int am; size_t al = sizeof am; sysctlbyname("kern.argmax", &am, &al, NULL, 0); printf("kern.argmax %d\n", am);
    procargs("self", getpid(), 0);
    pid_t c; char *cav[] = { "sleep", "5", NULL }; char *cev[] = { "PROBE758=one", "EMPTY=", "SP=a b", NULL };
    r = posix_spawnp(&c, "sleep", NULL, NULL, cav, cev);
    printf("spawn rc %d\n", r);
    if (!r) { usleep(300000); procargs("child", c, 1); kill(c, 9); usleep(300000); procargs("zombie", c, 1); waitpid(c, NULL, 0); procargs("reaped", c, 1); }
    char *nav[] = { "nap", "5", NULL };
    r = posix_spawn(&c, "/bin/sleep", NULL, NULL, nav, cev);
    printf("spawn argv0 rc %d\n", r);
    if (!r) { usleep(300000); procargs("argv0", c, 1); kill(c, 9); waitpid(c, NULL, 0); }
    procargs("nopid", 999999, 1);
    procargs("pid1", 1, 0);
    tmp_parent();
    return 0;
}
