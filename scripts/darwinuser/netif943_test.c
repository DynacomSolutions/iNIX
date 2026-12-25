/* 10.INIX-943: host test of dxrun's interface state (dxrun/netif.c): the bytes of the routing-socket reply, the NET_RT_IFLIST list and the
 * SIOCGIF* answers, compared with the Mac's (Mac oracle 10.INIX-947, run 46046920312, docs/research/artifacts/inix-947/).
 *   sh scripts/darwinuser/netif943_test.sh
 * The expected bytes are copied from the artefact lines "route request", "route reply" and "NET_RT_IFLIST reply" (offsets 192, 296, 904, 1188 of the
 * first read) and from the "ifreq after" lines. */
#include <stdio.h>
#include <stdlib.h>
#include NETIF_C

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s: ", __func__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static u32 unhex(const char *h, u8 *o)
{
    u32 n = 0;
    for (; h[0] && h[1]; h += 2) { char b[3] = { h[0], h[1], 0 }; o[n++] = (u8)strtoul(b, 0, 16); }
    return n;
}
static void dump(const char *w, const u8 *a, u32 n, const u8 *b, u32 m)
{
    u32 i = 0; while (i < n && i < m && a[i] == b[i]) i++;
    printf("  %s: lengths %u and %u, first difference at byte %u\n", w, n, m, i);
}
static int same(const char *w, const u8 *a, u32 n, const u8 *b, u32 m)
{
    if (n == m && !memcmp(a, b, n)) return 1;
    dump(w, a, n, b, m); return 0;
}
static u32 get32(const u8 *p) { return (u32)p[0] | (u32)p[1] << 8 | (u32)p[2] << 16 | (u32)p[3] << 24; }
static u32 get16(const u8 *p) { return (u32)p[0] | (u32)p[1] << 8; }

/* the RTM_GET_SILENT request of the Mac (128 bytes: version 5, type 0x11, flags 0x807, addresses 0x11, pid 0xbcc, 0.0.0.0, a sockaddr_dl) */
#define MAC_REQUEST \
    "80000511000000000708000011000000cc0b0000000000000000000000000000" \
    "0000000000000000000000000000000000000000000000000000000000000000" \
    "0000000000000000000000000000000000000000000000000000000010020000" \
    "0000000000000000000000001412000000000000000000000000000000000000"
/* its reply (164 bytes) */
#define MAC_REPLY \
    "a4000504060000004308014037000000cc0b0000000000000000000000000000" \
    "0000000000000000dc0500000000000000000000000000000000000000000000" \
    "0000000000000000000000000000000000000000000000000000000010020000" \
    "00000000000000000000000010020000c0a84001060000000000000000000000" \
    "1412060006030600656e30ae96bcb016cf00000010020000c0a8400500000000" \
    "00000000"

