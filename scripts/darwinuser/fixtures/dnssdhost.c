/* 12.INIX-698: a stand-in for mDNSResponder's getaddrinfo service (com.apple.dnssd.service) under dxrun + lshost.
 *
 * Network.framework resolves a host name by sending this service a "getaddrinfo" command over XPC. The message format is the one in
 * Apple's published mDNSResponder sources (mDNSMacOSX/dnssd_xpc.c, dnssd_server.c, the client side in dnssd.c; mDNSResponder-2600):
 *   request  {command: "getaddrinfo", id: uint64, params: {hostname: string, flags, interface_index, protocols: uint64,
 *             service_scheme: string (optional, "_443._https" asks for the HTTPS record)}}
 *   reply    {error: int64}                                        (to the request)
 *   results  {id, error: 0, results: [{error, flags, interface_index, rname, rtype, rclass, rprotocol, rdata}, ...]}
 *   stop     {command: "stop", id}
 *
 * It does not answer anything itself. For each record type it sends one DNS query over UDP to the host's resolver (the first
 * nameserver in /etc/resolv.conf, or DNSSDHOST_SERVER) and passes on what comes back: each answer record of the asked type, with its
 * owner name and rdata as received, or kDNSServiceErr_NoSuchRecord when the answer has none. Every query and answer is logged to
 * stderr, so the run shows where each address came from.
 *   dnssdhost            (as an lshost service; it checks in as com.apple.dnssd.service)
 */
#include <arpa/inet.h>
#include <dispatch/dispatch.h>
#include <netinet/in.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>
#include <xpc/xpc.h>

#define NO_SUCH_RECORD (-65554)
#define FLAGS_ADD 0x2
#define FLAGS_MORE 0x1

static char g_server[64] = "";

static void pick_server(void)
{
    const char *e = getenv("DNSSDHOST_SERVER");
    if (e && *e) { snprintf(g_server, sizeof g_server, "%s", e); return; }
    FILE *f = fopen("/etc/resolv.conf", "r");
    char line[256];
    while (f && fgets(line, sizeof line, f)) {
        char ip[64];
        if (sscanf(line, " nameserver %63s", ip) == 1) { struct in_addr a; if (inet_pton(AF_INET, ip, &a) == 1) { snprintf(g_server, sizeof g_server, "%s", ip); break; } }
    }
    if (f) fclose(f);
    fprintf(stderr, "dnssdhost: resolver %s\n", g_server[0] ? g_server : "(none)");
}

/* one DNS query; returns the response length, or -1 */
static int dns_query(const char *name, int qtype, unsigned char *resp, int cap)
{
    unsigned char q[512]; int n = 0;
    unsigned short id = (unsigned short)arc4random();
    q[n++] = id >> 8; q[n++] = id & 0xff; q[n++] = 0x01; q[n++] = 0x00; /* RD */
    q[n++] = 0; q[n++] = 1; q[n++] = 0; q[n++] = 0; q[n++] = 0; q[n++] = 0; q[n++] = 0; q[n++] = 0;
    for (const char *p = name; *p; ) {
        const char *d = strchr(p, '.'); int l = d ? (int)(d - p) : (int)strlen(p);
        if (l == 0 || l > 63 || n + l + 6 > (int)sizeof q) return -1;
        q[n++] = (unsigned char)l; memcpy(q + n, p, l); n += l; p += l; if (*p == '.') p++;
    }
    q[n++] = 0; q[n++] = qtype >> 8; q[n++] = qtype & 0xff; q[n++] = 0; q[n++] = 1;
    int s = socket(AF_INET, SOCK_DGRAM, 0);
    if (s < 0) { perror("dnssdhost: socket"); return -1; }
    struct sockaddr_in sa = { .sin_len = sizeof sa, .sin_family = AF_INET, .sin_port = htons(53) };
    inet_pton(AF_INET, g_server, &sa.sin_addr);
    int got = -1;
    for (int attempt = 0; attempt < 3 && got < 0; attempt++) {
        if (sendto(s, q, n, 0, (struct sockaddr *)&sa, sizeof sa) != n) { perror("dnssdhost: sendto"); break; }
        struct pollfd pf = { s, POLLIN, 0 };
        if (poll(&pf, 1, 3000) <= 0) continue;
        int r = (int)recv(s, resp, cap, 0);
        if (r >= 12 && resp[0] == q[0] && resp[1] == q[1]) got = r;
    }
    close(s);
    return got;
}

