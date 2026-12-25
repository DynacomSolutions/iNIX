/* 12.INIX-698: the network for a Darwin process, when DXRUN_NET=1 is set. Without it every network call keeps its old answer (ENOSYS),
 * so no other run changes.
 *
 * Two parts, both written from XNU's published sources (bsd/sys/socket.h, bsd/netinet/in.h, bsd/net/necp.h, bsd/net/necp_client.c,
 * xnu-12377) as interface documentation:
 *
 *  - BSD sockets on the host's sockets. Darwin and Linux share the socket numbers for AF_INET, AF_UNIX, SOCK_STREAM, SOCK_DGRAM and the
 *    IP protocols; they differ in the sockaddr header (Darwin: a length byte, then a one-byte family; AF_INET6 is 30, Linux 10), in
 *    struct msghdr and struct cmsghdr, in the socket option numbers and in the MSG_ flags. Each call converts them.
 *  - NECP, the kernel's network policy client interface that Network.framework asks before it resolves or connects. XNU answers a
 *    client with a TLV result: is the path satisfied, and through which interface. This layer has no policy: every client gets the
 *    same result, a satisfied path through one interface, "en0", that stands for the host's network. An observer (push) descriptor gets
 *    nothing. Connections then go out through the host's own sockets; nothing is answered locally.
 */
#include "dx.h"
#include "sysnums.h"
#include "netif.h"

#define R(x) ({ long _r = (long)(x); _r < 0 && _r >= -4095 ? -dx_errno(_r) : _r; })

/* ---- descriptor marks ---- */
#define NFD 4096
static u64 nosigpipe[NFD / 64];   /* SO_NOSIGPIPE: send with MSG_NOSIGNAL */
static u64 necpfd[NFD / 64];      /* an NECP descriptor (an eventfd) */
static u64 routefd[NFD / 64];     /* 10.INIX-932: a routing socket stand-in (a local datagram socket) */
static u64 connecting[NFD / 64];  /* connect() was called: a closed TCP state now means disconnected */
static int sockerr[NFD];          /* a pending socket error taken from the host for EVFILT_SOCK, until SO_ERROR reads it (Darwin errno) */
static void route_close(int fd);
static int mark(u64 *m, int fd) { return fd >= 0 && fd < NFD && (m[fd / 64] >> (fd % 64) & 1); }
static void setmark(u64 *m, int fd, int on) { if (fd < 0 || fd >= NFD) return; if (on) m[fd / 64] |= 1ull << (fd % 64); else m[fd / 64] &= ~(1ull << (fd % 64)); }

/* ---- sockaddr ---- */
#define D_AF_INET6 30
#define L_AF_INET6 10

/* 10.INIX-784: a local socket whose host path does not fit sun_path is named through a short link to its directory:
 * /tmp/.dxrun-sun-<uid>/<hash of the directory> -> the directory. The link's name depends only on the directory, so every dxrun process
 * (a client, a child) finds the same one, and an address the kernel gives back is turned into the directory's path again (sun_long). */
#define SUN_DIR "/tmp/.dxrun-sun-"
/* 10.INIX-902: where the links go, in this order (the first that makes the path fit sun_path): $XDG_RUNTIME_DIR/dxrun-sun, then a short folder
 * in the run folder (DXRUN_TMP/s, removed with it), then /tmp/.dxrun-sun-<uid> as before. The first two exist only when TMPDIR or DXRUN_TMP is set
 * (tmpdir.c); without them the host's /tmp is used as it always was. A CI pod without XDG_RUNTIME_DIR gets DXRUN_TMP/s when TMPDIR is short, else /tmp. */
#define SUN_CANDIDATES 3
static int sun_linkdir(int k, char *out, size_t n)
{
    if (k == 0) { const char *x = dx_tmp_xdg(); if (!x) return -1; dx_snprintf(out, n, "%s/dxrun-sun", x); return 0; }
    if (k == 1) { const char *t = dx_tmp_dir(); if (!t) return -1; dx_snprintf(out, n, "%s/s", t); return 0; }
    dx_snprintf(out, n, SUN_DIR "%u", (u32)lsys0(L_getuid)); return 0;
}
long dx_sun_short(const char *hp, char *out, size_t n, size_t extra)
{
    char dir[4096], base[4096], ld[320], link[512];
    dx_strlcpy(dir, hp, sizeof dir);
    char *sl = NULL; for (char *c = dir; *c; c++) if (*c == '/') sl = c;
    if (!sl || sl == dir) return -1;
    *sl = 0; dx_strlcpy(base, sl + 1, sizeof base);
    u64 h = 1469598103934665603ull; for (const char *c = dir; *c; c++) { h ^= (u8)*c; h *= 1099511628211ull; }
    for (int k = 0; k < SUN_CANDIDATES; k++) {
        if (sun_linkdir(k, ld, sizeof ld) < 0) continue;
        dx_snprintf(link, sizeof link, "%s/%lx", ld, (unsigned long)h);
        if (strlen(link) + 1 + strlen(base) + extra >= 108) continue;
        lsys3(L_mkdirat, L_AT_FDCWD, ld, 0700);
        char cur[4096]; long r = lsys4(L_readlinkat, L_AT_FDCWD, link, cur, sizeof cur - 1);
        if (r < 0 || (cur[r] = 0, strcmp(cur, dir))) {
            if (r >= 0) lsys3(L_unlinkat, L_AT_FDCWD, link, 0); /* a link left by another directory with the same hash: name this one */
            if (lsys3(L_symlinkat, dir, L_AT_FDCWD, link) < 0) {
                r = lsys4(L_readlinkat, L_AT_FDCWD, link, cur, sizeof cur - 1);
                if (r < 0 || (cur[r] = 0, strcmp(cur, dir))) continue;
            }
        }
        dx_snprintf(out, n, "%s/%s", link, base);
        return 0;
    }
    return -1;
}
static long sun_short(const char *hp, char *out, size_t n) { return dx_sun_short(hp, out, n, 0); }
/* a short-link address back to the host path, in place */
static void sun_long(char *p, size_t n)
{
    for (int k = 0; k < SUN_CANDIDATES; k++) {
        char ld[320]; if (sun_linkdir(k, ld, sizeof ld) < 0) continue;
        size_t ll = strlen(ld);
        if (strncmp(p, ld, ll) || p[ll] != '/') continue;
        char *sl = strchr(p + ll + 1, '/'); if (!sl) return;
        char link[512]; size_t kk = (size_t)(sl - p); if (kk >= sizeof link) return;
        memcpy(link, p, kk); link[kk] = 0;
        char dir[4096]; long r = lsys4(L_readlinkat, L_AT_FDCWD, link, dir, sizeof dir - 1);
        if (r <= 0) return;
        dir[r] = 0;
        char out[4096]; dx_snprintf(out, sizeof out, "%s%s", dir, sl);
        dx_strlcpy(p, out, n);
        return;
    }
}

