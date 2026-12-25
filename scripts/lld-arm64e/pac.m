// 7.INIX-206: pointer-authentication fixture. One object, linked by the patched ld64.lld and by Apple ld, then compared word by word (scripts/lld-arm64e/pac_compare.py).
#import <Foundation/Foundation.h>
#include <ptrauth.h>
#include <string.h>

typedef int (*fn_t)(int);
static int twice(int x) { return x * 2; }
int pac_exported(int x) { return x + 1; }
static int val;

// IA key, diversity 0 (the default for a function pointer)
fn_t g_plain = twice;
// IA key, constant diversity
fn_t __ptrauth(ptrauth_key_function_pointer, 0, 0x1234) g_div = twice;
// IA key with address diversity, in a struct next to an unsigned-diversity pointer
struct S { fn_t __ptrauth(ptrauth_key_function_pointer, 1, 0x4321) a; fn_t b; } g_addr = { twice, pac_exported };
// DA and DB data keys, constant and address diversity
int *__ptrauth(ptrauth_key_process_independent_data, 0, 0x55) g_da = &val;
int *__ptrauth(ptrauth_key_process_dependent_data, 1, 0x66) g_db = &val;
// authenticated pointer to a symbol of another image: an auth bind
size_t (*g_imp)(const char *) = strlen;
size_t (*__ptrauth(ptrauth_key_function_pointer, 1, 0x77) g_imp_addr)(const char *) = strlen;
// authenticated pointer to a cfstring and an array of them
NSString *g_str = @"pac";
NSString *const g_strs[2] = {@"one", @"two"};

@interface Pac : NSObject
- (int)run:(int)x;
@end
@implementation Pac
- (int)run:(int)x { return g_plain(x) + g_div(x) + g_addr.a(x) + g_addr.b(x) + (int)g_imp("abc") + (int)g_imp_addr("de") + (g_da ? 1 : 0) + (g_db ? 1 : 0); }
@end

int main(void) {
  @autoreleasepool {
    Pac *p = [Pac new];
    int r = [p run:3];
    NSLog(@"%@ %@ %d", g_str, g_strs[1], r);
    return r == 0;
  }
}