static int skip_name(const unsigned char *m, int len, int o)
{
    while (o < len) {
        unsigned char c = m[o];
        if (c == 0) return o + 1;
        if ((c & 0xc0) == 0xc0) return o + 2;
        o += c + 1;
    }
    return -1;
}
static int read_name(const unsigned char *m, int len, int o, char *out, int cap)
{
    int k = 0, jumps = 0;
    while (o < len && jumps < 16) {
        unsigned char c = m[o];
        if (c == 0) break;
        if ((c & 0xc0) == 0xc0) { if (o + 1 >= len) return -1; o = ((c & 0x3f) << 8) | m[o + 1]; jumps++; continue; }
        if (o + 1 + c > len || k + c + 2 > cap) return -1;
        if (k) out[k++] = '.';
        memcpy(out + k, m + o + 1, c); k += c; o += c + 1;
    }
    out[k] = 0;
    return k;
}

static xpc_object_t result(int err, unsigned flags, const char *rname, int rtype, const void *rdata, size_t rlen)
{
    xpc_object_t r = xpc_dictionary_create(NULL, NULL, 0);
    xpc_dictionary_set_int64(r, "error", err);
    xpc_dictionary_set_uint64(r, "flags", flags);
    xpc_dictionary_set_uint64(r, "interface_index", 0);
    xpc_dictionary_set_string(r, "rname", rname);
    xpc_dictionary_set_uint64(r, "rtype", (uint64_t)rtype);
    xpc_dictionary_set_uint64(r, "rclass", 1);
    xpc_dictionary_set_uint64(r, "rprotocol", 0);
    xpc_dictionary_set_data(r, "rdata", rlen ? rdata : "", rlen);
    return r;
}

/* the results for one record type of one name, appended to arr */
static void resolve(const char *host, int qtype, xpc_object_t arr)
{
    unsigned char m[4096];
    int len = g_server[0] ? dns_query(host, qtype, m, sizeof m) : -1;
    if (len < 0) { fprintf(stderr, "dnssdhost: %s type %d: no answer from %s\n", host, qtype, g_server); xpc_array_append_value(arr, result(NO_SUCH_RECORD, FLAGS_ADD, host, qtype, NULL, 0)); return; }
    int rcode = m[3] & 0xf, qd = m[4] << 8 | m[5], an = m[6] << 8 | m[7], o = 12, found = 0;
    for (int i = 0; i < qd && o > 0; i++) { o = skip_name(m, len, o); if (o > 0) o += 4; }
    for (int i = 0; i < an && o > 0 && o < len; i++) {
        char nm[256];
        if (read_name(m, len, o, nm, sizeof nm) < 0) break;
        o = skip_name(m, len, o);
        if (o < 0 || o + 10 > len) break;
        int ty = m[o] << 8 | m[o + 1], cl = m[o + 2] << 8 | m[o + 3], rl = m[o + 8] << 8 | m[o + 9];
        o += 10;
        if (o + rl > len) break;
        if (ty == qtype && cl == 1) {
            char txt[64] = "";
            if (ty == 1 && rl == 4) inet_ntop(AF_INET, m + o, txt, sizeof txt);
            else if (ty == 28 && rl == 16) inet_ntop(AF_INET6, m + o, txt, sizeof txt);
            else snprintf(txt, sizeof txt, "%d bytes", rl);
            fprintf(stderr, "dnssdhost: %s type %d: %s %s (from %s)\n", host, qtype, nm, txt, g_server);
            xpc_array_append_value(arr, result(0, FLAGS_ADD, nm, ty, m + o, (size_t)rl));
            found++;
        } else if (ty == 5) {
            char cn[256]; if (read_name(m, len, o, cn, sizeof cn) >= 0) fprintf(stderr, "dnssdhost: %s: %s is an alias of %s\n", host, nm, cn);
        }
        o += rl;
    }
    if (!found) {
        fprintf(stderr, "dnssdhost: %s type %d: no record (rcode %d, from %s)\n", host, qtype, rcode, g_server);
        xpc_array_append_value(arr, result(NO_SUCH_RECORD, FLAGS_ADD, host, qtype, NULL, 0));
    }
}

