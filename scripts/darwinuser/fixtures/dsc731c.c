// 10.INIX-731 probe: dyld introspection (open-source dyld_introspection.h), reading the shared cache's image text as a harvester would.
#include <stdio.h>
#include <stdint.h>
#include <stdbool.h>
#include <uuid/uuid.h>
typedef struct dyld_shared_cache_s *dyld_shared_cache_t;
typedef struct dyld_image_s *dyld_image_t;
extern void dyld_for_each_installed_shared_cache(void (^block)(dyld_shared_cache_t cache));
extern void dyld_shared_cache_for_each_image(dyld_shared_cache_t cache, void (^block)(dyld_image_t image));
extern void dyld_shared_cache_for_each_file(dyld_shared_cache_t cache, void (^block)(const char *file_path));
extern bool dyld_shared_cache_pin_mapping(dyld_shared_cache_t cache);
extern void dyld_shared_cache_unpin_mapping(dyld_shared_cache_t cache);
extern uint64_t dyld_shared_cache_get_base_address(dyld_shared_cache_t cache);
extern uint64_t dyld_shared_cache_get_mapped_size(dyld_shared_cache_t cache);
extern bool dyld_shared_cache_is_mapped_private(dyld_shared_cache_t cache);
extern const char *dyld_image_get_installname(dyld_image_t image);
extern bool dyld_image_content_for_segment(dyld_image_t image, const char *segmentName, void (^contentReader)(const void *content, uint64_t vmAddr, uint64_t vmSize));
extern bool dyld_image_content_for_section(dyld_image_t image, const char *segmentName, const char *sectionName, void (^contentReader)(const void *content, uint64_t vmAddr, uint64_t vmSize));
int main(void)
{
    dyld_for_each_installed_shared_cache(^(dyld_shared_cache_t c) {
        printf("base 0x%llx size 0x%llx private %d\n", dyld_shared_cache_get_base_address(c), dyld_shared_cache_get_mapped_size(c), dyld_shared_cache_is_mapped_private(c));
        __block int files = 0; dyld_shared_cache_for_each_file(c, ^(const char *p) { if (!files++) printf("file %s\n", p); });
        printf("files %d\n", files);
        printf("pin %d\n", dyld_shared_cache_pin_mapping(c));
        __block int n = 0, seg = 0, sect = 0; __block uint64_t bytes = 0;
        dyld_shared_cache_for_each_image(c, ^(dyld_image_t i) {
            n++;
            if (dyld_image_content_for_segment(i, "__TEXT", ^(const void *p, uint64_t a, uint64_t s) { (void)p; (void)a; bytes += s; })) seg++;
            if (dyld_image_content_for_section(i, "__TEXT", "__cstring", ^(const void *p, uint64_t a, uint64_t s) { (void)p; (void)a; (void)s; })) sect++;
            if (n == 1) printf("first %s\n", dyld_image_get_installname(i));
        });
        printf("images %d, __TEXT read %d (0x%llx bytes), __cstring read %d\n", n, seg, bytes, sect);
        dyld_shared_cache_unpin_mapping(c);
    });
    return 0;
}
