// 10.INIX-731 probe: dyld introspection (open-source dyld_introspection.h): the installed shared caches and their UUIDs.
#include <stdio.h>
#include <stdbool.h>
#include <uuid/uuid.h>
typedef struct dyld_shared_cache_s *dyld_shared_cache_t;
typedef struct dyld_image_s *dyld_image_t;
extern void dyld_for_each_installed_shared_cache(void (^block)(dyld_shared_cache_t cache));
extern void dyld_for_each_installed_shared_cache_with_system_path(const char *rootPath, void (^block)(dyld_shared_cache_t cache));
extern bool dyld_shared_cache_for_file(const char *filePath, void (^block)(dyld_shared_cache_t cache));
extern void dyld_shared_cache_copy_uuid(dyld_shared_cache_t cache, uuid_t *uuid);
extern void dyld_shared_cache_for_each_image(dyld_shared_cache_t cache, void (^block)(dyld_image_t image));
static void show(const char *tag, dyld_shared_cache_t c)
{
    uuid_t u; char s[40]; dyld_shared_cache_copy_uuid(c, &u); uuid_unparse_upper(u, s);
    __block int n = 0; dyld_shared_cache_for_each_image(c, ^(dyld_image_t i) { (void)i; n++; });
    printf("%s: %s, %d images\n", tag, s, n);
}
int main(int argc, char **argv)
{
    __block int k = 0;
    dyld_for_each_installed_shared_cache(^(dyld_shared_cache_t c) { k++; show("installed", c); });
    printf("installed caches: %d\n", k); k = 0;
    dyld_for_each_installed_shared_cache_with_system_path("/", ^(dyld_shared_cache_t c) { k++; show("installed(/)", c); });
    printf("installed caches (/): %d\n", k);
    for (int i = 1; i < argc; i++) { bool r = dyld_shared_cache_for_file(argv[i], ^(dyld_shared_cache_t c) { show(argv[i], c); }); printf("for_file %s: %d\n", argv[i], r); }
    return 0;
}
