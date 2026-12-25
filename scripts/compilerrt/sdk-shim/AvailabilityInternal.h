/* INIX-116: build-time shim for compiler-rt only (never shipped, never used for user code).
 * The tvOS/watchOS 27 SDKs mark fork, posix_spawn*, thread_suspend/resume/get_state and others `availability(<os>,unavailable)`.
 * Clang reports that as a hard error, and sanitizer_common/profile call them (guarded at run time by the OS, not by the headers).
 * Redefining the two platform tokens makes the attribute a no-op introduced=1.0 for these two platforms; nothing else changes. */
#include_next <AvailabilityInternal.h>
#undef __API_UNAVAILABLE_PLATFORM_watchos
#define __API_UNAVAILABLE_PLATFORM_watchos watchos,introduced=1.0
#undef __API_UNAVAILABLE_PLATFORM_tvos
#define __API_UNAVAILABLE_PLATFORM_tvos tvos,introduced=1.0
