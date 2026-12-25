// 14.INIX-814: ask the system JavaScriptCore whether it compiles JIT code under dxrun. Options are set through JSC::Options::setOption (exported)
// before the first VM: reportTotalCompileTimes on, then a hot loop, then JSC::JIT::totalCompileTime(). argv[1] "nojit" sets useJIT=false.
#import <Foundation/Foundation.h>
#import <JavaScriptCore/JavaScriptCore.h>
#include <string.h>
#include <time.h>
extern bool jsc_setOption(const char *, bool) __asm("__ZN3JSC7Options9setOptionEPKcb");
extern void jsc_dumpOptions(void) __asm("__ZN3JSC7Options18executeDumpOptionsEv");
extern double jsc_totalCompileTime(void) __asm("__ZN3JSC3JIT16totalCompileTimeEv");
// WTF::ScopedLambda<void()>: { void (*impl)(void *arg); void *arg; }, passed by reference (WTF/ScopedLambda.h)
struct scoped_lambda { void (*impl)(void *); void *arg; };
extern void jsc_initializeWith(const struct scoped_lambda *) __asm("__ZN3JSC34initializeWithOptionsCustomizationERKN3WTF12ScopedLambdaIFvvEEE");
static int g_nojit;
static void customize(void *arg) {
    (void)arg;
    printf("jit: set reportTotalCompileTimes %d\n", jsc_setOption("reportTotalCompileTimes=true", true));
    if (g_nojit) printf("jit: set useJIT=false %d\n", jsc_setOption("useJIT=false", true));
    printf("jit: set dumpOptions %d\n", jsc_setOption("dumpOptions=1", true)); fflush(stdout);
}
int main(int argc, char **argv) {
    @autoreleasepool {
        g_nojit = argc > 1 && !strcmp(argv[1], "nojit");
        struct scoped_lambda l = { customize, 0 }; jsc_initializeWith(&l); fflush(stderr);
        JSContext *c = [JSContext new];
        struct timespec a, b; clock_gettime(CLOCK_MONOTONIC, &a);
        JSValue *v = [c evaluateScript:@"function f(n){let s=0;for(let i=0;i<n;i++){s=(s+i*7)%1000003;}return s;} let r=0; for(let k=0;k<40;k++) r=f(200000); r"];
        clock_gettime(CLOCK_MONOTONIC, &b);
        printf("jit: result %s ms %ld totalCompileTime %.6f s\n", v.toString.UTF8String, (long)((b.tv_sec - a.tv_sec) * 1000 + (b.tv_nsec - a.tv_nsec) / 1000000), jsc_totalCompileTime());
    }
    return 0;
}