/* Darwin sockaddr -> Linux; returns the Linux length or a -Darwin errno */
static long sa_in(const u8 *d, u32 dlen, u8 *l, u32 lmax)
{
    if (!d || dlen < 2) return -22;
    int fam = d[1];
    memset(l, 0, lmax);
    switch (fam) {
    case 0: *(u16 *)l = 0; return 16;
    case 2: if (dlen < 16) return -22; *(u16 *)l = 2; memcpy(l + 2, d + 2, 14); return 16;
    case D_AF_INET6: if (dlen < 28) return -22; *(u16 *)l = L_AF_INET6; memcpy(l + 2, d + 2, 26); return 28;
    case 1: {
        char p[105] = {0}; u32 n = dlen > 2 ? dlen - 2 : 0; if (n > 104) n = 104;
        for (u32 i = 0; i < n && d[2 + i]; i++) p[i] = (char)d[2 + i];
        *(u16 *)l = 1;
        if (!p[0]) return 2; /* no name: the kernel names it (autobind) or refuses it */
        char hp[4096];
        if (p[0] == '/' && !dx_hostpath_create(p, hp, sizeof hp)) {
            /* 10.INIX-784: the host path of a Darwin path (the temp dir is root + /private/var/folders/...) is often longer than
             * Linux's 108-byte sun_path; it was cut back to the Darwin path, which names nothing on the host */
            if (strlen(hp) >= 108 && sun_short(hp, hp, sizeof hp) < 0) return -63; /* ENAMETOOLONG */
            dx_strlcpy((char *)l + 2, hp, 108);
        } else dx_strlcpy((char *)l + 2, p, 108);
        DX_TRACE(1, "    sockaddr unix %s -> %s\n", p, (char *)l + 2);
        return 2 + (long)strlen((char *)l + 2) + 1;
    }
    default: return -47; /* EAFNOSUPPORT */
    }
}

/* Linux sockaddr -> Darwin into out (capacity *len), *len set to the Darwin length */
static void sa_out(const u8 *l, u32 llen, u8 *out, u32 *len)
{
    u8 d[128]; u32 n = 0;
    memset(d, 0, sizeof d);
    int fam = llen >= 2 ? *(const u16 *)l : 0;
    if (fam == 2) { n = 16; memcpy(d + 2, l + 2, 14); d[1] = 2; }
    else if (fam == L_AF_INET6) { n = 28; memcpy(d + 2, l + 2, 26); d[1] = D_AF_INET6; }
    else if (fam == 1) {
        char p[4096] = {0}; u32 k = llen > 2 ? llen - 2 : 0; if (k > 107) k = 107;
        memcpy(p, l + 2, k); p[k] = 0;
        if (!p[0]) n = 16; /* 10.INIX-784: an unnamed socket is XNU's sun_noname: a 16-byte sockaddr of AF_LOCAL, all zero */
        else {
            sun_long(p, sizeof p); dx_darwinpath(p);
            size_t pl = strlen(p); if (pl > 103) pl = 103;
            memcpy(d + 2, p, pl); n = (u32)(2 + pl + 1);
        }
        d[1] = 1;
    } else { n = 2; d[1] = (u8)fam; }
    d[0] = (u8)n;
    if (out && len) { u32 c = *len < n ? *len : n; memcpy(out, d, c); }
    if (len) *len = n;
}

/* ---- options and flags ---- */
static int msgflags(int f)
{
    int r = f & 7;                 /* OOB PEEK DONTROUTE */
    if (f & 0x40) r |= 0x100;      /* WAITALL */
    if (f & 0x80) r |= 0x40;       /* DONTWAIT */
    if (f & 0x8) r |= 0x80;        /* EOR */
    return r;
}
static int msgflags_back(int f)
{
    int r = f & 7;
    if (f & 0x8) r |= 0x20;        /* CTRUNC */
    if (f & 0x20) r |= 0x10;       /* TRUNC */
    if (f & 0x80) r |= 0x8;        /* EOR */
    return r;
}

/* Darwin (level, name) -> Linux; 0 = known, 1 = accept and ignore (Darwin-only), -1 = ENOPROTOOPT */
static int sockopt(int *lvl, int *nm)
{
    int L = *lvl, N = *nm;
    if (L == 0xffff) {
        *lvl = 1;
        switch (N) {
        case 0x4: *nm = 2; return 0;      /* SO_REUSEADDR */
        case 0x8: *nm = 9; return 0;      /* SO_KEEPALIVE */
        case 0x10: *nm = 5; return 0;     /* SO_DONTROUTE */
        case 0x20: *nm = 6; return 0;     /* SO_BROADCAST */
        case 0x80: case 0x1080: *nm = 13; return 0; /* SO_LINGER, SO_LINGER_SEC */
        case 0x100: *nm = 10; return 0;   /* SO_OOBINLINE */
        case 0x200: *nm = 15; return 0;   /* SO_REUSEPORT */
        case 0x400: *nm = 29; return 0;   /* SO_TIMESTAMP */
        case 0x1001: *nm = 7; return 0;   /* SO_SNDBUF */
        case 0x1002: *nm = 8; return 0;   /* SO_RCVBUF */
        case 0x1003: *nm = 19; return 0;  /* SO_SNDLOWAT */
        case 0x1004: *nm = 18; return 0;  /* SO_RCVLOWAT */
        case 0x1005: *nm = 21; return 0;  /* SO_SNDTIMEO */
        case 0x1006: *nm = 20; return 0;  /* SO_RCVTIMEO */
        case 0x1007: *nm = 4; return 0;   /* SO_ERROR */
        case 0x1008: *nm = 3; return 0;   /* SO_TYPE */
        default: return 1;                /* SO_NOSIGPIPE, SO_NREAD, SO_NECP_*, SO_TRAFFIC_CLASS, SO_DELEGATED... */
        }
    }
    if (L == 6) { /* IPPROTO_TCP */
        switch (N) {
        case 1: return 0;                 /* TCP_NODELAY */
        case 2: return 0;                 /* TCP_MAXSEG */
        case 0x10: *nm = 4; return 0;     /* TCP_KEEPALIVE -> TCP_KEEPIDLE */
        case 0x101: *nm = 5; return 0;    /* TCP_KEEPINTVL */
        case 0x102: *nm = 6; return 0;    /* TCP_KEEPCNT */
        case 0x201: *nm = 25; return 0;   /* TCP_NOTSENT_LOWAT */
        default: return 1;
        }
    }
    if (L == 0) { /* IPPROTO_IP */
        switch (N) {
        case 3: *nm = 1; return 0;        /* IP_TOS */
        case 4: *nm = 2; return 0;        /* IP_TTL */
        default: return 1;
        }
    }
    if (L == 41) { /* IPPROTO_IPV6 */
        switch (N) {
        case 27: *nm = 26; return 0;      /* IPV6_V6ONLY */
        case 4: *nm = 16; return 0;       /* IPV6_UNICAST_HOPS */
        case 36: *nm = 67; return 0;      /* IPV6_TCLASS */
        default: return 1;
        }
    }
    return 1;
}

/* ---- NECP ---- */
#define NECP_IFINDEX DX_EN0_INDEX /* 10.INIX-943: one en0 for NECP, the routing socket, the interface list and the ioctls (netif.c) */
#define NECP_IFGEN 1
#define NFLOW 8
struct necp_client { u8 id[16]; u8 *params; u32 plen; int fd; int read; int nflow; u8 flow[NFLOW][16]; struct necp_client *next; };
static struct necp_client *clients;
DX_LOCK(necp_lock);

static u8 *tlv(u8 *p, u8 type, u32 len, const void *v) { p[0] = type; memcpy(p + 1, &len, 4); if (len) memcpy(p + 5, v, len); return p + 5 + len; }

