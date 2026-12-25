// 10.INIX-947: call log for the Mac oracle scripts/darwinuser/oracle947.sh ONLY. It is inserted (DYLD_INSERT_LIBRARIES) into one probe process
// of a watchOS simulator on the throwaway Mac VM, beside msglog830.c (Mach messages). It logs the calls that msglog830.c does not see: socket and
// connect, sysctl and sysctlbyname (the routing table list is mib 4.17.0.0.3.0), getifaddrs, if_nameindex, ioctl, open, dlopen, the notify(3) calls
// (with the key behind each token), xpc_connection_create(_mach_service) and the NECP calls (necp_open, necp_client_action, necp_session_*).
// Feature flags NL_ROUTE (hex of the AF_ROUTE request and reply, of the NET_RT_IFLIST list and of the SIOCGIF* results), NL_SOCK, NL_SYSCTL, NL_IF, NL_VARIADIC, NL_NOTIFY, NL_XPC, NL_NECP (oracle947.sh adds one group at a time and keeps those that pass a smoke test; the first runs aborted at load with all of them).
// Capture only: it passes every call through and changes no result. Nothing of it ships. The NECP calls are weak imports (a missing symbol logs nothing).
// Output: INIX947_LOG (one line per call, "netlog:" prefix, time in ns of CLOCK_UPTIME_RAW).
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <stdint.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <dlfcn.h>
#include <time.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <sys/types.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/sysctl.h>
#include <sys/ioctl.h>

static int lfd = -1;
static volatile int busy;  /* not __thread: run 46045484010 aborted at load with every hook, and a thread-local read in a hook that libSystem calls during start-up is the first suspect */
static void L(const char *fmt, ...) {
    if (lfd < 0 || busy) return;
    busy = 1;
    char b[640]; va_list ap; va_start(ap, fmt);
    int k = snprintf(b, sizeof b - 2, "netlog: %llu ", (unsigned long long)clock_gettime_nsec_np(CLOCK_UPTIME_RAW));
    if (k > 0 && k < (int)sizeof b - 2) { int n = vsnprintf(b + k, sizeof b - 2 - k, fmt, ap); if (n > 0) k += (n > (int)sizeof b - 3 - k) ? (int)sizeof b - 3 - k : n; }
    va_end(ap);
    b[k++] = '\n'; write(lfd, b, k);
    busy = 0;
}
#ifdef NL_ROUTE
static void LX(const char *tag, const void *p, size_t n) {   /* a hex dump, 32 bytes per line */
  const unsigned char *b = p; char t[120];
  for (size_t i = 0; i < n; i += 32) { int k = 0; for (size_t j = i; j < n && j < i + 32; j++) k += snprintf(t + k, sizeof t - k, "%02x", b[j]); L("  %s +%zu: %s", tag, i, t); }
}
static int rfd[16], nrfd;   /* AF_ROUTE sockets */
static int is_rfd(int fd) { for (int i = 0; i < nrfd; i++) if (rfd[i] == fd) return 1; return 0; }
#endif
__attribute__((constructor)) static void netlog_init(void) {
    const char *p = getenv("INIX947_LOG");
    if (!p) return;
    busy = 1; int f = open(p, O_WRONLY | O_CREAT | O_APPEND, 0644); busy = 0;
    if (f >= 0) lfd = f;
    L("init pid %d", (int)getpid());
}

#ifdef NL_SOCK
static int my_socket(int d, int t, int p) { int r = socket(d, t, p); int e = errno;
#ifdef NL_ROUTE
  if (r >= 0 && d == 17 && nrfd < 16) rfd[nrfd++] = r;
#endif
  L("socket(domain %d, type %d, proto %d) -> %d errno %d", d, t, p, r, r < 0 ? e : 0); errno = e; return r; }