static void handle(xpc_connection_t peer, xpc_object_t msg)
{
    const char *cmd = xpc_dictionary_get_string(msg, "command");
    uint64_t id = xpc_dictionary_get_uint64(msg, "id");
    xpc_object_t params = xpc_dictionary_get_dictionary(msg, "params");
    int err = 0;
    const char *host = params ? xpc_dictionary_get_string(params, "hostname") : NULL;
    if (!cmd) err = -65540; /* BadParam */
    else if (!strcmp(cmd, "getaddrinfo") && !host) err = -65540;
    else if (strcmp(cmd, "getaddrinfo") && strcmp(cmd, "stop")) err = -65540;
    xpc_object_t reply = xpc_dictionary_create_reply(msg);
    if (reply) { xpc_dictionary_set_int64(reply, "error", err); xpc_connection_send_message(peer, reply); xpc_release(reply); }
    if (err || strcmp(cmd, "getaddrinfo")) { fprintf(stderr, "dnssdhost: command %s id %llu error %d\n", cmd ? cmd : "(none)", (unsigned long long)id, err); return; }
    uint64_t protocols = xpc_dictionary_get_uint64(params, "protocols");
    const char *scheme = xpc_dictionary_get_string(params, "service_scheme");
    fprintf(stderr, "dnssdhost: getaddrinfo id %llu %s protocols %llu flags 0x%llx scheme %s\n", (unsigned long long)id, host,
            (unsigned long long)protocols, (unsigned long long)xpc_dictionary_get_uint64(params, "flags"), scheme ? scheme : "(none)");
    char *h = strdup(host), *sch = scheme ? strdup(scheme) : NULL;
    xpc_retain(peer);
    dispatch_async(dispatch_get_global_queue(0, 0), ^{
        int types[3], nt = 0;
        if ((protocols & 1) || !(protocols & 2)) types[nt++] = 1;    /* kDNSServiceProtocol_IPv4: A */
        if ((protocols & 2) || !(protocols & 1)) types[nt++] = 28;   /* kDNSServiceProtocol_IPv6: AAAA */
        if (sch && !strcasecmp(sch, "_443._https")) types[nt++] = 65; /* HTTPS */
        for (int i = 0; i < nt; i++) {
            xpc_object_t arr = xpc_array_create(NULL, 0);
            resolve(h, types[i], arr);
            size_t c = xpc_array_get_count(arr);
            for (size_t k = 0; k + 1 < c; k++) { xpc_object_t r = xpc_array_get_value(arr, k); xpc_dictionary_set_uint64(r, "flags", xpc_dictionary_get_uint64(r, "flags") | FLAGS_MORE); }
            xpc_object_t out = xpc_dictionary_create(NULL, NULL, 0);
            xpc_dictionary_set_uint64(out, "id", id);
            xpc_dictionary_set_int64(out, "error", 0);
            xpc_dictionary_set_value(out, "results", arr);
            xpc_connection_send_message(peer, out);
            xpc_release(out); xpc_release(arr);
        }
        free(h); free(sch); xpc_release(peer);
    });
}

int main(void)
{
    setvbuf(stderr, NULL, _IOLBF, 0);
    pick_server();
    xpc_connection_t l = xpc_connection_create_mach_service("com.apple.dnssd.service", dispatch_get_main_queue(), XPC_CONNECTION_MACH_SERVICE_LISTENER);
    xpc_connection_set_event_handler(l, ^(xpc_object_t peer) {
        if (xpc_get_type(peer) != XPC_TYPE_CONNECTION) { fprintf(stderr, "dnssdhost: listener event %s\n", xpc_get_type(peer) == XPC_TYPE_ERROR ? "error" : "?"); return; }
        fprintf(stderr, "dnssdhost: client pid %d\n", xpc_connection_get_pid(peer));
        xpc_connection_set_event_handler(peer, ^(xpc_object_t m) {
            if (xpc_get_type(m) == XPC_TYPE_DICTIONARY) handle(peer, m);
        });
        xpc_connection_resume(peer);
    });
    xpc_connection_resume(l);
    fprintf(stderr, "dnssdhost: listening on com.apple.dnssd.service\n");
    dispatch_main();
}