static u32 necp_result(struct necp_client *c, u8 *buf)
{
    u8 *p = buf;
    u32 flags = 0x20 /* SATISFIED */ | 0x4 /* HAS_IPV4 */ | 0x100000 /* IS_GLOBAL_INTERNET */, zero = 0, ifx = NECP_IFINDEX, mtu = 1500;
    p = tlv(p, 7, 4, &flags);                       /* NECP_CLIENT_RESULT_FLAGS */
    p = tlv(p, 1, 16, c->id);                       /* CLIENT_ID */
    p = tlv(p, 2, 4, &zero);                        /* POLICY_RESULT: none */
    p = tlv(p, 5, 4, &ifx);                         /* INTERFACE_INDEX */
    p = tlv(p, 10, 4, &mtu);                        /* EFFECTIVE_MTU */
    u32 ifs[2] = { NECP_IFGEN, NECP_IFINDEX };      /* struct necp_client_result_interface {generation, index} */
    p = tlv(p, 8, 8, ifs);                          /* INTERFACE */
    return (u32)(p - buf);
}

static void necp_kick(int fd, int on)
{
    if (on) { u64 v = 1; lsys3(L_write, fd, &v, 8); }
    else { u64 v; lsys3(L_read, fd, &v, 8); }
}

long dx_necp_open(u64 *a)
{
    if (!dx.net) return -78;
    int fd = (int)lsys2(L_eventfd2, 0, 04000 /* EFD_NONBLOCK */ | L_O_CLOEXEC);
    if (fd < 0) return -dx_errno(fd);
    setmark(necpfd, fd, 1);
    DX_TRACE(1, "    necp_open flags 0x%lx -> fd %d\n", a[0], fd);
    return fd;
}

long dx_necp_client_action(u64 *a)
{
    if (!dx.net) return -78;
    int fd = (int)a[0]; u32 action = (u32)a[1]; u8 *cid = (u8 *)a[2]; u64 cidlen = a[3]; u8 *buf = (u8 *)a[4]; u64 bsz = a[5];
    if (!mark(necpfd, fd)) return -9; /* EBADF */
    DX_TRACE(1, "    necp action %u id_len %lu buf %lu\n", action, cidlen, bsz);
    long rv = 0;
    dx_lock(&necp_lock);
    switch (action) {
    case 1: { /* ADD */
        if (!cid || cidlen != 16 || !buf || !bsz) { rv = -22; break; }
        struct necp_client *c = dx_calloc(sizeof *c);
        dx_random(c->id, 16); c->id[6] = (c->id[6] & 0x0f) | 0x40; c->id[8] = (c->id[8] & 0x3f) | 0x80;
        c->params = dx_alloc(bsz); memcpy(c->params, buf, bsz); c->plen = (u32)bsz; c->fd = fd;
        c->next = clients; clients = c;
        memcpy(cid, c->id, 16);
        necp_kick(fd, 1);
        break;
    }
    case 2: { /* REMOVE */
        if (!cid || cidlen != 16) { rv = -22; break; }
        for (struct necp_client **pp = &clients; *pp; pp = &(*pp)->next)
            if ((*pp)->fd == fd && !memcmp((*pp)->id, cid, 16)) { struct necp_client *c = *pp; *pp = c->next; dx_free(c->params); dx_free(c); break; }
        break;
    }
    case 3: case 4: case 16: case 26: { /* COPY_PARAMETERS, COPY_RESULT, COPY_UPDATED_RESULT(_FINAL) */
        if (!buf || !bsz) { rv = -22; break; }
        static const u8 nul[16];
        int wild = !cid || (cidlen == 16 && !memcmp(cid, nul, 16));
        if (cid && cidlen != 16) { rv = -34; break; }
        struct necp_client *c = NULL;
        for (struct necp_client *x = clients; x; x = x->next) {
            if (x->fd != fd) continue;
            if (wild ? (action != 3 && !x->read) : !memcmp(x->id, cid, 16)) { c = x; break; }
            if (!wild) { int f = 0; for (int i = 0; i < x->nflow; i++) if (!memcmp(x->flow[i], cid, 16)) f = 1; if (f) { c = x; break; } }
        }
        if (!c) { rv = wild ? 0 : -2; break; }
        if (action == 3) { if (bsz < c->plen) { rv = -22; break; } memcpy(buf, c->params, c->plen); rv = c->plen; break; }
        if ((action == 16 || action == 26) && c->read) { rv = 0; break; }
        u8 res[256]; u32 n = necp_result(c, res);
        if (bsz < n) { rv = -22; break; }
        memcpy(buf, res, n); rv = n; c->read = 1;
        if (wild && cid) memcpy(cid, c->id, 16);
        int more = 0; for (struct necp_client *x = clients; x; x = x->next) if (x->fd == fd && !x->read) more = 1;
        if (!more) necp_kick(fd, 0);
        break;
    }
    case 5: { /* COPY_LIST: struct necp_client_list {u32 client_count; uuid_t clients[]} */
        u32 n = 0; for (struct necp_client *x = clients; x; x = x->next) if (x->fd == fd) n++;
        if (!buf || bsz < 4 + 16ul * n) { rv = -22; break; }
        *(u32 *)buf = n; u32 i = 0;
        for (struct necp_client *x = clients; x; x = x->next) if (x->fd == fd) memcpy(buf + 4 + 16 * i++, x->id, 16);
        rv = 4 + 16 * n; break;
    }
    case 9: { /* COPY_INTERFACE: struct necp_interface_details */
        if (!cid || cidlen != 4 || !buf || bsz < 116) { rv = -22; break; }
        u32 ix = *(u32 *)cid;
        if (ix != NECP_IFINDEX) { rv = -2; break; }
        memset(buf, 0, 116);
        dx_strlcpy((char *)buf, "en0", 24);
        u32 *w = (u32 *)(buf + 24);
        w[0] = NECP_IFINDEX; w[1] = NECP_IFGEN; w[2] = 2 /* IFRTYPE_FUNCTIONAL_WIRED */; w[3] = 0;
        w[4] = 0x0200 /* SUPPORTS_MULTICAST */ | 0x0400 /* HAS_DNS */ | 0x1000 /* IPV4_ROUTABLE */; w[5] = 1500;
        rv = 0; break;
    }
    case 17: case 18: { /* ADD_FLOW: a flow registration of the client (no nexus is offered), its id written back; REMOVE_FLOW */
        if (!cid || cidlen != 16) { rv = -22; break; }
        if (action == 18) {
            for (struct necp_client *x = clients; x; x = x->next) for (int i = 0; i < x->nflow; i++)
                if (!memcmp(x->flow[i], cid, 16)) { memcpy(x->flow[i], x->flow[--x->nflow], 16); break; }
            break;
        }
        if (!buf || bsz < 36) { rv = -22; break; }
        struct necp_client *c = NULL;
        for (struct necp_client *x = clients; x; x = x->next) if (x->fd == fd && !memcmp(x->id, cid, 16)) { c = x; break; }
        if (!c) { rv = -2; break; }
        if (c->nflow == NFLOW) { rv = -12; break; }
        u8 *fid = c->flow[c->nflow++];
        dx_random(fid, 16); fid[6] = (fid[6] & 0x0f) | 0x40; fid[8] = (fid[8] & 0x3f) | 0x80;
        memcpy(buf + 16, fid, 16);
        DX_TRACE(1, "    necp add flow flags 0x%x\n", *(u16 *)(buf + 32));
        break;
    }
    case 13: rv = -45; break; /* MAP_SYSCTLS */
    case 11: if (buf && bsz) memset(buf, 0, bsz); rv = 0; break;
    case 7: case 12: case 14: case 10: rv = 0; break; /* AGENT, AGENT_USE, UPDATE_CACHE, SET_STATISTICS, COPY_ROUTE_STATISTICS */
    default:
        DX_TRACE(1, "    necp action %u not implemented\n", action);
        rv = -45; break;
    }
    dx_unlock(&necp_lock);
    return rv;
}

