/* 12.INIX-693 probe: libquarantine's view of a file, through the public C entry points libSystem exports.
 *   qtn693 get PATH          init_with_path, then the return code, flags, agent and serialised form
 *   qtn693 set PATH TEXT     init_with_data(TEXT), apply_to_path
 * Build: clang --target=arm64-apple-macos15.0 -isysroot $SDK -fuse-ld=lld -O1 -o qtn693 qtn693.c */
#include <stdio.h>
#include <string.h>
#include <stdint.h>
typedef struct _qtn_file_s *qtn_file_t;
qtn_file_t _qtn_file_alloc(void);
void _qtn_file_free(qtn_file_t);
int _qtn_file_init_with_path(qtn_file_t, const char *);
int _qtn_file_init_with_data(qtn_file_t, const void *, size_t);
int _qtn_file_to_data(qtn_file_t, void *, size_t *);
uint32_t _qtn_file_get_flags(qtn_file_t);
const char *_qtn_file_get_metadata(qtn_file_t);
int _qtn_file_apply_to_path(qtn_file_t, const char *);
int main(int argc, char **argv) {
    if (argc < 3) return 2;
    qtn_file_t q = _qtn_file_alloc(); int r;
    if (!strcmp(argv[1], "set") && argc == 4) {
        r = _qtn_file_init_with_data(q, argv[3], strlen(argv[3])); printf("init_with_data %d\n", r);
        r = _qtn_file_apply_to_path(q, argv[2]); printf("apply_to_path %d\n", r);
        return r ? 1 : 0;
    }
    r = _qtn_file_init_with_path(q, argv[2]); printf("init_with_path %d\n", r);
    if (r) return 1;
    char b[4096]; size_t n = sizeof b - 1;
    printf("flags 0x%x\n", _qtn_file_get_flags(q));
    r = _qtn_file_to_data(q, b, &n); if (!r) { b[n] = 0; printf("data %s\n", b); } else printf("to_data %d\n", r);
    return 0;
}
