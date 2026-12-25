// 10.INIX-731 probe: dyld's shared-cache text iteration (dyld SPI, open-source dyld_priv.h) in this process.
#include <stdio.h>
#include <stdint.h>
#include <stdbool.h>
#include <uuid/uuid.h>
struct dyld_shared_cache_dylib_text_info { uint64_t version, loadAddressUnslid, textSegmentSize; uuid_t dylibUuid; const char *path; uint64_t textSegmentOffset; };
extern bool _dyld_get_shared_cache_uuid(uuid_t uuid);
extern const void *_dyld_get_shared_cache_range(size_t *length);
extern int dyld_shared_cache_iterate_text(const uuid_t cacheUuid, void (^cb)(const struct dyld_shared_cache_dylib_text_info *));
extern int dyld_shared_cache_find_iterate_text(const uuid_t cacheUuid, const char *extra[], void (^cb)(const struct dyld_shared_cache_dylib_text_info *));
int main(void)
{
    uuid_t u; char s[40]; bool ok = _dyld_get_shared_cache_uuid(u); uuid_unparse_upper(u, s);
    size_t len = 0; const void *base = _dyld_get_shared_cache_range(&len);
    printf("uuid ok=%d %s range %p len 0x%zx\n", ok, s, base, len);
    __block int n = 0; __block const char *first = 0;
    int r = dyld_shared_cache_iterate_text(u, ^(const struct dyld_shared_cache_dylib_text_info *i) { if (!n++) first = i->path; });
    printf("iterate_text: %d, %d images, first %s\n", r, n, first ? first : "-");
    n = 0;
    r = dyld_shared_cache_find_iterate_text(u, NULL, ^(const struct dyld_shared_cache_dylib_text_info *i) { n++; });
    printf("find_iterate_text: %d, %d images\n", r, n);
    return 0;
}
