/* 10.INIX-943: the interface state that a Darwin process reads from the kernel, as bytes: one synthetic, stable set of interfaces whose
 * wired Ethernet interface "en0" (index 6, MTU 1500, flags 0x8863) stands for the host's network, as NECP's "en0" does (net.c).
 *
 * Network.framework (NWPathMonitor, an NWConnection's path) reads three things, in this order (Mac oracle 10.INIX-947, run 46046920312,
 * docs/research/artifacts/inix-947/):
 *  1. a routing socket: an RTM_GET_SILENT message for the default route, and the reply (dx_if_route_reply);
 *  2. sysctl NET_RT_IFLIST (mib CTL_NET, PF_ROUTE, 0, 0, NET_RT_IFLIST, 0): RTM_IFINFO and RTM_NEWADDR messages of every interface (dx_if_list);
 *  3. eight SIOCGIF* ioctls on "en0" through an AF_INET datagram socket (dx_if_ioctl).
 *
 * Written from the public XNU headers (bsd/net/route.h, bsd/net/if.h, bsd/net/if_var.h, bsd/net/if_dl.h, bsd/sys/sockio.h) as interface
 * documentation, and checked against the bytes in the Mac artefact (black box: no Apple binary was read). The structure layouts are the
 * ones the Mac wrote: rt_msghdr is 92 bytes, if_msghdr 16 + 96 (struct if_data) bytes, ifa_msghdr 20 bytes; a socket address is rounded up to
 * 4 bytes. The addresses are the Mac VM's (192.168.64.0/24, the MAC address of en0) so that the answers equal the Mac's bytes; the
 * counters are zero and the random IPv6 addresses of the Mac are replaced by fixed ones. The Mac's utun99 (a VPN) is not served.
 *
 * The functions only fill bytes; they make no system call, so the host test scripts/darwinuser/netif943_test.sh builds this file as it is
 * (-DDX_NETIF_HOST). */
#ifdef DX_NETIF_HOST
#include <stddef.h>
#include <string.h>
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef unsigned long u64;
#else
#include "dx.h"
#endif
#include "netif.h"

#define RTM_GET 4
#define RTM_GET_SILENT 0x11
#define RTM_NEWADDR 0x0c
#define RTM_IFINFO 0x0e
#define RTM_VERSION 5
#define RTM_HDRLEN 92
#define RTA_DST 0x1
#define RTA_GATEWAY 0x2
#define RTA_NETMASK 0x4
#define RTA_IFP 0x10
#define RTA_IFA 0x20
#define RTA_BRD 0x80
#define D_AF_INET 2
#define D_AF_INET6 30
#define D_AF_LINK 18