static void test_route_reply_equals_mac(void)
{
    u8 req[128], want[164], got[512];
    CHECK(unhex(MAC_REQUEST, req) == 128, "request length");
    CHECK(unhex(MAC_REPLY, want) == 164, "reply length");
    u32 n = dx_if_route_reply(req, 128, got, sizeof got);
    CHECK(same("reply to the Mac request", got, n, want, 164), "the reply differs from the Mac's 164 bytes");
}
static void test_route_reply_header(void)
{
    u8 req[128], got[512];
    unhex(MAC_REQUEST, req);
    u32 n = dx_if_route_reply(req, 128, got, sizeof got);
    CHECK(n == 164 && get16(got) == 164, "msglen %u", n);
    CHECK(got[2] == 5 && got[3] == 4, "version %u type %u (RTM_GET_SILENT is answered as RTM_GET)", got[2], got[3]);
    CHECK(get16(got + 4) == 6, "rtm_index %u", get16(got + 4));
    CHECK(get32(got + 8) == 0x40010843, "flags 0x%x", get32(got + 8));
    CHECK(get32(got + 12) == 0x37, "addrs 0x%x (destination, gateway, netmask, interface, interface address)", get32(got + 12));
    CHECK(get32(got + 40) == 1500, "rmx_mtu %u", get32(got + 40));
}
static void test_route_reply_echoes_pid_and_seq(void)
{
    u8 req[128], want[164], got[512];
    unhex(MAC_REQUEST, req); unhex(MAC_REPLY, want);
    req[16] = 0x34; req[17] = 0x12; req[20] = 7;     /* another pid and sequence number */
    want[16] = 0x34; want[17] = 0x12; want[20] = 7;
    u32 n = dx_if_route_reply(req, 128, got, sizeof got);
    CHECK(same("pid and seq", got, n, want, 164), "pid and seq are copied from the request");
    req[3] = 4;                                      /* RTM_GET: the same reply */
    n = dx_if_route_reply(req, 128, got, sizeof got);
    CHECK(same("RTM_GET", got, n, want, 164), "RTM_GET gives the same reply");
}
static void test_route_reply_refuses(void)
{
    u8 req[128], got[512];
    unhex(MAC_REQUEST, req);
    CHECK(dx_if_route_reply(req, 91, got, sizeof got) == 0, "a short message was answered");
    req[3] = 1; CHECK(dx_if_route_reply(req, 128, got, sizeof got) == 0, "RTM_ADD was answered"); req[3] = 0x11;
    req[2] = 4; CHECK(dx_if_route_reply(req, 128, got, sizeof got) == 0, "version 4 was answered"); req[2] = 5;
    CHECK(dx_if_route_reply(req, 128, got, 100) == 0, "a small buffer was written");
    req[92] = 200; CHECK(dx_if_route_reply(req, 128, got, sizeof got) == 0, "a destination longer than the message was answered");
}
static void test_route_reply_without_destination_or_interface(void)
{
    u8 req[128], got[512];
    unhex(MAC_REQUEST, req);
    req[12] = 0x01;                                  /* destination only */
    u32 n = dx_if_route_reply(req, 128, got, sizeof got);
    CHECK(n == 92 + 16 + 16 + 4 && get32(got + 12) == 0x7, "destination only: %u bytes, addrs 0x%x", n, get32(got + 12));
    req[12] = 0x10;                                  /* the interface only */
    n = dx_if_route_reply(req, 128, got, sizeof got);
    CHECK(n == 92 + 16 + 4 + 20 + 16 && get32(got + 12) == 0x36, "interface only: %u bytes, addrs 0x%x", n, get32(got + 12));
}
static void test_route_reply_ipv6(void)
{
    u8 req[256], got[512];
    memset(req, 0, sizeof req);
    req[0] = 92 + 28 + 20; req[2] = 5; req[3] = 0x11; req[8] = 7; req[12] = 0x11;
    req[92] = 28; req[93] = 30;
    req[92 + 28] = 20; req[92 + 29] = 18;
    u32 n = dx_if_route_reply(req, 92 + 28 + 20, got, sizeof got);
    CHECK(n == 92 + 28 + 28 + 4 + 20 + 28 && get16(got) == n, "IPv6 reply %u bytes", n);
    CHECK(get32(got + 12) == 0x37 && get16(got + 4) == 6, "IPv6 reply addrs 0x%x index %u", get32(got + 12), get16(got + 4));
    u8 *gw = got + 92 + 28;
    CHECK(gw[0] == 28 && gw[1] == 30 && gw[8] == 0xfe && gw[9] == 0x80 && gw[11] == 6 && get32(gw + 24) == 6, "IPv6 gateway is a link-local address on index 6");
    u8 *ifp = got + 92 + 28 + 28 + 4;
    CHECK(ifp[0] == 20 && ifp[1] == 18 && get16(ifp + 2) == 6 && !memcmp(ifp + 8, "en0", 3), "IPv6 reply names en0");
    u8 *ifa = ifp + 20;
    CHECK(ifa[0] == 28 && ifa[1] == 30 && ifa[8] == 0xfe && ifa[11] == 6, "IPv6 interface address is the link-local one of en0");
}