static int my_connect(int s, const struct sockaddr *a, socklen_t l) {
    int r = connect(s, a, l); int e = errno;
    if (a && a->sa_family == AF_UNIX) L("connect(fd %d, unix \"%.100s\") -> %d errno %d", s, ((const struct sockaddr_un *)a)->sun_path, r, r < 0 ? e : 0);
    else L("connect(fd %d, family %d, len %u) -> %d errno %d", s, a ? a->sa_family : -1, (unsigned)l, r, r < 0 ? e : 0);
    errno = e; return r;
}
#endif
#ifdef NL_SYSCTL
static int my_sysctl(int *n, u_int nl, void *o, size_t *ol, void *nw, size_t nwl) {
    char b[160]; int k = 0; b[0] = 0;
    for (u_int i = 0; i < nl && i < 12 && k < 140; i++) k += snprintf(b + k, sizeof b - k, "%s%d", i ? "." : "", n[i]);
    size_t before = ol ? *ol : 0;
    int r = sysctl(n, nl, o, ol, nw, nwl); int e = errno;
    L("sysctl(%s, old %s, new %s) -> %d errno %d oldlen %zu -> %zu", b, o ? "buf" : "NULL", nw ? "set" : "NULL", r, r < 0 ? e : 0, before, ol ? *ol : 0);
#ifdef NL_ROUTE
    { static int dumped; if (r == 0 && o && ol && nl == 6 && n[0] == 4 && n[1] == 17 && n[4] == 3 && !dumped) { dumped = 1; LX("NET_RT_IFLIST reply", o, *ol > 4096 ? 4096 : *ol); } }
#endif
    errno = e; return r;
}
static int my_sysctlbyname(const char *n, void *o, size_t *ol, void *nw, size_t nwl) {
    int r = sysctlbyname(n, o, ol, nw, nwl); int e = errno;
    L("sysctlbyname(\"%s\") -> %d errno %d", n ? n : "(null)", r, r < 0 ? e : 0); errno = e; return r;
}
#endif
#ifdef NL_IF
static int my_getifaddrs(struct ifaddrs **ifap) {
    int r = getifaddrs(ifap); int e = errno;
    L("getifaddrs() -> %d", r);
    if (r == 0 && ifap) { int c = 0; for (struct ifaddrs *i = *ifap; i && c < 40; i = i->ifa_next, c++) L("  getifaddrs entry %s family %d flags 0x%x", i->ifa_name, i->ifa_addr ? i->ifa_addr->sa_family : -1, i->ifa_flags); }
    errno = e; return r;
}
static struct if_nameindex *my_if_nameindex(void) {
    struct if_nameindex *r = if_nameindex(); int e = errno;
    L("if_nameindex() -> %s", r ? "list" : "NULL");
    if (r) for (struct if_nameindex *i = r; i->if_index && i->if_name; i++) L("  if_nameindex entry %u %s", i->if_index, i->if_name);
    errno = e; return r;
}
static unsigned my_if_nametoindex(const char *n) { unsigned r = if_nametoindex(n); L("if_nametoindex(\"%s\") -> %u", n ? n : "(null)", r); return r; }
#endif
#ifdef NL_VARIADIC
static int my_ioctl(int fd, unsigned long req, ...) {
    va_list ap; va_start(ap, req); void *arg = va_arg(ap, void *); va_end(ap);
    int r = ioctl(fd, req, arg); int e = errno;
    L("ioctl(fd %d, req 0x%lx) -> %d errno %d", fd, req, r, r < 0 ? e : 0);
#ifdef NL_ROUTE
    if ((req & 0xffff0000UL) == 0xc0200000UL && arg) { char nm[17]; memcpy(nm, arg, 16); nm[16] = 0; L("  ifreq name \"%s\"", nm); LX("ifreq after", arg, 32); }
#endif
    errno = e; return r;
}
static int my_open(const char *p, int fl, ...) {
    int m = 0; if (fl & O_CREAT) { va_list ap; va_start(ap, fl); m = va_arg(ap, int); va_end(ap); }
    int r = open(p, fl, m); int e = errno;
    L("open(\"%.200s\", 0x%x) -> %d errno %d", p ? p : "(null)", fl, r, r < 0 ? e : 0); errno = e; return r;
}
static void *my_dlopen(const char *p, int fl) { void *r = dlopen(p, fl); L("dlopen(\"%.200s\", 0x%x) -> %s", p ? p : "(null)", fl, r ? "ok" : "NULL"); return r; }
#endif