void dx_net_close(int fd)
{
    if (mark(necpfd, fd)) {
        dx_lock(&necp_lock);
        for (struct necp_client **pp = &clients; *pp; ) {
            if ((*pp)->fd == fd) { struct necp_client *c = *pp; *pp = c->next; dx_free(c->params); dx_free(c); }
            else pp = &(*pp)->next;
        }
        dx_unlock(&necp_lock);
    }
    setmark(necpfd, fd, 0); setmark(nosigpipe, fd, 0); route_close(fd); setmark(connecting, fd, 0); setmark(routefd, fd, 0);
    if (fd >= 0 && fd < NFD) sockerr[fd] = 0;
}

/* ---- sockets ---- */
int dx_net_nosig(int fd) { return mark(nosigpipe, fd); }


/* Linux TCP state -> Darwin TCPS_ */
static u8 tcps(u8 l) { static const u8 m[12] = { 0, 4, 2, 3, 6, 9, 10, 0, 5, 8, 1, 7 }; return l < 12 ? m[l] : 0; }

/* the socket's state for EVFILT_SOCK (kevent.c): bits 1 connected, 2 disconnected, 4 read closed, 8 write closed; *err a Darwin errno */
int dx_net_sock_state(int fd, int *err)
{
    *err = 0;
    if (fd < 0 || fd >= NFD) return 0;
    struct { int fd; short events, revents; } p = { fd, 0x4 | 0x2000 /* POLLOUT|POLLRDHUP */, 0 };
    struct l_timespec z = { 0, 0 };
    lsys5(L_ppoll, &p, 1, &z, 0, 8);
    if ((p.revents & 0x8 /* POLLERR */) && !sockerr[fd]) {
        int e = 0; u32 l = 4;
        if (lsys5(L_getsockopt, fd, 1, 4 /* SO_ERROR */, &e, &l) >= 0 && e) sockerr[fd] = dx_errno(-e);
    }
    *err = sockerr[fd];
    u8 ti[104]; u32 tl = sizeof ti; int st = 0; memset(ti, 0, sizeof ti);
    if (lsys5(L_getsockopt, fd, 6, 11 /* TCP_INFO */, ti, &tl) >= 0 && tl >= 1) {
        u8 s = ti[0];
        if (s == 1 || s == 8 || s == 4 || s == 5 || s == 11 || s == 9) st |= 1;
        if (s == 7 && mark(connecting, fd)) st |= 2 | 4 | 8;
        if (s == 6) st |= 2 | 4 | 8;
        if (s == 8 || s == 9 || s == 11) st |= 4;
        if (s == 4 || s == 5 || s == 9 || s == 11) st |= 8;
        if (p.revents & 0x2000) st |= 4;
    } else {
        u8 sa[128]; u32 sl = sizeof sa;
        if (lsys3(L_getpeername, fd, sa, &sl) >= 0) st |= 1;
    }
    return st;
}

/* Darwin struct msghdr (48 bytes) <-> Linux (56 bytes); control messages: SCM_RIGHTS is translated, others are dropped */
struct d_msghdr { void *name; u32 namelen; u32 pad0; void *iov; i32 iovlen; u32 pad1; void *control; u32 controllen; i32 flags; };
struct l_msghdr { void *name; i32 namelen; u32 pad0; void *iov; u64 iovlen; void *control; u64 controllen; i32 flags; u32 pad1; };

static u32 cmsg_in(const u8 *d, u32 dlen, u8 *l, u32 lmax)
{
    u32 o = 0, lo = 0;
    while (o + 12 <= dlen) {
        u32 len = *(const u32 *)(d + o); i32 lvl = *(const i32 *)(d + o + 4), ty = *(const i32 *)(d + o + 8);
        if (len < 12 || o + len > dlen) break;
        if (lvl == 0xffff && ty == 1) { /* SCM_RIGHTS */
            u32 n = len - 12, need = (16 + n + 7) & ~7u;
            if (lo + need > lmax) break;
            *(u64 *)(l + lo) = 16 + n; *(i32 *)(l + lo + 8) = 1; *(i32 *)(l + lo + 12) = 1;
            memcpy(l + lo + 16, d + o + 12, n); lo += need;
        }
        o += (len + 3) & ~3u;
    }
    return lo;
}
static u32 cmsg_out(const u8 *l, u32 llen, u8 *d, u32 dmax, int *trunc)
{
    u32 o = 0, dout = 0;
    while (o + 16 <= llen) {
        u64 len = *(const u64 *)(l + o); i32 lvl = *(const i32 *)(l + o + 8), ty = *(const i32 *)(l + o + 12);
        if (len < 16 || o + len > llen) break;
        if (lvl == 1 && ty == 1) {
            u32 n = (u32)len - 16, need = (12 + n + 3) & ~3u;
            if (dout + need > dmax) { /* 10.INIX-833, as XNU: the header with its full cmsg_len and the descriptors that fit; the
                                        * others stay open in the process (Mac runs 43611277673, 43611764136) */
                *trunc = 1;
                if (dout + 12 <= dmax) {
                    u32 k = (dmax - dout - 12) / 4 * 4; if (k > n) k = n;
                    *(u32 *)(d + dout) = 12 + n; *(i32 *)(d + dout + 4) = 0xffff; *(i32 *)(d + dout + 8) = 1;
                    memcpy(d + dout + 12, l + o + 16, k); dout += 12 + k;
                }
                break;
            }
            *(u32 *)(d + dout) = 12 + n; *(i32 *)(d + dout + 4) = 0xffff; *(i32 *)(d + dout + 8) = 1;
            memcpy(d + dout + 12, l + o + 16, n); dout += need;
        }
        o += (u32)((len + 7) & ~7ul);
    }
    return dout;
}

static long do_sendmsg(int fd, struct d_msghdr *dm, int flags)
{
    struct l_msghdr lm; u8 sa[128]; u8 ctl[512];
    memset(&lm, 0, sizeof lm);
    if (dm->name && dm->namelen) { long n = sa_in(dm->name, dm->namelen, sa, sizeof sa); if (n < 0) return n; lm.name = sa; lm.namelen = (i32)n; }
    lm.iov = dm->iov; lm.iovlen = (u64)dm->iovlen;
    if (dm->control && dm->controllen) { u32 n = cmsg_in(dm->control, dm->controllen, ctl, sizeof ctl); if (n) { lm.control = ctl; lm.controllen = n; } }
    return R(wsys3(L_sendmsg, fd, &lm, msgflags(flags) | 0x4000 /* MSG_NOSIGNAL */));
}

static long do_recvmsg(int fd, struct d_msghdr *dm, int flags, int cloexec)
{
    struct l_msghdr lm; u8 sa[128]; u8 ctl[512];
    memset(&lm, 0, sizeof lm);
    if (dm->name) { lm.name = sa; lm.namelen = sizeof sa; }
    lm.iov = dm->iov; lm.iovlen = (u64)dm->iovlen;
    if (dm->control && dm->controllen) { lm.control = ctl; lm.controllen = sizeof ctl; }
    long r = wsys3(L_recvmsg, fd, &lm, msgflags(flags) | (cloexec ? 0x40000000 /* MSG_CMSG_CLOEXEC */ : 0));
    if (r < 0) return -dx_errno(r);
    if (dm->name) { u32 len = dm->namelen; sa_out(sa, (u32)lm.namelen, dm->name, &len); dm->namelen = len; }
    int trunc = 0;
    if (dm->control && dm->controllen) dm->controllen = cmsg_out(ctl, (u32)lm.controllen, dm->control, dm->controllen, &trunc);
    else dm->controllen = 0;
    dm->flags = msgflags_back(lm.flags) | (trunc ? 0x20 : 0);
    return r;
}