/* ---- the interface list ---- */
static u8 L[4096];
struct msg { u32 off, len; u8 type; };
static u32 walk(const u8 *b, u32 n, struct msg *m, u32 max)
{
    u32 off = 0, k = 0;
    while (off < n && k < max) {
        u32 l = get16(b + off);
        if (l < 20 || off + l > n || b[off + 2] != 5) return 9999;
        m[k].off = off; m[k].len = l; m[k].type = b[off + 3]; k++; off += l;
    }
    return off == n ? k : 9999;
}
static const u8 *find(const u8 *b, const struct msg *m, u32 k, u8 type, u32 index, u32 nth)
{
    for (u32 i = 0; i < k; i++) {
        const u8 *p = b + m[i].off; u32 idx = get16(p + 12);
        if (m[i].type == type && idx == index && !nth--) return p;
    }
    return 0;
}
static void test_list_walks(void)
{
    struct msg m[64];
    u32 n = dx_if_list(L, sizeof L, 0, 0);
    u32 k = walk(L, n, m, 64);
    CHECK(k != 9999 && n > 0 && n < 4096, "the list is not a whole number of messages (length %u)", n);
    u32 info = 0; for (u32 i = 0; k != 9999 && i < k; i++) info += m[i].type == 0x0e;
    CHECK(info == 10, "%u RTM_IFINFO messages, want 10 (lo0 gif0 stf0 anpi0 en1 en0 utun0 to utun3)", info);
    CHECK(m[0].type == 0x0e && get16(L + 12) == 1 && !memcmp(L + 112 + 8, "lo0", 3), "the first interface is lo0, index 1");
    u32 prev = 0, ok = 1;
    for (u32 i = 0; k != 9999 && i < k; i++) if (m[i].type == 0x0e) { u32 x = get16(L + m[i].off + 12); if (x <= prev) ok = 0; prev = x; }
    CHECK(ok, "interface indexes do not rise");
    u32 again = dx_if_list(L, sizeof L, 0, 0);
    CHECK(again == n, "the size is not stable (%u, %u)", n, again);
    u8 small[100]; CHECK(dx_if_list(small, sizeof small, 0, 0) == 0, "a buffer too small for one message got bytes");
}
static void test_list_en0_equals_mac(void)
{
    struct msg m[64]; u8 want[256];
    u32 n = dx_if_list(L, sizeof L, 0, 0), k = walk(L, n, m, 64);
    const u8 *i0 = find(L, m, k, 0x0e, 6, 0);
    CHECK(i0 != 0, "no RTM_IFINFO for index 6");
    if (!i0) return;
    CHECK(get16(i0) == 132 && get32(i0 + 4) == 0x10 && get32(i0 + 8) == 0x8863 && get16(i0 + 12) == 6, "en0 header: len %u addrs 0x%x flags 0x%x", get16(i0), get32(i0 + 4), get32(i0 + 8));
    CHECK(i0[16] == 6 && i0[19] == 6 && i0[20] == 14, "en0 if_data: type %u addrlen %u hdrlen %u (Mac: 6, 6, 14)", i0[16], i0[19], i0[20]);
    CHECK(get32(i0 + 24) == 1500 && get32(i0 + 100) == 0x700066, "en0 mtu %u hwassist 0x%x", get32(i0 + 24), get32(i0 + 100));
    u32 sl = unhex("1412060006030600656e30ae96bcb016cf000000", want);
    CHECK(same("en0 sockaddr_dl", i0 + 112, 20, want, sl), "the link-level address of en0 differs from the Mac's");
    const u8 *a = find(L, m, k, 0x0c, 6, 1);   /* the second address of en0: IPv4 (the first is the IPv6 link-local one) */
    sl = unhex("3c00050ca40000000101000006000000000000000702000" "0ffffff0010020000c0a84005000000000000000010020000c0a840ff0000000000000000", want);
    CHECK(a && same("en0 IPv4 address message", a, 60, want, sl), "the IPv4 address message of en0 differs from the Mac's 60 bytes");
    const u8 *v6 = find(L, m, k, 0x0c, 6, 0);
    CHECK(v6 && get16(v6) == 76 && get32(v6 + 4) == 0x24 && get32(v6 + 8) == 0x100 && v6[20] == 28 && v6[20 + 28 + 8] == 0xfe && v6[20 + 28 + 11] == 6, "the IPv6 link-local message of en0");
}
static void test_list_lo0_equals_mac(void)
{
    struct msg m[64]; u8 want[256];
    u32 n = dx_if_list(L, sizeof L, 0, 0), k = walk(L, n, m, 64);
    u32 w = unhex("3c00050ca400000001000000010000000000000005020000ff000000100200007f0000010000000000000000100200007f0000010000000000000000", want);
    const u8 *a = find(L, m, k, 0x0c, 1, 0);
    CHECK(a && same("lo0 IPv4", a, 60, want, w), "lo0 127.0.0.1 differs from the Mac's");
    w = unhex("6800050ca40000000100000001000000000000001c1e000000000000ffffffffffffffffffffffffffffffff000000001c1e00000000000000000000000000000000000000000001000000001c1e0000000000000000000000000000000000000000000100000000", want);
    a = find(L, m, k, 0x0c, 1, 1);
    CHECK(a && same("lo0 ::1", a, 104, want, w), "lo0 ::1 differs from the Mac's");
    w = unhex("5000050ca40000000001000001000000000000001c1e000000000000ffffffffffffffff0000000000000000000000001c1e000000000000fe8000010000000000000000000000010000000000000000", want);
    a = find(L, m, k, 0x0c, 1, 2);
    CHECK(a && same("lo0 fe80::1", a, 80, want, w), "lo0 link-local differs from the Mac's");
    const u8 *i = find(L, m, k, 0x0e, 1, 0);
    CHECK(i && get32(i + 8) == 0x8049 && i[16] == 0x18 && i[20] == 4 && get32(i + 24) == 16384 && get32(i + 100) == 0x029000ff, "lo0 if_data");
}
static void test_list_filters(void)
{
    struct msg m[64];
    u32 n = dx_if_list(L, sizeof L, 2, 0), k = walk(L, n, m, 64);
    u32 v6 = 0, v4 = 0;
    for (u32 i = 0; k != 9999 && i < k; i++) if (m[i].type == 0x0c) { const u8 *p = L + m[i].off; u32 ml = (u32)(p[20] ? (p[20] + 3u) & ~3u : 4u); u8 f = p[20 + ml + 1]; v4 += f == 2; v6 += f == 30; }
    CHECK(k != 9999 && v6 == 0 && v4 == 2, "AF_INET: %u IPv4 and %u IPv6 address messages, want 2 and 0", v4, v6);
    n = dx_if_list(L, sizeof L, 0, 6); k = walk(L, n, m, 64);
    CHECK(k == 3 && n == 132 + 76 + 60, "interface 6 only: %u messages, %u bytes, want 3 and 268", k, n);
    n = dx_if_list(L, sizeof L, 0, 99); CHECK(n == 0, "an unknown interface index gave %u bytes", n);
}
/* ---- ioctls ---- */
static long ioc(u64 req, const char *name, u8 *ifr)
{
    memset(ifr, 0xaa, 32); memset(ifr, 0, 16); strcpy((char *)ifr, name);
    return dx_if_ioctl(req, ifr);
}
static void test_ioctls_equal_mac(void)
{
    u8 f[32], want[32];
    CHECK(ioc(0xc0206933, "en0", f) == 0 && get32(f + 16) == 1500, "SIOCGIFMTU");
    unhex("656e3000000000000000000000000000dc050000000000000000000000000000", want);
    CHECK(ioc(0xc0206933, "en0", f) == 0 && same("SIOCGIFMTU ifreq", f, 32, want, 32), "SIOCGIFMTU bytes");
    unhex("656e300000000000000000000000000063880000000000000000000000000000", want);
    CHECK(ioc(0xc0206911, "en0", f) == 0 && same("SIOCGIFFLAGS ifreq", f, 32, want, 32), "SIOCGIFFLAGS bytes");
    unhex("656e300000000000000000000000000064000000000000000000000000000000", want);
    CHECK(ioc(0xc020698a, "en0", f) == 0 && same("0xc020698a ifreq", f, 32, want, 32), "0xc020698a bytes");
    unhex("656e300000000000000000000000000002000000000000000000000000000000", want);
    CHECK(ioc(0xc02069ad, "en0", f) == 0 && same("0xc02069ad ifreq", f, 32, want, 32), "0xc02069ad bytes");
    unhex("656e300000000000000000000000000000000000000000000000000000000000", want);
    u64 zero[] = { 0xc02069a0, 0xc02069cc, 0xc02069da, 0xc020699d };
    for (u32 i = 0; i < 4; i++) CHECK(ioc(zero[i], "en0", f) == 0 && same("zero ifreq", f, 32, want, 32), "request 0x%lx bytes", (unsigned long)zero[i]);
}
static void test_ioctls_refuse(void)
{
    u8 f[32];
    CHECK(ioc(0xc0206933, "en9", f) == -6, "an unknown interface is ENXIO");
    CHECK(ioc(0xc0206933, "en", f) == -6, "a name that is a prefix of a name is ENXIO");
    CHECK(ioc(0xc0206933, "en00", f) == -6, "a longer name is ENXIO");
    CHECK(ioc(0xc0206921, "en0", f) == -1000, "another request is not served");
    CHECK(ioc(0xc0206933, "lo0", f) == 0 && get32(f + 16) == 16384, "lo0 MTU");
    CHECK(ioc(0xc02069ad, "lo0", f) == 0 && get32(f + 16) == 1, "lo0 is loopback");
}

int main(void)
{
    test_route_reply_equals_mac();
    test_route_reply_header();
    test_route_reply_echoes_pid_and_seq();
    test_route_reply_refuses();
    test_route_reply_without_destination_or_interface();
    test_route_reply_ipv6();
    test_list_walks();
    test_list_en0_equals_mac();
    test_list_lo0_equals_mac();
    test_list_filters();
    test_ioctls_equal_mac();
    test_ioctls_refuse();
    printf(fails ? "netif943: %d FAILED\n" : "netif943: all tests ok\n", fails);
    return fails != 0;
}
