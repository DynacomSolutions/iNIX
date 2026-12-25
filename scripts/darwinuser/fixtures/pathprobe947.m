// 10.INIX-947: prints every path update that NWPathMonitor gives (status, reason, interfaces, gateways, IPv4, IPv6, DNS, flags) for the default
// monitor and for monitors of one interface type, for the Mac oracle scripts/darwinuser/oracle947.sh. Built for the watchOS simulator.
// The pn-network probe prints only `satisfied expensive cellular`; this one prints the whole path, to know what the Linux side must serve.
#import <Foundation/Foundation.h>
#import <Network/Network.h>
#include <stdio.h>
#include <unistd.h>
#include <time.h>

static const char *st(nw_path_status_t s) {
    switch (s) { case nw_path_status_satisfied: return "satisfied"; case nw_path_status_unsatisfied: return "unsatisfied";
                 case nw_path_status_satisfiable: return "satisfiable"; default: return "invalid"; }
}
static const char *ity(nw_interface_type_t t) {
    switch (t) { case nw_interface_type_wifi: return "wifi"; case nw_interface_type_cellular: return "cellular"; case nw_interface_type_wired: return "wired";
                 case nw_interface_type_loopback: return "loopback"; default: return "other"; }
}
static void monitor(const char *label, int type) {
    nw_path_monitor_t m = type < 0 ? nw_path_monitor_create() : nw_path_monitor_create_with_type((nw_interface_type_t)type);
    nw_path_monitor_set_queue(m, dispatch_queue_create("pathprobe947", DISPATCH_QUEUE_SERIAL));
    __block int n = 0;
    nw_path_monitor_set_update_handler(m, ^(nw_path_t p) {
        printf("[%s] update %d: status=%s reason=%d expensive=%d constrained=%d ipv4=%d ipv6=%d dns=%d\n", label, ++n, st(nw_path_get_status(p)),
               (int)nw_path_get_unsatisfied_reason(p), nw_path_is_expensive(p), nw_path_is_constrained(p), nw_path_has_ipv4(p), nw_path_has_ipv6(p), nw_path_has_dns(p));
        printf("[%s]   monitor-line: %s %s %s\n", label, nw_path_get_status(p) == nw_path_status_satisfied ? "true" : "false", nw_path_is_expensive(p) ? "true" : "false",
               nw_path_uses_interface_type(p, nw_interface_type_cellular) ? "true" : "false");
        __block int ni = 0;
        nw_path_enumerate_interfaces(p, ^bool(nw_interface_t i) {
            ni++; printf("[%s]   interface %s type=%s index=%u\n", label, nw_interface_get_name(i), ity(nw_interface_get_type(i)), nw_interface_get_index(i)); return true; });
        printf("[%s]   interfaces: %d\n", label, ni);
        __block int ng = 0;
        nw_path_enumerate_gateways(p, ^bool(nw_endpoint_t e) { ng++; printf("[%s]   gateway %s\n", label, [[e description] UTF8String]); return true; });
        printf("[%s]   gateways: %d\n", label, ng);
        printf("[%s]   uses: other=%d wifi=%d cellular=%d wired=%d loopback=%d\n", label, nw_path_uses_interface_type(p, nw_interface_type_other),
               nw_path_uses_interface_type(p, nw_interface_type_wifi), nw_path_uses_interface_type(p, nw_interface_type_cellular),
               nw_path_uses_interface_type(p, nw_interface_type_wired), nw_path_uses_interface_type(p, nw_interface_type_loopback));
        printf("[%s]   description: %s\n", label, [[p description] UTF8String]);
        fflush(stdout);
    });
    nw_path_monitor_start(m);
}
int main(int argc, char **argv) {
    @autoreleasepool {
        int secs = argc > 1 ? atoi(argv[1]) : 8;
        monitor("default", -1);
        monitor("wifi", nw_interface_type_wifi);
        monitor("other", nw_interface_type_other);
        sleep(secs > 0 ? secs : 8);
        printf("done\n"); fflush(stdout);
    }
    return 0;
}