/* ifam_flags; brdk: 0 no RTA_BRD, 1 an empty one (a zero-length sockaddr, 4 bytes), 2 the broadcast address (fam 2: brd; fam 30: a copy of a) */
struct nif_addr { u8 fam; u8 plen; u16 flags; u8 brdk; u8 a[16]; u8 brd[4]; };
struct nif {
    const char *name; u16 index; u8 type; u8 alen; u8 hdrlen; u32 flags, mtu, hwassist; u8 mac[6];
    u8 functional;                    /* IFRTYPE_FUNCTIONAL_*: 0 unknown, 1 loopback, 2 wired */
    u8 naddr; struct nif_addr addr[3];
};
#define V4(a0, a1, a2, a3) { a0, a1, a2, a3 }
static const struct nif nifs[] = {
    { "lo0",   1, 0x18, 0, 4,  0x8049, 16384, 0x029000ff, { 0 }, 1, 3, {
        { D_AF_INET, 8, 1, 2, V4(127, 0, 0, 1), V4(127, 0, 0, 1) },
        { D_AF_INET6, 128, 1, 2, { [15] = 1 }, { 0 } },
        { D_AF_INET6, 64, 0x100, 1, { 0xfe, 0x80, 0, 1, [15] = 1 }, { 0 } } } },
    { "gif0",  2, 0x37, 0, 0,  0x8010, 1280, 0, { 0 }, 0, 0, { { 0 } } },
    { "stf0",  3, 0x39, 0, 0,  0,      1280, 0, { 0 }, 0, 0, { { 0 } } },
    { "anpi0", 4, 6, 6, 14,    0x8863, 1500, 0, { 0x0a, 0x0b, 0x30, 0xf4, 0x01, 0xd3 }, 2, 0, { { 0 } } },
    { "en1",   5, 6, 6, 14,    0x8863, 1500, 0, { 0x0a, 0x0b, 0x30, 0xf4, 0x01, 0xb3 }, 2, 0, { { 0 } } },
    { "en0",   DX_EN0_INDEX, 6, 6, 14, 0x8863, 1500, 0x00700066, { 0xae, 0x96, 0xbc, 0xb0, 0x16, 0xcf }, 2, 2, {
        { D_AF_INET6, 64, 0x100, 0, { 0xfe, 0x80, 0, DX_EN0_INDEX, 0, 0, 0, 0, 0xac, 0x96, 0xbc, 0xff, 0xfe, 0xb0, 0x16, 0xcf }, { 0 } },
        { D_AF_INET, 24, 0x101, 2, V4(192, 168, 64, 5), V4(192, 168, 64, 255) } } },
    { "utun0", 7,  1, 0, 0, 0x8051, 1380, 0, { 0 }, 0, 1, { { D_AF_INET6, 64, 0x100, 1, { 0xfe, 0x80, 0, 7,  [15] = 7 },  { 0 } } } },
    { "utun1", 8,  1, 0, 0, 0x8051, 1500, 0, { 0 }, 0, 1, { { D_AF_INET6, 64, 0x100, 1, { 0xfe, 0x80, 0, 8,  [15] = 8 },  { 0 } } } },
    { "utun2", 9,  1, 0, 0, 0x8051, 2000, 0, { 0 }, 0, 1, { { D_AF_INET6, 64, 0x100, 1, { 0xfe, 0x80, 0, 9,  [15] = 9 },  { 0 } } } },
    { "utun3", 10, 1, 0, 0, 0x8051, 1000, 0, { 0 }, 0, 1, { { D_AF_INET6, 64, 0x100, 1, { 0xfe, 0x80, 0, 10, [15] = 10 }, { 0 } } } },
};
#define NNIF ((u32)(sizeof nifs / sizeof nifs[0]))
static const struct nif *en0(void) { for (u32 i = 0; i < NNIF; i++) if (nifs[i].index == DX_EN0_INDEX) return &nifs[i]; return 0; }

static void put16(u8 *p, u32 v) { p[0] = (u8)v; p[1] = (u8)(v >> 8); }       /* host order of the guest: arm64, little endian */
static void put32(u8 *p, u32 v) { p[0] = (u8)v; p[1] = (u8)(v >> 8); p[2] = (u8)(v >> 16); p[3] = (u8)(v >> 24); }
static u32 round4(u32 n) { return n ? (n + 3u) & ~3u : 4u; }                  /* XNU's ROUNDUP: a zero length is 4 bytes */

/* the link-level address of an interface (sockaddr_dl, 20 bytes at most: 8 + name 3..6 + address 6 <= 20) */
static u32 put_sdl(u8 *d, const struct nif *n)
{
    u32 nl = (u32)strlen(n->name);
    memset(d, 0, 20);
    d[0] = 20; d[1] = D_AF_LINK; put16(d + 2, n->index); d[4] = n->type; d[5] = (u8)nl; d[6] = n->alen;
    memcpy(d + 8, n->name, nl); memcpy(d + 8 + nl, n->mac, n->alen);
    return 20;
}
static u32 put_in(u8 *d, const u8 *a4, u8 scope)       /* sockaddr_in; XNU keeps the scope (interface index) of a gateway in sin_zero[0] */
{
    memset(d, 0, 16); d[0] = 16; d[1] = D_AF_INET; memcpy(d + 4, a4, 4); d[8] = scope;
    return 16;
}
static u32 put_in6(u8 *d, const u8 *a16)               /* sockaddr_in6: the scope of a link-local address is inside the address (bytes 2 and 3) */
{
    memset(d, 0, 28); d[0] = 28; d[1] = D_AF_INET6; memcpy(d + 8, a16, 16);
    return 28;
}

/* ---- 1. routing socket ---- */
/* The kernel's answer to RTM_GET or RTM_GET_SILENT for the default route (bsd/net/rtsock.c route_output): the request header with the type
 * RTM_GET (RTM_GET_SILENT is turned into it), rtm_index the interface, the flags of a gateway route, rtm_addrs and rtm_rmx.rmx_mtu, then the
 * socket addresses in RTAX order: the destination as asked, the gateway (its scope in sin_zero[0]), a zero-length netmask, and, when the
 * request names RTA_IFP or RTA_IFA, the link-level address of the interface and its primary address. The Mac answers a request that
 * asks RTA_DST and RTA_IFP (addresses 0x11, 128 bytes) with addresses 0x37 and 164 bytes (Mac run 46046920312). Returns the length of
 * the reply, or 0 when the message is not an RTM_GET (nothing is sent). */