/* ---- 10.INIX-757: loopback without DXRUN_NET ----
 * Test programs listen and connect on 127.0.0.1 (tokio, hyper, std::net); that is the host's loopback, not a network. Without DXRUN_NET an
 * Internet socket is served by the code below as with it, except that it can only reach a loopback address: a connect or a send to any
 * other is ENETUNREACH, as a Mac with no network answers. A bind to any address is allowed (it reaches nothing). NECP keeps its old
 * answers.
 * 10.INIX-784: local (AF_UNIX) sockets are served too (local IPC servers, test listeners in the temp dir), except an address under
 * /var/run: the system daemons listen there (syslog, usbmuxd, mDNSResponder), none of them runs here, and their clients keep the old
 * ENOSYS they are checked against; so does a simulator's syslog socket (launchd_sim's .../syslogsock). A socketpair (connected, both
 * ends unnamed) also keeps its old answers: lldb and debugserver talk over one (bsd.c ux_call, 10.INIX-705). */
static int sock_domain(long fd)
{
    int dom = 0; u32 len = 4;
    return lsys5(L_getsockopt, fd, 1 /* SOL_SOCKET */, 39 /* SO_DOMAIN */, &dom, &len) == 0 ? dom : -1;
}
static int daemon_path(const u8 *d, u32 len)
{
    if (!d || len < 3 || d[1] != 1) return 0;
    char p[105] = {0}; u32 n = len - 2; if (n > 104) n = 104;
    for (u32 i = 0; i < n && d[2 + i]; i++) p[i] = (char)d[2 + i];
    size_t l = strlen(p);
    return !strncmp(p, "/var/run/", 9) || !strncmp(p, "/private/var/run/", 17) || (l >= 11 && !strcmp(p + l - 11, "/syslogsock"));
}
/* a connected local socket whose two ends have no name: made by socketpair (bsd.c serves its send and receive, 10.INIX-750) */
int dx_pair_fd(long fd)
{
    u8 sa[128]; u32 sl = sizeof sa;
    if (lsys3(L_getpeername, fd, sa, &sl) < 0 || sl > 2) return 0;
    sl = sizeof sa;
    return lsys3(L_getsockname, fd, sa, &sl) == 0 && sl <= 2;
}
/* 10.INIX-833: sendmsg and recvmsg on a connected socketpair, also without DXRUN_NET. Node's IPC channel (child_process.fork, libuv
 * ipc pipes) reads every message with recvmsg and passes handles as SCM_RIGHTS. As on a Mac, a received descriptor has no
 * close-on-exec flag */
long dx_pair_msg(int n, u64 *a)
{
    if (!a[1]) return -14; /* EFAULT */
    if (n == DS_sendmsg || n == DS_sendmsg_nocancel) {
        if (((struct d_msghdr *)a[1])->name && ((struct d_msghdr *)a[1])->namelen) return -56; /* EISCONN: an address on a connected socket */
        return do_sendmsg((int)a[0], (struct d_msghdr *)a[1], (int)a[2]);
    }
    return do_recvmsg((int)a[0], (struct d_msghdr *)a[1], (int)a[2], 0);
}
/* mo-4zvmmv: an open file for another dxrun process (mach.c dx_fileport_makefd): SCM_RIGHTS passes the open file itself, so a socket works and the file offset is shared,
 * as with xnu's fileglob. The process that wants the file makes a datagram socket under an abstract name nobody can guess and sends the name with a secret through
 * Mach; the file's owner answers there. Any process of the machine can send to an abstract name it finds in /proc/net/unix, so only a message with the secret counts.
 * key: 4 words of the name, 4 words of the secret. The name fills sun_path, because qemu-user adds a byte to a shorter one that does not end in 0. */
#define FDBOX_SA 110   /* sizeof(struct sockaddr_un) */
static void fdbox_addr(const u32 *key, u8 *sa)
{
    char t[64]; int n = dx_snprintf(t, sizeof t, "dxrun-file-%08x%08x%08x%08x", key[0], key[1], key[2], key[3]);
    memset(sa, '.', FDBOX_SA); sa[0] = 1 /* AF_UNIX */; sa[1] = 0; sa[2] = 0 /* abstract */;
    memcpy(sa + 3, t, (size_t)n);
}
/* a socket out of the program's descriptor numbers */
static int fdbox_socket(void)
{
    long s = lsys3(L_socket, 1, 2 | 0x80000 /* SOCK_DGRAM | SOCK_CLOEXEC */, 0);
    if (s < 0) return -1;
    long h = lsys3(L_fcntl, s, 1030 /* F_DUPFD_CLOEXEC */, 900);
    lsys1(L_close, s);
    return h < 0 ? -1 : (int)h;
}
/* the owner's socket is made with its first fileport, in the program's own thread: the server thread that uses it never takes a low number for a moment */
static int fdbox_out = -1;
void dx_fdbox_ready(void) { if (fdbox_out < 0) fdbox_out = fdbox_socket(); }

int dx_fdbox_send(const u32 *key, int fd)
{
    u8 sa[FDBOX_SA]; fdbox_addr(key, sa);
    u64 ctl[3] = { 20, 1 | 1ul << 32 /* SOL_SOCKET, SCM_RIGHTS */, (u32)fd };
    struct { const void *p; u64 n; } iov = { key + 4, 16 };
    struct l_msghdr m; memset(&m, 0, sizeof m);
    m.name = sa; m.namelen = sizeof sa; m.iov = &iov; m.iovlen = 1; m.control = ctl; m.controllen = sizeof ctl;
    long r = lsys3(L_sendmsg, fdbox_out, &m, 0x4040 /* MSG_NOSIGNAL | MSG_DONTWAIT */);
    return r == 16 ? 0 : -1;
}

int dx_fdbox_open(u32 *key)
{
    if (lsys3(L_getrandom, key, 32, 0) != 32) return -1; /* the host's bytes also under DXRUN_SEED: another run's are no secret */
    int s = fdbox_socket();
    if (s < 0) return -1;
    u8 sa[FDBOX_SA]; fdbox_addr(key, sa);
    if (lsys3(L_bind, s, sa, sizeof sa) < 0) { lsys1(L_close, s); return -1; }
    return s;
}

/* the file that dx_fdbox_send put into the socket, with close-on-exec as fileport_makefd gives it, or a negative Darwin errno; the socket goes */
long dx_fdbox_take(int box, const u32 *key)
{
    long fd = -22; /* EINVAL */
    for (;;) {
        u32 w[8]; u64 ctl[3]; struct { void *p; u64 n; } iov = { w, sizeof w };
        struct l_msghdr m; memset(&m, 0, sizeof m); memset(ctl, 0, sizeof ctl);
        m.iov = &iov; m.iovlen = 1; m.control = ctl; m.controllen = sizeof ctl;
        long r = lsys3(L_recvmsg, box, &m, 0x40000040 /* MSG_CMSG_CLOEXEC | MSG_DONTWAIT */);
        if (r == -4 /* EINTR */) continue;
        if (r < 0) break;
        int got = -1;
        u64 nfds = (m.controllen >= 20 && ctl[0] >= 20 && ctl[0] <= m.controllen && ctl[1] == (1 | 1ul << 32)) ? (ctl[0] - 16) / 4 : 0;
        const int *fds = (const int *)(ctl + 2);
        if (nfds) got = fds[0];
        if (r == 16 && !memcmp(w, key + 4, 16)) {
            for (u64 i = 1; i < nfds; i++) if (fds[i] >= 0) lsys1(L_close, fds[i]);
            fd = got < 0 ? -24 /* EMFILE: the process has no number left for it */ : got;
            break;
        }
        for (u64 i = 0; i < nfds; i++) if (fds[i] >= 0) lsys1(L_close, fds[i]);
    }
    lsys1(L_close, box);
    return fd;
}