#ifdef NL_ROUTE
static ssize_t my_write(int fd, const void *b, size_t n) {
  if (is_rfd(fd)) { L("write(route fd %d, %zu bytes)", fd, n); LX("route request", b, n > 512 ? 512 : n); }
  return write(fd, b, n);
}
static ssize_t my_read(int fd, void *b, size_t n) {
  ssize_t r = read(fd, b, n); int e = errno;
  if (is_rfd(fd)) { L("read(route fd %d, buflen %zu) -> %zd", fd, n, r); if (r > 0) LX("route reply", b, r > 512 ? 512 : r); }
  errno = e; return r;
}
#endif
#ifdef NL_NOTIFY
// notify(3): the key behind each token, so that notify_get_state(token) and notify_check(token) name their key
static struct { int tok; char key[160]; } tk[256]; static int ntk;
static void tk_add(int tok, const char *key) { if (ntk < 256) { tk[ntk].tok = tok; snprintf(tk[ntk].key, sizeof tk[ntk].key, "%s", key ? key : ""); ntk++; } }
static const char *tk_name(int tok) { for (int i = ntk - 1; i >= 0; i--) if (tk[i].tok == tok) return tk[i].key; return "?"; }
extern uint32_t notify_register_check(const char *, int *);
extern uint32_t notify_register_plain(const char *, int *);
extern uint32_t notify_register_dispatch(const char *, int *, void *, void *);
extern uint32_t notify_register_signal(const char *, int, int *);
extern uint32_t notify_register_mach_port(const char *, unsigned *, int, int *);
extern uint32_t notify_register_file_descriptor(const char *, int *, int, int *);
extern uint32_t notify_get_state(int, uint64_t *);
extern uint32_t notify_set_state(int, uint64_t);
extern uint32_t notify_check(int, int *);
extern uint32_t notify_post(const char *);
extern uint32_t notify_cancel(int);
static uint32_t reg(const char *fn, const char *key, uint32_t r, int *tok) { if (tok && r == 0) tk_add(*tok, key); L("%s(\"%s\") -> status %u token %d", fn, key ? key : "(null)", r, tok ? *tok : -1); return r; }
static uint32_t my_nrc(const char *k, int *t) { uint32_t r = notify_register_check(k, t); return reg("notify_register_check", k, r, t); }
static uint32_t my_nrp(const char *k, int *t) { uint32_t r = notify_register_plain(k, t); return reg("notify_register_plain", k, r, t); }
static uint32_t my_nrd(const char *k, int *t, void *q, void *h) { uint32_t r = notify_register_dispatch(k, t, q, h); return reg("notify_register_dispatch", k, r, t); }
static uint32_t my_nrs(const char *k, int s, int *t) { uint32_t r = notify_register_signal(k, s, t); return reg("notify_register_signal", k, r, t); }
static uint32_t my_nrm(const char *k, unsigned *p, int f, int *t) { uint32_t r = notify_register_mach_port(k, p, f, t); return reg("notify_register_mach_port", k, r, t); }
static uint32_t my_nrf(const char *k, int *fd, int f, int *t) { uint32_t r = notify_register_file_descriptor(k, fd, f, t); return reg("notify_register_file_descriptor", k, r, t); }
static uint32_t my_ngs(int t, uint64_t *s) { uint32_t r = notify_get_state(t, s); L("notify_get_state(token %d \"%s\") -> status %u state 0x%llx", t, tk_name(t), r, (unsigned long long)(s ? *s : 0)); return r; }
static uint32_t my_nss(int t, uint64_t s) { uint32_t r = notify_set_state(t, s); L("notify_set_state(token %d \"%s\", 0x%llx) -> status %u", t, tk_name(t), (unsigned long long)s, r); return r; }
static uint32_t my_nck(int t, int *c) { uint32_t r = notify_check(t, c); L("notify_check(token %d \"%s\") -> status %u changed %d", t, tk_name(t), r, c ? *c : -1); return r; }
static uint32_t my_npost(const char *k) { uint32_t r = notify_post(k); L("notify_post(\"%s\") -> status %u", k ? k : "(null)", r); return r; }
static uint32_t my_ncancel(int t) { L("notify_cancel(token %d \"%s\")", t, tk_name(t)); return notify_cancel(t); }