u32 dx_if_route_reply(const u8 *m, u32 len, u8 *out, u32 cap)
{
    const struct nif *e = en0();
    if (len < RTM_HDRLEN || m[2] != RTM_VERSION || (m[3] != RTM_GET && m[3] != RTM_GET_SILENT) || cap < 512) return 0;
    u32 addrs = (u32)m[12] | (u32)m[13] << 8 | (u32)m[14] << 16 | (u32)m[15] << 24;
    memset(out, 0, 512);
    memcpy(out, m, RTM_HDRLEN);
    u32 off = RTM_HDRLEN; const u8 *in = m + RTM_HDRLEN; u32 inl = len - RTM_HDRLEN;
    u32 ra = 0; int v6 = 0;
    if (addrs & RTA_DST) { /* echoed, rounded up to 4 bytes; at most a sockaddr_storage */
        if (inl < 2) return 0;
        u32 dl = round4(in[0]);
        if (in[0] > inl || dl > 128) return 0;
        memcpy(out + off, in, in[0]); off += dl; ra |= RTA_DST;
        v6 = in[1] == D_AF_INET6;
    }
    { /* RTA_GATEWAY: always */
        u8 *d = out + off;
        if (v6) { static const u8 gw6[16] = { 0xfe, 0x80, 0, DX_EN0_INDEX, [15] = 1 }; put_in6(d, gw6); put32(d + 24, DX_EN0_INDEX); off += 28; }
        else { static const u8 gw4[4] = V4(192, 168, 64, 1); put_in(d, gw4, DX_EN0_INDEX); off += 16; }
        ra |= RTA_GATEWAY;
    }
    off += 4; ra |= RTA_NETMASK;                       /* the default route's mask: a zero-length sockaddr, 4 bytes after rounding */
    if (addrs & (RTA_IFP | RTA_IFA)) {
        off += put_sdl(out + off, e); ra |= RTA_IFP;
        if (v6) { off += put_in6(out + off, e->addr[0].a); }
        else { off += put_in(out + off, e->addr[1].a, 0); }
        ra |= RTA_IFA;
    }
    put16(out, off);                                   /* rtm_msglen */
    out[3] = RTM_GET;
    put16(out + 4, DX_EN0_INDEX);                      /* rtm_index */
    put32(out + 8, 0x1 /* RTF_UP */ | 0x2 /* RTF_GATEWAY */ | 0x40 /* RTF_DONE */ | 0x800 /* RTF_STATIC */ | 0x10000 /* RTF_PRCLONING */ | 0x40000000 /* RTF_GLOBAL */);
    put32(out + 12, ra);                               /* rtm_addrs */
    put32(out + 24, 0);                                /* rtm_errno */
    put32(out + 40, e->mtu);                           /* rtm_rmx.rmx_mtu (rtm_metrics starts at 36: rmx_locks, rmx_mtu) */
    return off;
}