/* mo-4zvmmv: getsockname and getpeername on a connected socketpair, also without DXRUN_NET: xnu's sun_noname for both ends. Network.framework
 * asks for both names before it takes a connected socket (nw_connection_create_with_connected_socket), and visionOS's apps reach the render
 * server over one end of a socketpair that it wraps */
long dx_pair_name(int n, u64 *a)
{
    u8 sa[128]; u32 sl = sizeof sa;
    if (!a[1] || !a[2]) return -14; /* EFAULT */
    long r = lsys3(n == DS_getsockname ? L_getsockname : L_getpeername, a[0], sa, &sl);
    if (r < 0) return -dx_errno(r);
    sa_out(sa, sl, (u8 *)a[1], (u32 *)a[2]);
    return 0;
}
/* a Darwin sockaddr that stays on this host: 127/8, 0.0.0.0, ::1, ::, ::ffff:127/104 */
static int loopback(const u8 *d, u32 len)
{
    if (!d || len < 2) return 1;
    if (d[1] == 2 && len >= 8) return d[4] == 127 || !(d[4] | d[5] | d[6] | d[7]);
    if (d[1] == D_AF_INET6 && len >= 24) {
        const u8 *x = d + 8; int z = 1;
        for (int i = 0; i < 10; i++) if (x[i]) z = 0;
        if (z && x[10] == 0xff && x[11] == 0xff) return x[12] == 127 || !(x[12] | x[13] | x[14] | x[15]);
        if (!z || x[10] || x[11] || x[12] || x[13] || x[14]) return 0;
        return x[15] <= 1;
    }
    return 0;
}
/* 1: serve the call below; 0: not an Internet socket call, the old path answers; -1: refused, *rv set */
static int loopback_gate(int n, u64 *a, long *rv)
{
    switch (n) {
    case DS_socket: return (int)a[0] == 2 || (int)a[0] == D_AF_INET6;
    case DS_connect: case DS_connect_nocancel: case DS_bind: case DS_listen: case DS_accept: case DS_accept_nocancel:
    case DS_getsockname: case DS_getpeername: case DS_sendto: case DS_sendto_nocancel: case DS_recvfrom: case DS_recvfrom_nocancel:
    case DS_sendmsg: case DS_sendmsg_nocancel: case DS_recvmsg: case DS_recvmsg_nocancel: case DS_shutdown: case DS_setsockopt:
    case DS_getsockopt: case DS_connectx: case DS_disconnectx: break;
    default: return 0;
    }
    int dom = sock_domain((long)a[0]);
    if (dom == 1 && dx_pair_fd((long)a[0])) return 0;
    if (dom != 1 && dom != 2 && dom != L_AF_INET6) return 0;
    const u8 *to = NULL; u32 tl = 0;
    if (n == DS_connect || n == DS_connect_nocancel || n == DS_bind) { to = (const u8 *)a[1]; tl = (u32)a[2]; }
    else if (n == DS_sendto || n == DS_sendto_nocancel) { to = (const u8 *)a[4]; tl = (u32)a[5]; }
    else if ((n == DS_sendmsg || n == DS_sendmsg_nocancel) && a[1]) { const struct d_msghdr *m = (const struct d_msghdr *)a[1]; to = m->name; tl = m->namelen; }
    else if (n == DS_connectx && a[1]) { to = *(u8 **)((u8 *)a[1] + 24); tl = *(u32 *)((u8 *)a[1] + 32); }
    if (dom == 1) {
        if (to && tl && daemon_path(to, tl)) { DX_TRACE(1, "    no DXRUN_NET: a daemon's local socket keeps the old answer\n"); return 0; }
        return 1;
    }
    if (n == DS_bind) return 1;
    if (to && tl && !loopback(to, tl)) { DX_TRACE(1, "    no DXRUN_NET: family %d to a non-loopback address refused\n", to[1]); *rv = -51; /* ENETUNREACH */ return -1; }
    return 1;
}

/* 10.INIX-784: SOL_LOCAL (0) options of a local socket, from Linux's SO_PEERCRED (XNU bsd/sys/un.h, bsd/sys/ucred.h):
 * LOCAL_PEERCRED (1) struct xucred {u32 cr_version 0; uid_t cr_uid; short cr_ngroups; gid_t cr_groups[16]}, LOCAL_PEERPID (2),
 * LOCAL_PEEREPID (3) pid_t, LOCAL_PEERTOKEN (6) audit_token_t {auid, euid, egid, ruid, rgid, pid, asid, pidversion} */
static long local_opt(int fd, int nm, u8 *v, u32 *lenp)
{
    struct { i32 pid; u32 uid, gid; } c; u32 cl = sizeof c;
    if (nm != 1 && nm != 2 && nm != 3 && nm != 6) return -42; /* ENOPROTOOPT */
    long r = lsys5(L_getsockopt, fd, 1, 17 /* SO_PEERCRED */, &c, &cl);
    if (r < 0) return -dx_errno(r);
    if (c.pid == 0) return -57; /* ENOTCONN: no peer */
    if (dx.as_root && c.uid == (u32)lsys0(L_getuid)) c.uid = 0, c.gid = 0; /* this program answers uid 0: so does its own peer */
    u8 o[76]; u32 n; memset(o, 0, sizeof o);
    if (nm == 1) { *(u32 *)(o + 4) = c.uid; *(i16 *)(o + 8) = 1; *(u32 *)(o + 12) = c.gid; n = 76; }
    else if (nm == 6) { u32 *t = (u32 *)o; t[0] = c.uid; t[1] = c.uid; t[2] = c.gid; t[3] = c.uid; t[4] = c.gid; t[5] = (u32)c.pid; n = 32; }
    else { *(i32 *)o = c.pid; n = 4; }
    if (!lenp) return -14; /* EFAULT */
    if (*lenp < n) n = *lenp; /* XNU's sooptcopyout: as much as fits */
    if (v) memcpy(v, o, n);
    *lenp = n;
    return 0;
}

/* ---- 10.INIX-932: routing sockets ----
 * libnetwork opens two routing sockets, socket(AF_ROUTE, SOCK_RAW, ...), before it reports a path (NWPathMonitor, an NWConnection's
 * path). Darwin's AF_ROUTE is 17, which is AF_PACKET on Linux, so the host refused the call with EPERM and the path updates never ran.
 * Each socket writes one RTM_GET_SILENT message (the default route: destination 0.0.0.0 or ::, and the interface, RTA_IFP), reads the
 * reply that XNU sends back on the same socket (bsd/net/rtsock.c route_output), and closes. The socket is one end of a local datagram
 * socketpair (nothing else is ever sent to it, as no route or interface changes here); the other end stays in dxrun, and a write of an
 * RTM_GET or RTM_GET_SILENT is answered on it with a reply that names the same single interface as NECP does ("en0", index NECP_IFINDEX,
 * net.c above): the route exists and goes through that interface. Any other message type is taken and dropped. Without DXRUN_NET the host refused
 * the call with EPERM, with it with EAFNOSUPPORT. */
