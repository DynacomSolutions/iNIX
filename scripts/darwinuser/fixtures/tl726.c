// 10.INIX-726: Gatekeeper app translocation without a GUI. Calls the SecTranslocate entry points that Security.framework exports
// (SDK Security.tbd) with the C signatures of Apple's published libsecurity_translocate (SecTranslocate.h), on the app at argv[1].
// The same binary runs on the Mac (oracle) and under dxrun. Prints one "name: value" line per call; the translocated path is
// printed with its random component as <UUID> on a second line, so the two hosts can be compared.
//   tl726 APP        # APP should carry com.apple.quarantine
#include <CoreFoundation/CoreFoundation.h>
#include <stdio.h>
#include <string.h>
#include <sys/mount.h>
#include <dirent.h>

extern Boolean SecTranslocateURLShouldRunTranslocated(CFURLRef path, bool *shouldTranslocate, CFErrorRef *error);
extern CFURLRef SecTranslocateCreateSecureDirectoryForURL(CFURLRef pathToTranslocate, CFURLRef destinationPath, CFErrorRef *error);
extern Boolean SecTranslocateIsTranslocatedURL(CFURLRef path, bool *isTranslocated, CFErrorRef *error);
extern CFURLRef SecTranslocateCreateOriginalPathForURL(CFURLRef translocatedPath, CFErrorRef *error);
extern Boolean SecTranslocateDeleteSecureDirectory(CFURLRef translocatedPath, CFErrorRef *error);

static void err(const char *what, CFErrorRef e)
{
    if (!e) { printf("%s error: (none)\n", what); return; }
    char b[512] = "";
    CFStringRef d = CFErrorCopyDescription(e);
    if (d) { CFStringGetCString(d, b, sizeof b, kCFStringEncodingUTF8); CFRelease(d); }
    printf("%s error: domain code %ld: %s\n", what, (long)CFErrorGetCode(e), b);
    CFRelease(e);
}

static void path(const char *what, CFURLRef u, char *out, size_t n)
{
    out[0] = 0;
    if (u) CFURLGetFileSystemRepresentation(u, true, (UInt8 *)out, (CFIndex)n);
    printf("%s: %s\n", what, u ? out : "(null)");
}

int main(int argc, char **argv)
{
    if (argc < 2) { fprintf(stderr, "usage: tl726 APP\n"); return 2; }
    CFURLRef app = CFURLCreateFromFileSystemRepresentation(NULL, (const UInt8 *)argv[1], (CFIndex)strlen(argv[1]), true);
    CFErrorRef e = NULL; bool b = false;
    Boolean ok = SecTranslocateURLShouldRunTranslocated(app, &b, &e);
    printf("should run translocated: ok=%d value=%d\n", ok, b); if (!ok) err("should run translocated", e);
    e = NULL;
    CFURLRef t = SecTranslocateCreateSecureDirectoryForURL(app, NULL, &e);
    char tp[1024]; path("translocated", t, tp, sizeof tp);
    if (!t) { err("create secure directory", e); return 1; }
    // the random component: .../AppTranslocation/<UUID>/d/NAME.app
    char shape[1024]; snprintf(shape, sizeof shape, "%s", tp);
    char *a = strstr(shape, "/AppTranslocation/");
    if (a) { char *u = a + strlen("/AppTranslocation/"), *s = strchr(u, '/'); if (s) { memmove(u + 6, s, strlen(s) + 1); memcpy(u, "<UUID>", 6); } }
    printf("translocated shape: %s\n", shape);
    struct statfs sf;
    char mp[1024]; snprintf(mp, sizeof mp, "%s", tp); char *sl = strrchr(mp, '/'); if (sl) *sl = 0;
    if (statfs(mp, &sf) == 0) printf("mount: type %s, read-only %d, from %s\n", sf.f_fstypename, !!(sf.f_flags & MNT_RDONLY), sf.f_mntfromname);
    else perror("statfs");
    e = NULL; b = false; ok = SecTranslocateIsTranslocatedURL(t, &b, &e);
    printf("is translocated: ok=%d value=%d\n", ok, b); if (!ok) err("is translocated", e);
    e = NULL; CFURLRef o = SecTranslocateCreateOriginalPathForURL(t, &e);
    char op[1024]; path("original", o, op, sizeof op); if (!o) err("original", e);
    printf("original is the argument: %d\n", o && !strcmp(op, argv[1]));
    char ip[1100]; snprintf(ip, sizeof ip, "%s/Contents", tp);
    DIR *d = opendir(ip); int nent = 0;
    if (d) { struct dirent *x; while ((x = readdir(d))) if (x->d_name[0] != '.') nent++; closedir(d); }
    printf("translocated Contents entries: %d\n", nent);
    char probe[1100]; snprintf(probe, sizeof probe, "%s/Contents/inix726", tp);
    FILE *w = fopen(probe, "w"); printf("write inside translocated copy: %s\n", w ? "allowed" : "refused"); if (w) { fclose(w); remove(probe); }
    if (argc > 2 && !strcmp(argv[2], "keep")) return 0;
    e = NULL; ok = SecTranslocateDeleteSecureDirectory(t, &e);
    printf("delete secure directory: ok=%d\n", ok); if (!ok) err("delete", e);
    return 0;
}