/* ---- 2. sysctl NET_RT_IFLIST ---- */
static u32 put_ifinfo(u8 *o, const struct nif *n)      /* struct if_msghdr: 16 bytes, struct if_data 96 bytes, then RTA_IFP: 132 bytes */
{
    memset(o, 0, 132);
    put16(o, 132); o[2] = RTM_VERSION; o[3] = RTM_IFINFO; put32(o + 4, RTA_IFP); put32(o + 8, n->flags); put16(o + 12, n->index);
    o[16] = n->type; o[19] = n->alen; o[20] = n->hdrlen;          /* ifi_type, ifi_addrlen, ifi_hdrlen */
    put32(o + 24, n->mtu);                                        /* ifi_mtu */
    put32(o + 100, n->hwassist);                                  /* ifi_hwassist (after ifi_lastchange, 8 bytes at 88, and ifi_unused2) */
    put_sdl(o + 112, n);
    return 132;
}
static u32 put_ifaddr(u8 *o, const struct nif *n, const struct nif_addr *a)   /* struct ifa_msghdr: 20 bytes, then RTA_NETMASK, RTA_IFA, RTA_BRD */
{
    memset(o, 0, 20);
    u32 off = 20, ad = RTA_NETMASK | RTA_IFA;
    o[2] = RTM_VERSION; o[3] = RTM_NEWADDR; put32(o + 8, a->flags); put16(o + 12, n->index);
    if (a->fam == D_AF_INET) {
        u32 mask = a->plen ? 0xffffffffu << (32 - a->plen) : 0; u8 mb[4] = { (u8)(mask >> 24), (u8)(mask >> 16), (u8)(mask >> 8), (u8)mask };
        u32 ml = 4; for (u32 i = 0; i < 4; i++) if (mb[i]) ml = 5 + i;     /* the mask is cut after its last non-zero byte */
        memset(o + off, 0, 8); o[off] = (u8)ml; o[off + 1] = D_AF_INET; memcpy(o + off + 4, mb, 4); off += round4(ml);
        off += put_in(o + off, a->a, 0);
        if (a->brdk == 2) { off += put_in(o + off, a->brd, 0); ad |= RTA_BRD; }
        else if (a->brdk == 1) { off += 4; ad |= RTA_BRD; }
    } else {
        u8 mb[16]; for (u32 i = 0; i < 16; i++) mb[i] = a->plen >= 8 * (i + 1) ? 0xff : a->plen <= 8 * i ? 0 : (u8)(0xff << (8 - (a->plen - 8 * i)));
        off += put_in6(o + off, mb);                                     /* the mask sockaddr keeps length 28 */
        off += put_in6(o + off, a->a);
        if (a->brdk == 2) { off += put_in6(o + off, a->a); ad |= RTA_BRD; }
        else if (a->brdk == 1) { off += 4; ad |= RTA_BRD; }
    }
    put32(o + 4, ad); put16(o, off);
    return off;
}
/* The whole list (an RTM_IFINFO, then an RTM_NEWADDR for each address, per interface, as the kernel's sysctl_iflist) in OUT (CAP bytes, at least
 * 4096), for address family AF (0: all; else only the addresses of that Darwin family) and interface IFINDEX (0: all). Returns its length. */
u32 dx_if_list(u8 *out, u32 cap, u32 af, u32 ifindex)
{
    u32 off = 0;
    for (u32 i = 0; i < NNIF; i++) {
        const struct nif *n = &nifs[i];
        if (ifindex && n->index != ifindex) continue;
        if (off + 132 > cap) break;
        off += put_ifinfo(out + off, n);
        for (u32 k = 0; k < n->naddr; k++) {
            if (af && n->addr[k].fam != af) continue;
            if (off + 112 > cap) break;
            off += put_ifaddr(out + off, n, &n->addr[k]);
        }
    }
    return off;
}

/* ---- 3. interface ioctls ---- */
/* SIOCGIF* on an interface name (struct ifreq: name[16] then a 16-byte union). The requests and values are the Mac's (artefact, run 46046920312):
 *   0xc0206933 SIOCGIFMTU           ifr_mtu          1500
 *   0xc0206911 SIOCGIFFLAGS         ifr_flags        0x8863
 *   0xc02069ad SIOCGIFFUNCTIONALTYPE ifr_functional_type 2 (wired)
 *   0xc020698a SIOCGIFLINKQUALITYMETRIC            100
 *   0xc02069a0, 0xc02069cc, 0xc02069da, 0xc020699d  0 (the union comes back zero)
 * Returns 0 when served (IFR holds the answer), -6 (ENXIO) for an unknown name, -1000 when REQ is not one of the eight. */
long dx_if_ioctl(u64 req, u8 *ifr)
{
    switch (req) {
    case 0xc0206933: case 0xc0206911: case 0xc02069ad: case 0xc020698a: case 0xc02069a0: case 0xc02069cc: case 0xc02069da: case 0xc020699d: break;
    default: return -1000;
    }
    const struct nif *n = 0;
    for (u32 i = 0; i < NNIF && !n; i++) { u32 l = (u32)strlen(nifs[i].name); if (!memcmp(ifr, nifs[i].name, l) && !ifr[l]) n = &nifs[i]; }
    if (!n) return -6; /* ENXIO */
    memset(ifr + 16, 0, 16);
    switch (req) {
    case 0xc0206933: put32(ifr + 16, n->mtu); break;
    case 0xc0206911: put16(ifr + 16, n->flags); break;
    case 0xc02069ad: put32(ifr + 16, n->functional); break;
    case 0xc020698a: put32(ifr + 16, 100); break;
    default: break;
    }
    return 0;
}
