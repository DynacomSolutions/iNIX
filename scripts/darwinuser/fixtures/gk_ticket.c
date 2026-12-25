/* 12.INIX-677 probe: register a stapled ticket with syspolicyd and look a cdhash up, printing the CFError.
 *   gk_ticket TICKET-FILE [CDHASH-HEX...]   (TICKET-FILE: an app's Contents/CodeResources; 20-byte hashes are type 1, 32-byte type 2)
 * Build: clang --target=arm64-apple-macos15.0 -isysroot $SDK -fuse-ld=lld -O1 -o gk_ticket gk_ticket.c -framework CoreFoundation -framework Security
 * Run as an lshost client with trustd, securityd and syspolicyd as services (docs/research/inix-677-gatekeeper-live.md). */
#include <CoreFoundation/CoreFoundation.h>
#include <stdio.h>
#include <stdlib.h>
Boolean SecAssessmentTicketRegister(CFDataRef ticketData, CFErrorRef *errors);
Boolean SecAssessmentTicketLookup(CFDataRef hash, uint32_t hashType, uint64_t flags, double *date, CFErrorRef *errors);
static void perr(const char *w, CFErrorRef e) {
    if (!e) { printf("%s: no error\n", w); return; }
    CFStringRef d = CFCopyDescription(e); char b[4096]; CFStringGetCString(d, b, sizeof b, kCFStringEncodingUTF8);
    printf("%s: %s\n", w, b);
}
int main(int argc, char **argv) {
    FILE *f = fopen(argv[1], "rb"); if (!f) { perror(argv[1]); return 2; }
    static unsigned char buf[65536]; size_t n = fread(buf, 1, sizeof buf, f); fclose(f);
    CFDataRef t = CFDataCreate(NULL, buf, (CFIndex)n); CFErrorRef e = NULL;
    Boolean ok = SecAssessmentTicketRegister(t, &e); printf("register %d\n", ok); perr("register", e);
    for (int i = 2; i < argc; i++) {
        unsigned char h[32]; size_t l = 0;
        for (const char *p = argv[i]; p[0] && p[1] && l < 32; p += 2) { unsigned v; sscanf(p, "%2x", &v); h[l++] = (unsigned char)v; }
        CFDataRef hd = CFDataCreate(NULL, h, (CFIndex)l); double date = 0; e = NULL;
        ok = SecAssessmentTicketLookup(hd, l == 20 ? 1 : 2, 0, &date, &e); printf("lookup %s %d date %f\n", argv[i], ok, date); perr("lookup", e);
    }
    return 0;
}
