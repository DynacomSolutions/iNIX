/* 10.INIX-753 probe: the legacy keychain API calls a consumer's keyring makes, and the CGSession dictionary. */
#include <Security/Security.h>
#include <CoreFoundation/CoreFoundation.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
extern CFDictionaryRef CGSessionCopyCurrentDictionary(void);
static void st(const char *what, OSStatus s) {
  char m[256] = "";
  CFStringRef e = SecCopyErrorMessageString(s, NULL);
  if (e) { CFStringGetCString(e, m, sizeof m, kCFStringEncodingUTF8); CFRelease(e); }
  printf("%s: %d (%s)\n", what, (int)s, m); fflush(stdout);
}
static void kcpath(const char *what, SecKeychainRef k) {
  char p[1024]; UInt32 n = sizeof p; OSStatus s = SecKeychainGetPath(k, &n, p);
  if (s) st(what, s); else printf("%s: %.*s\n", what, (int)n, p);
}
static void status(const char *what, SecKeychainRef k) {
  SecKeychainStatus v = 0; OSStatus s = SecKeychainGetStatus(k, &v);
  if (s) st(what, s); else printf("%s: unlocked=%d readable=%d writable=%d\n", what, !!(v & kSecUnlockStateStatus), !!(v & kSecReadPermStatus), !!(v & kSecWritePermStatus));
}
int main(int argc, char **argv) {
  const char *mode = argc > 1 ? argv[1] : "all";
  if (!strcmp(mode, "session") || !strcmp(mode, "all")) {
    CFDictionaryRef d = CGSessionCopyCurrentDictionary();
    if (!d) printf("session: NULL\n"); else { printf("session: %ld keys\n", (long)CFDictionaryGetCount(d)); CFShow(d); CFRelease(d); }
    fflush(stdout);
  }
  if (!strcmp(mode, "default") || !strcmp(mode, "all")) {
    SecKeychainRef k = NULL; OSStatus s = SecKeychainCopyDomainDefault(kSecPreferencesDomainUser, &k);
    if (s) st("default", s); else { kcpath("default", k); status("default status", k); }
    CFArrayRef l = NULL; s = SecKeychainCopyDomainSearchList(kSecPreferencesDomainUser, &l);
    if (s) st("search list", s); else { printf("search list: %ld\n", (long)CFArrayGetCount(l)); for (CFIndex i = 0; i < CFArrayGetCount(l); i++) kcpath(" -", (SecKeychainRef)CFArrayGetValueAtIndex(l, i)); }
    SecKeychainSetUserInteractionAllowed(false);
    UInt32 n = 0; void *pw = NULL;
    s = SecKeychainFindGenericPassword(NULL, 7, "inix753", 5, "probe", &n, &pw, NULL); st("find in default", s);
  }
  if (argc > 2 && (!strcmp(mode, "life") || !strcmp(mode, "all"))) {
    const char *path = argv[2]; SecKeychainRef k = NULL;
    unlink(path);
    OSStatus s = SecKeychainCreate(path, 4, "pw53", false, NULL, &k); st("create", s); if (s) return 1;
    kcpath("created", k); status("after create", k);
    st("lock", SecKeychainLock(k)); status("after lock", k);
    st("unlock wrong", SecKeychainUnlock(k, 3, "bad", true)); status("after wrong", k);
    st("unlock", SecKeychainUnlock(k, 4, "pw53", true)); status("after unlock", k);
    SecKeychainSettings set = { SEC_KEYCHAIN_SETTINGS_VERS1, false, false, 3600 };
    st("settings", SecKeychainSetSettings(k, &set));
    SecKeychainSettings got = { SEC_KEYCHAIN_SETTINGS_VERS1 }; s = SecKeychainCopySettings(k, &got); st("copy settings", s); printf("settings: lockOnSleep=%d useLockInterval=%d interval=%u\n", got.lockOnSleep, got.useLockInterval, (unsigned)got.lockInterval);
    SecKeychainRef old = NULL; SecKeychainCopyDomainDefault(kSecPreferencesDomainUser, &old);
    st("set default", SecKeychainSetDomainDefault(kSecPreferencesDomainUser, k));
    SecKeychainRef cur = NULL; s = SecKeychainCopyDomainDefault(kSecPreferencesDomainUser, &cur); if (s) st("default now", s); else kcpath("default now", cur);
    { CFArrayRef l = NULL; s = SecKeychainCopyDomainSearchList(kSecPreferencesDomainUser, &l);
      if (s) st("search list now", s); else { printf("search list now: %ld\n", (long)CFArrayGetCount(l)); for (CFIndex i = 0; i < CFArrayGetCount(l); i++) kcpath(" -", (SecKeychainRef)CFArrayGetValueAtIndex(l, i)); }
      l = NULL; s = SecKeychainCopySearchList(&l); if (!s) printf("effective search list: %ld\n", (long)CFArrayGetCount(l)); }
    SecKeychainItemRef it = NULL;
    st("add", SecKeychainAddGenericPassword(k, 7, "inix753", 5, "probe", 6, "secret", &it));
    st("add again", SecKeychainAddGenericPassword(k, 7, "inix753", 5, "probe", 6, "secret", NULL));
    UInt32 n = 0; void *pw = NULL; SecKeychainItemRef f = NULL;
    s = SecKeychainFindGenericPassword(k, 7, "inix753", 5, "probe", &n, &pw, &f); st("find", s); if (!s) { printf("found: %.*s\n", (int)n, (char *)pw); SecKeychainItemFreeContent(NULL, pw); }
    if (f) { st("modify", SecKeychainItemModifyAttributesAndData(f, NULL, 8, "replaced")); }
    s = SecKeychainFindGenericPassword(k, 7, "inix753", 5, "probe", &n, &pw, NULL); if (!s) { printf("found: %.*s\n", (int)n, (char *)pw); SecKeychainItemFreeContent(NULL, pw); }
    s = SecKeychainFindGenericPassword(NULL, 7, "inix753", 5, "probe", &n, &pw, NULL); st("find via default", s);
    SecKeychainSetUserInteractionAllowed(false);
    st("lock", SecKeychainLock(k)); status("after lock", k);
    s = SecKeychainFindGenericPassword(k, 7, "inix753", 5, "probe", &n, &pw, NULL); st("find locked", s);
    st("unlock", SecKeychainUnlock(k, 4, "pw53", true));
    if (f) st("delete item", SecKeychainItemDelete(f));
    s = SecKeychainFindGenericPassword(k, 7, "inix753", 5, "probe", &n, &pw, NULL); st("find deleted", s);
    if (old) st("restore default", SecKeychainSetDomainDefault(kSecPreferencesDomainUser, old));
    st("delete keychain", SecKeychainDelete(k));
    printf("file after delete: %s\n", access(path, F_OK) ? "gone" : "present");
  }
  if (argc > 2 && !strcmp(mode, "locked-ui")) {
    /* the calls of apple-native-keyring-store on a locked default keychain, with user interaction allowed (the default): what the
     * session answers when it would need the unlock dialog */
    alarm(90);
    const char *path = argv[2]; SecKeychainRef k = NULL, old = NULL;
    unlink(path);
    st("create", SecKeychainCreate(path, 4, "pw53", false, NULL, &k));
    SecKeychainCopyDomainDefault(kSecPreferencesDomainUser, &old);
    st("set default", SecKeychainSetDomainDefault(kSecPreferencesDomainUser, k));
    st("lock", SecKeychainLock(k));
    UInt32 n = 0; void *pw = NULL;
    st("add locked ui", SecKeychainAddGenericPassword(k, 7, "inix753", 5, "probe", 6, "secret", NULL));
    st("find locked ui", SecKeychainFindGenericPassword(k, 7, "inix753", 5, "probe", &n, &pw, NULL));
    st("find default locked ui", SecKeychainFindGenericPassword(NULL, 7, "inix753", 5, "probe", &n, &pw, NULL));
    st("unlock no password", SecKeychainUnlock(k, 0, NULL, false));
    if (old) st("restore default", SecKeychainSetDomainDefault(kSecPreferencesDomainUser, old));
    st("delete keychain", SecKeychainDelete(k));
  }
  if (!strcmp(mode, "default-ui")) {
    /* apple-native-keyring-store's set, get and delete on the default keychain as it is (the runner's locked login keychain), with user
     * interaction allowed: what a consumer's bare keyring check sees */
    alarm(110);
    SecKeychainRef k = NULL; OSStatus s = SecKeychainCopyDomainDefault(kSecPreferencesDomainUser, &k);
    if (s) { st("default", s); return 0; }
    kcpath("default", k); status("default status", k);
    UInt32 n = 0; void *pw = NULL; SecKeychainItemRef it = NULL;
    st("find default ui", SecKeychainFindGenericPassword(k, 7, "inix753", 5, "probe", &n, &pw, &it));
    st("add default ui", SecKeychainAddGenericPassword(k, 7, "inix753", 5, "probe", 6, "secret", &it));
    if (it) st("delete default ui", SecKeychainItemDelete(it));
  }
  return 0;
}
