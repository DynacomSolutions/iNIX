/* 12.INIX-677 probe: evaluate the stapled ticket's certificate chain with trustd (basic X.509 policy, no network), printing the result.
 *   gk_trust TICKET-FILE   (the DER certificates in the ticket are found by their 0x30 0x82 headers)
 * Build as gk_ticket.c. */
#include <CoreFoundation/CoreFoundation.h>
#include <Security/Security.h>
#include <stdio.h>
int main(int argc, char **argv) {
    FILE *f = fopen(argv[1], "rb"); if (!f) { perror(argv[1]); return 2; }
    static unsigned char b[65536]; size_t n = fread(b, 1, sizeof b, f); fclose(f);
    CFMutableArrayRef certs = CFArrayCreateMutable(NULL, 0, &kCFTypeArrayCallBacks);
    for (size_t i = 0; i + 4 < n; ) {
        if (b[i] == 0x30 && b[i + 1] == 0x82) {
            size_t l = ((size_t)b[i + 2] << 8 | b[i + 3]) + 4;
            if (i + l <= n) {
                CFDataRef d = CFDataCreate(NULL, b + i, (CFIndex)l); SecCertificateRef c = SecCertificateCreateWithData(NULL, d);
                if (c) { CFStringRef s = SecCertificateCopySubjectSummary(c); char t[256]; CFStringGetCString(s, t, sizeof t, kCFStringEncodingUTF8); printf("cert %s\n", t); CFArrayAppendValue(certs, c); i += l; continue; }
            }
        }
        i++;
    }
    SecPolicyRef p = SecPolicyCreateBasicX509(); SecTrustRef tr = NULL;
    OSStatus st = SecTrustCreateWithCertificates(certs, p, &tr); printf("create %d\n", (int)st);
    if (argc > 2) { CFAbsoluteTime at = CFAbsoluteTimeGetCurrent(); SecTrustSetVerifyDate(tr, CFDateCreate(NULL, at)); }
    SecTrustSetNetworkFetchAllowed(tr, false);
    CFErrorRef e = NULL; bool ok = SecTrustEvaluateWithError(tr, &e); printf("evaluate %d\n", ok);
    if (e) { CFStringRef d = CFCopyDescription(e); char t[4096]; CFStringGetCString(d, t, sizeof t, kCFStringEncodingUTF8); printf("error %s\n", t); }
    CFDictionaryRef r = SecTrustCopyResult(tr); if (r) { CFStringRef d = CFCopyDescription(r); char t[8192]; CFStringGetCString(d, t, sizeof t, kCFStringEncodingUTF8); printf("result %s\n", t); }
    return ok ? 0 : 1;
}