#endif
#ifdef NL_XPC
extern void *xpc_connection_create_mach_service(const char *, void *, uint64_t) __attribute__((weak_import));
extern void *xpc_connection_create(const char *, void *) __attribute__((weak_import));
static void *my_xcms(const char *n, void *q, uint64_t f) { L("xpc_connection_create_mach_service(\"%s\", flags 0x%llx)", n ? n : "(null)", (unsigned long long)f); return xpc_connection_create_mach_service(n, q, f); }
static void *my_xcc(const char *n, void *q) { L("xpc_connection_create(\"%s\")", n ? n : "(null)"); return xpc_connection_create(n, q); }

#endif
#ifdef NL_NECP
extern int necp_open(int) __attribute__((weak_import));
extern int necp_client_action(int, uint32_t, const uint8_t *, size_t, uint8_t *, size_t) __attribute__((weak_import));
extern int necp_session_open(int) __attribute__((weak_import));
extern int necp_session_action(int, uint32_t, uint8_t *, size_t, uint8_t *, size_t) __attribute__((weak_import));
static int my_necp_open(int f) { int r = necp_open(f); int e = errno; L("necp_open(flags 0x%x) -> %d errno %d", f, r, r < 0 ? e : 0); errno = e; return r; }
static int my_necp_ca(int fd, uint32_t a, const uint8_t *id, size_t il, uint8_t *b, size_t bl) {
    int r = necp_client_action(fd, a, id, il, b, bl); int e = errno;
    L("necp_client_action(fd %d, action %u, idlen %zu, buflen %zu) -> %d errno %d", fd, a, il, bl, r, r < 0 ? e : 0); errno = e; return r;
}
static int my_necp_so(int f) { int r = necp_session_open(f); int e = errno; L("necp_session_open(flags 0x%x) -> %d errno %d", f, r, r < 0 ? e : 0); errno = e; return r; }
static int my_necp_sa(int fd, uint32_t a, uint8_t *i, size_t il, uint8_t *o, size_t ol) {
    int r = necp_session_action(fd, a, i, il, o, ol); int e = errno;
    L("necp_session_action(fd %d, action %u) -> %d errno %d", fd, a, r, r < 0 ? e : 0); errno = e; return r;
}

#endif

#define IP(m, o) { (const void *)(m), (const void *)(o) }
__attribute__((used, section("__DATA,__interpose"))) static const struct { const void *r, *o; } ip[] = {
#ifdef NL_SOCK
    IP(my_socket, socket), IP(my_connect, connect),
#endif
#ifdef NL_SYSCTL
    IP(my_sysctl, sysctl), IP(my_sysctlbyname, sysctlbyname),
#endif
#ifdef NL_IF
    IP(my_getifaddrs, getifaddrs), IP(my_if_nameindex, if_nameindex), IP(my_if_nametoindex, if_nametoindex),
#endif
#ifdef NL_VARIADIC
    IP(my_ioctl, ioctl), IP(my_open, open), IP(my_dlopen, dlopen),
#endif
#ifdef NL_ROUTE
    IP(my_write, write), IP(my_read, read),
#endif
#ifdef NL_NOTIFY
    IP(my_nrc, notify_register_check), IP(my_nrp, notify_register_plain), IP(my_nrd, notify_register_dispatch), IP(my_nrs, notify_register_signal),
    IP(my_nrm, notify_register_mach_port), IP(my_nrf, notify_register_file_descriptor), IP(my_ngs, notify_get_state), IP(my_nss, notify_set_state),
    IP(my_nck, notify_check), IP(my_npost, notify_post), IP(my_ncancel, notify_cancel),
#endif
#ifdef NL_XPC
    IP(my_xcms, xpc_connection_create_mach_service), IP(my_xcc, xpc_connection_create),
#endif
#ifdef NL_NECP
    IP(my_necp_open, necp_open), IP(my_necp_ca, necp_client_action), IP(my_necp_so, necp_session_open), IP(my_necp_sa, necp_session_action),
#endif
};
