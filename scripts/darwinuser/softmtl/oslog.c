/* 10.INIX-692: INIX_SOFTMTL_OSLOG=1 copies every os_log call of the process to stderr (part of softmtl.dylib).
 *
 * Under dxrun there is no logd, so os_log messages are lost; on a Mac they go to the unified log. With this switch each call to the
 * os_log entry points of <os/log.h> (_os_log_impl, _os_log_error_impl, _os_log_fault_impl, _os_log_debug_impl) also prints its format
 * string and the scalar and C-string arguments of the encoded argument buffer, then goes on to the real call. INIX_SOFTMTL_OSLOG_BT=TEXT
 * adds the caller frames (backtrace_symbols) for messages whose format contains TEXT. Off by default; nothing changes when unset.
 */
#include <os/log.h>
#include <execinfo.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int on = -1;

static void copy(const char *kind, os_log_type_t t, const char *fmt, const uint8_t *buf, uint32_t size)
{
    if (on < 0) { const char *v = getenv("INIX_SOFTMTL_OSLOG"); on = v && *v == '1'; }
    if (!on) return;
    char s[2400]; int n = snprintf(s, sizeof s, "oslog %s %d: %s |", kind, (int)t, fmt ? fmt : "(null)");
    /* the argument buffer: a summary byte, an item count, then per item a descriptor byte, a size byte and the data */
    if (buf && size >= 2) {
        uint32_t i = 2;
        for (int a = 0; a < buf[1] && i + 2 <= size && n < 2000; a++) {
            uint8_t d = buf[i], z = buf[i + 1]; i += 2;
            if (z == 4 && i + 4 <= size) { int v; memcpy(&v, buf + i, 4); n += snprintf(s + n, sizeof s - n, " %d", v); }
            else if (z == 8 && i + 8 <= size) {
                long long v; memcpy(&v, buf + i, 8);
                if ((d >> 4) == 2 && v) n += snprintf(s + n, sizeof s - n, " '%.1000s'", (const char *)(intptr_t)v);
                else n += snprintf(s + n, sizeof s - n, " 0x%llx", v);
            }
            i += z;
        }
    }
    fprintf(stderr, "%s\n", s);
    const char *w = getenv("INIX_SOFTMTL_OSLOG_BT");
    if (w && fmt && strstr(fmt, w)) { void *f[20]; int k = backtrace(f, 20); backtrace_symbols_fd(f, k, 2); }
}

static void log_impl(void *dso, os_log_t l, os_log_type_t t, const char *f, uint8_t *b, uint32_t z) { copy("i", t, f, b, z); _os_log_impl(dso, l, t, f, b, z); }
static void log_error(void *dso, os_log_t l, os_log_type_t t, const char *f, uint8_t *b, uint32_t z) { copy("e", t, f, b, z); _os_log_error_impl(dso, l, t, f, b, z); }
static void log_fault(void *dso, os_log_t l, os_log_type_t t, const char *f, uint8_t *b, uint32_t z) { copy("f", t, f, b, z); _os_log_fault_impl(dso, l, t, f, b, z); }
static void log_debug(void *dso, os_log_t l, os_log_type_t t, const char *f, uint8_t *b, uint32_t z) { copy("d", t, f, b, z); _os_log_debug_impl(dso, l, t, f, b, z); }

__attribute__((used, section("__DATA,__interpose"))) static const struct { const void *replacement, *replacee; } oslog_interpose[] = {
    { (const void *)log_impl, (const void *)_os_log_impl },
    { (const void *)log_error, (const void *)_os_log_error_impl },
    { (const void *)log_fault, (const void *)_os_log_fault_impl },
    { (const void *)log_debug, (const void *)_os_log_debug_impl },
};