#define D_AF_ROUTE 17
int dx_net_has_route;             /* 14.806 Pass 11: fast guard in bsd.c so DS_write skips dx_net when no routing socket exists */
static int routepeer[NFD];        /* the dxrun end of a routing socket's socketpair (a high fd, out of the guest's reach) */
static long route_socket(int ty)
{
    if ((ty & 0xff) != 3 /* SOCK_RAW */) return -41; /* EPROTOTYPE, as XNU's raw domain does for another socket type */
    int sv[2];
    long r = lsys4(L_socketpair, 1 /* AF_UNIX */, 2 | 0x80000 /* SOCK_DGRAM | SOCK_CLOEXEC */, 0, sv);
    if (r < 0) return -dx_errno(r);
    if (sv[0] < 0 || sv[0] >= NFD) { lsys1(L_close, sv[0]); lsys1(L_close, sv[1]); return -24; /* EMFILE */ }
    int hi = (int)lsys3(L_fcntl, sv[1], 1030 /* F_DUPFD_CLOEXEC */, 900); /* as kevent.c high_fd: not in the low range the guest may close or reuse */
    if (hi >= 0) { lsys1(L_close, sv[1]); sv[1] = hi; }
    routepeer[sv[0]] = sv[1];
    setmark(routefd, sv[0], 1);
    __atomic_store_n(&dx_net_has_route, 1, __ATOMIC_RELEASE);
    DX_TRACE(1, "    routing socket -> fd %d\n", sv[0]);
    return sv[0];
}
static void route_close(int fd)
{
    if (mark(routefd, fd) && routepeer[fd]) { lsys1(L_close, routepeer[fd]); routepeer[fd] = 0; }
}
/* the reply to a routing message (netif.c: the Mac's bytes for the default route, 10.INIX-943) */
static long route_write(int fd, const u8 *m, u64 len)
{
    DX_TRACE(1, "    routing message of %lu bytes\n", len);
    u8 out[512];
    u32 off = len <= 0xffff ? dx_if_route_reply(m, (u32)len, out, sizeof out) : 0;
    if (!off) return (long)len; /* not an RTM_GET or RTM_GET_SILENT: taken and dropped */
    long w = lsys6(L_sendto, routepeer[fd], out, off, 0x40 /* MSG_DONTWAIT: a full queue drops the reply, as XNU does with ENOBUFS */, 0, 0);
    DX_TRACE(1, "    routing reply of %u bytes -> %ld\n", off, w);
    return (long)len;
}

/* 10.INIX-943: sysctl NET_RT_IFLIST (mib CTL_NET 4, PF_ROUTE 17, 0, address family, NET_RT_IFLIST 3, interface index): the interface list of netif.c.
 * With no buffer only the size is returned; a buffer that is too small gets what fits and ENOMEM, as XNU's sysctl does. */
long dx_net_iflist(const int *mib, u32 n, u64 oldp, u64 *oldlenp)
{
    if (n != 6 || mib[0] != 4 || mib[1] != D_AF_ROUTE || mib[2] != 0 || mib[4] != 3) return -2000; /* not this call */
    static u8 buf[4096];
    u32 len = dx_if_list(buf, sizeof buf, (u32)mib[3], (u32)mib[5]);
    DX_TRACE(1, "    NET_RT_IFLIST af %d index %d: %u bytes\n", mib[3], mib[5], len);
    if (!oldp) { if (oldlenp) *oldlenp = len; return 0; }
    if (!oldlenp) return -14; /* EFAULT */
    u32 c = *oldlenp < len ? (u32)*oldlenp : len;
    memcpy((void *)oldp, buf, c);
    *oldlenp = c;
    return c < len ? -12 /* ENOMEM */ : 0;
}

