/* 10.INIX-804: minimal CoreGraphics CGEventSourceCreate and CGEvent creation probe for darwin-run's macOS session
 * (wshost in scripts/darwinuser/session.sh). Without com.apple.windowserver.active, SkyLight retries and deadlocks
 * on its own lock. This probe exercises the calls a consumer's 29 gesture::tests rely on, with no event posting. */
#include <CoreFoundation/CoreFoundation.h>
#include <CoreGraphics/CoreGraphics.h>
#include <stdio.h>

static int fail(const char *msg)
{
    fprintf(stderr, "cgevent804: FAIL %s\n", msg);
    return 1;
}

int main(void)
{
    for (int i = 0; i < 30; i++) {
        CGEventSourceRef src = CGEventSourceCreate(kCGEventSourceStateHIDSystemState);
        if (!src) return fail("CGEventSourceCreate returned NULL");

        CGEventRef ke = CGEventCreateKeyboardEvent(src, (CGKeyCode)1, true);
        if (!ke) return fail("CGEventCreateKeyboardEvent returned NULL");
        CGEventSetFlags(ke, kCGEventFlagMaskCommand);
        if (CGEventGetIntegerValueField(ke, kCGKeyboardEventKeycode) != 1) return fail("keycode mismatch");
        if (CGEventGetFlags(ke) != kCGEventFlagMaskCommand) return fail("keyboard flags mismatch");
        if (i == 0) {
            UniChar u[4] = { 0 };
            UniCharCount ul = 0;
            CGEventKeyboardGetUnicodeString(ke, 4, &ul, u);
            if (ul != 1 || u[0] != 0x73) {
                fprintf(stderr, "cgevent804: FAIL unicode len=%lu first=0x%x (want len=1 first=0x73)\n",
                        (unsigned long)ul, ul ? (unsigned)u[0] : 0u);
                return 1;
            }
        }
        CFRelease(ke);

        CGEventRef fe = CGEventCreate(src);
        if (!fe) return fail("CGEventCreate returned NULL");
        CGEventSetType(fe, kCGEventFlagsChanged);
        CGEventSetFlags(fe, kCGEventFlagMaskAlternate);
        if (CGEventGetType(fe) != kCGEventFlagsChanged) return fail("event type mismatch");
        if (CGEventGetFlags(fe) != kCGEventFlagMaskAlternate) return fail("event flags mismatch");
        CFRelease(fe);

        CGEventRef me = CGEventCreateMouseEvent(src, kCGEventLeftMouseDown, CGPointMake(100.0, 200.0), kCGMouseButtonLeft);
        if (!me) return fail("CGEventCreateMouseEvent returned NULL");
        CGPoint loc = CGEventGetLocation(me);
        if (CGEventGetType(me) != kCGEventLeftMouseDown || loc.x != 100.0 || loc.y != 200.0) return fail("mouse event mismatch");
        CFRelease(me);

        CFRelease(src);
    }
    printf("cgevent804: ok\n");
    return 0;
}