/* returns 1 and sets *rv when the call is a network call this layer serves */
int dx_net(int n, u64 *a, u64 *ret1, long *rv)
{
    (void)ret1;
    if (n == DS_socket && (int)a[0] == D_AF_ROUTE) { *rv = route_socket((int)a[1]); return 1; } /* 10.INIX-932: with or without DXRUN_NET */
    if ((n == DS_write || n == DS_write_nocancel) && mark(routefd, (int)a[0])) { *rv = route_write((int)a[0], (const u8 *)a[1], a[2]); return 1; } /* 10.INIX-932 */
    if (n == DS_ioctl && (a[1] >> 16) == 0xc020 && (a[1] >> 8 & 0xff) == 0x69 && a[2]) { /* 10.INIX-943: _IOWR('i', n, struct ifreq) on an Internet socket */
        int dom = sock_domain((long)a[0]);
        if (dom == 2 || dom == L_AF_INET6) {
            char nm[17]; memcpy(nm, (const u8 *)a[2], 16); nm[16] = 0; /* ifr_name need not end with a zero byte: the trace prints a copy */
            long r = dx_if_ioctl(a[1], (u8 *)a[2]);
            if (r != -1000) { DX_TRACE(1, "    ifreq ioctl 0x%lx on \"%s\" -> %ld\n", a[1], nm, r); *rv = r; return 1; }
        }
    }
    if (!dx.net) { int g = loopback_gate(n, a, rv); if (g <= 0) return g < 0; }
    switch (n) {
    case DS_socket: {
        int dom = (int)a[0], ty = (int)a[1], pr = (int)a[2];
        if (dom == D_AF_INET6) dom = L_AF_INET6;
        else if (dom != 1 && dom != 2) { DX_TRACE(1, "    socket domain %d refused\n", dom); *rv = -47; return 1; }
        long fd = lsys3(L_socket, dom, ty, pr);
        *rv = R(fd);
        return 1;
    }
    case DS_connect: case DS_connect_nocancel: {
        if (a[1] && a[2] > 2 && ((const u8 *)a[1])[1] == 1 && !strcmp((const char *)a[1] + 2, "/var/run/syslog")) return 0; /* bsd.c's syslog trace */
        u8 sa[128]; long l = sa_in((u8 *)a[1], (u32)a[2], sa, sizeof sa);
        if (l < 0) { *rv = l; return 1; }
        if (sa[0] == 2 || sa[0] == L_AF_INET6) DX_TRACE(1, "    connect inet family %d port %u\n", sa[0], (u32)(sa[2] << 8 | sa[3]));
        setmark(connecting, (int)a[0], 1);
        *rv = R(wsys3(L_connect, a[0], sa, l)); return 1;
    }
    case DS_connectx: {
        /* connectx(fd, sa_endpoints_t *, associd, flags, iov, iovcnt, size_t *len, connid_t *): {u32 srcif; sockaddr *src; u32 srclen; sockaddr *dst; u32 dstlen} */
        u8 *ep = (u8 *)a[1]; u8 sa[128];
        if (!ep) { *rv = -22; return 1; }
        u8 *src = *(u8 **)(ep + 8), *dst = *(u8 **)(ep + 24); u32 srclen = *(u32 *)(ep + 16), dstlen = *(u32 *)(ep + 32);
        if (src && srclen) { long l = sa_in(src, srclen, sa, sizeof sa); if (l < 0) { *rv = l; return 1; } long b = lsys3(L_bind, a[0], sa, l); if (b < 0) { *rv = -dx_errno(b); return 1; } }
        long l = sa_in(dst, dstlen, sa, sizeof sa);
        if (l < 0) { *rv = l; return 1; }
        DX_TRACE(1, "    connectx family %d port %u\n", sa[0], (u32)(sa[2] << 8 | sa[3]));
        setmark(connecting, (int)a[0], 1);
        long c = wsys3(L_connect, a[0], sa, l);
        u64 *lenp = (u64 *)a[6];
        if (lenp) *lenp = 0;  /* no data sent with the connect: the caller writes it */
        if (a[7]) *(u32 *)a[7] = 1;
        *rv = R(c); return 1;
    }
    case DS_disconnectx: *rv = R(lsys2(L_shutdown, a[0], 2)); return 1;
    case DS_bind: {
        u8 sa[128]; long l = sa_in((u8 *)a[1], (u32)a[2], sa, sizeof sa);
        if (l < 0) { *rv = l; return 1; }
        *rv = R(lsys3(L_bind, a[0], sa, l)); return 1;
    }
    case DS_listen: *rv = R(lsys2(L_listen, a[0], a[1])); return 1;
    case DS_accept: case DS_accept_nocancel: {
        u8 sa[128]; u32 sl = sizeof sa;
        /* 10.INIX-757: a BSD accept gives a socket with the listener's O_NONBLOCK; Linux's does not. mio sets only FD_CLOEXEC on an
         * accepted socket, so its first speculative read blocked the tokio driver for good */
        long fl = lsys3(L_fcntl, a[0], 3 /* F_GETFL */, 0);
        long r = wsys4(L_accept4, a[0], sa, &sl, fl >= 0 && (fl & L_O_NONBLOCK) ? L_O_NONBLOCK /* SOCK_NONBLOCK */ : 0);
        if (r < 0) { *rv = -dx_errno(r); return 1; }
        if (a[1] && a[2]) sa_out(sa, sl, (u8 *)a[1], (u32 *)a[2]);
        *rv = r; return 1;
    }
    case DS_getsockname: case DS_getpeername: {
        u8 sa[128]; u32 sl = sizeof sa;
        long r = lsys3(n == DS_getsockname ? L_getsockname : L_getpeername, a[0], sa, &sl);
        if (r < 0) { *rv = -dx_errno(r); return 1; }
        if (a[1] && a[2]) sa_out(sa, sl, (u8 *)a[1], (u32 *)a[2]);
        *rv = 0; return 1;
    }
    case DS_sendto: case DS_sendto_nocancel: {
        extern int dx_syslog_fd(int fd);
        if (dx_syslog_fd((int)a[0])) return 0;
        u8 sa[128]; long l = 0;
        if (a[4] && a[5]) { l = sa_in((u8 *)a[4], (u32)a[5], sa, sizeof sa); if (l < 0) { *rv = l; return 1; } }
        *rv = R(wsys6(L_sendto, a[0], a[1], a[2], msgflags((int)a[3]) | 0x4000, l ? sa : NULL, l)); return 1;
    }
    case DS_recvfrom: case DS_recvfrom_nocancel: {
        u8 sa[128]; u32 sl = sizeof sa;
        long r = wsys6(L_recvfrom, a[0], a[1], a[2], msgflags((int)a[3]), a[4] ? sa : NULL, a[4] ? &sl : NULL);
        if (r < 0) { *rv = -dx_errno(r); return 1; }
        if (a[4] && a[5]) sa_out(sa, sl, (u8 *)a[4], (u32 *)a[5]);
        *rv = r; return 1;
    }
    case DS_sendmsg: case DS_sendmsg_nocancel: *rv = do_sendmsg((int)a[0], (struct d_msghdr *)a[1], (int)a[2]); return 1;
    case DS_recvmsg: case DS_recvmsg_nocancel: *rv = do_recvmsg((int)a[0], (struct d_msghdr *)a[1], (int)a[2], 1); return 1;
    case DS_shutdown: *rv = R(lsys2(L_shutdown, a[0], a[1])); return 1;
    case DS_setsockopt: {
        int lvl = (int)a[1], nm = (int)a[2];
        if (lvl == 0xffff && nm == 0x1022) { setmark(nosigpipe, (int)a[0], a[3] && a[4] >= 4 && *(int *)a[3]); *rv = 0; return 1; }
        int k = sockopt(&lvl, &nm);
        if (k) { DX_TRACE(1, "    setsockopt level 0x%lx name 0x%lx ignored\n", a[1], a[2]); *rv = 0; return 1; }
        *rv = R(lsys5(L_setsockopt, a[0], lvl, nm, a[3], a[4])); return 1;
    }
    case DS_getsockopt: {
        int lvl = (int)a[1], nm = (int)a[2]; u32 *lenp = (u32 *)a[4];
        if (lvl == 0xffff && (nm == 0x1020 || nm == 0x1024)) { /* SO_NREAD, SO_NWRITE */
            int v = 0; lsys3(L_ioctl, a[0], nm == 0x1020 ? 0x541b : 0x5411 /* FIONREAD, TIOCOUTQ */, &v);
            if (a[3] && lenp && *lenp >= 4) { *(int *)a[3] = v; *lenp = 4; }
            *rv = 0; return 1;
        }
        if (lvl == 0xffff && nm == 0x1022) { if (a[3] && lenp && *lenp >= 4) { *(int *)a[3] = mark(nosigpipe, (int)a[0]); *lenp = 4; } *rv = 0; return 1; }
        int fd = (int)a[0];
        if (lvl == 0 && sock_domain(fd) == 1) { *rv = local_opt(fd, nm, (u8 *)a[3], lenp); return 1; }
        if (lvl == 0xffff && nm == 0x1007 && fd >= 0 && fd < NFD && sockerr[fd]) {
            if (a[3] && lenp && *lenp >= 4) { *(int *)a[3] = sockerr[fd]; *lenp = 4; }
            sockerr[fd] = 0; *rv = 0; return 1;
        }
        if (lvl == 6 && nm == 0x106) { /* TCP_CONNECTION_INFO, from the host's TCP_INFO */
            u8 ti[104]; u32 tl = sizeof ti; memset(ti, 0, sizeof ti);
            long r = lsys5(L_getsockopt, fd, 6, 11, ti, &tl);
            if (r < 0) { *rv = -dx_errno(r); return 1; }
            u8 o[112]; memset(o, 0, sizeof o);
            o[0] = tcps(ti[0]); o[1] = ti[6] & 0xf; o[2] = ti[6] >> 4;
            u32 opt = 0; if (ti[5] & 1) opt |= 1; if (ti[5] & 2) opt |= 2; if (ti[5] & 4) opt |= 4; if (ti[5] & 8) opt |= 8;
            u32 *w = (u32 *)(o + 4), *l32 = (u32 *)ti;
            w[0] = opt; w[2] = l32[2] / 1000; w[3] = l32[4]; w[4] = l32[19]; w[5] = l32[20] * l32[4];
            w[9] = l32[17] / 1000; w[10] = l32[17] / 1000; w[11] = l32[18] / 1000;
            u32 n = lenp && *lenp < sizeof o ? *lenp : (u32)sizeof o;
            if (a[3]) memcpy((void *)a[3], o, n);
            if (lenp) *lenp = n;
            *rv = 0; return 1;
        }
        int k = sockopt(&lvl, &nm);
        if (k) { DX_TRACE(1, "    getsockopt level 0x%lx name 0x%lx unsupported\n", a[1], a[2]); *rv = -42; return 1; }
        u32 l = lenp ? *lenp : 0;
        long r = lsys5(L_getsockopt, a[0], lvl, nm, a[3], &l);
        if (r < 0) { *rv = -dx_errno(r); return 1; }
        if (lvl == 1 && nm == 4 && a[3] && l >= 4) { int e = *(int *)a[3]; if (e) *(int *)a[3] = dx_errno(-e); } /* SO_ERROR holds a Linux errno */
        if (lvl == 1 && nm == 3 && a[3] && l >= 4) { } /* SO_TYPE: same numbers */
        if (lenp) *lenp = l;
        *rv = 0; return 1;
    }
    }
    return 0;
}
