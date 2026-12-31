#ifndef INIX_PARITY_CHECKS_LOGIC_H
#define INIX_PARITY_CHECKS_LOGIC_H

#include <ctype.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

/*
 * Pure C99 shared decision, parsing, timing, and JSON-formatting helpers for
 * iNIX Parity Runner v1.1.0 hardware-gated checks (mo-jtlhfd).
 * Zero Objective-C / Apple framework dependencies so scripts/selftest.py can
 * compile and execute these exact functions on Linux and macOS.
 */

/* Status levels matching PRCheckStatus ordering (higher = worse). */
#define PR_LOGIC_STATUS_PASS           1
#define PR_LOGIC_STATUS_WARN           3
#define PR_LOGIC_STATUS_NEEDS_HARDWARE 3
#define PR_LOGIC_STATUS_FAIL           4

/* Distinct result codes for UI / JSON serialization where warn vs needs_hardware matter. */
#define PR_LOGIC_CODE_PASS           1
#define PR_LOGIC_CODE_NEEDS_HARDWARE 2
#define PR_LOGIC_CODE_WARN           3
#define PR_LOGIC_CODE_FAIL           4

/* Per-tool timeout (seconds) for bounded Xcode resource compiler oracle runs. */
#define PR_XCODE_ORACLE_TIMEOUT_SECONDS 30.0

/* Canonical list of Xcode resource compiler tools probed by xcode_resource_oracles. */
#define PR_XCODE_ORACLE_TOOL_COUNT 6

static inline int PRLogicContainsCaseInsensitive(const char *haystack, const char *needle) {
    if (!haystack || !needle || !*needle) return 0;
    size_t nlen = strlen(needle);
    for (const char *p = haystack; *p; p++) {
        size_t i = 0;
        while (i < nlen && p[i] &&
               tolower((unsigned char)p[i]) == tolower((unsigned char)needle[i])) {
            i++;
        }
        if (i == nlen) return 1;
    }
    return 0;
}

static inline int PRLogicWorstCode(int a, int b) {
    return b > a ? b : a;
}

/* Convert monotonic tick delta to non-negative milliseconds; returns -1.0 if invalid. */
static inline double PRLogicDurationMsFromTicks(uint64_t start_ticks,
                                                uint64_t end_ticks,
                                                uint32_t timebase_numer,
                                                uint32_t timebase_denom) {
    if (timebase_numer == 0 || timebase_denom == 0) return -1.0;
    if (end_ticks < start_ticks) return -1.0;
    uint64_t delta = end_ticks - start_ticks;
    double nanos = (double)delta * ((double)timebase_numer / (double)timebase_denom);
    double ms = nanos / 1000000.0;
    if (ms != ms || ms < 0.0 || ms > 1e15) return -1.0;
    return ms;
}

/* Sanitize a duration value for JSON output (never NaN, Inf, or negative). */
static inline double PRLogicSanitizeDurationMs(double ms) {
    if (ms != ms || ms < 0.0 || ms > 1e15) return 0.0;
    return ms;
}

/* Validate a lowercase or uppercase 64-character SHA-256 hex digest. */
static inline int PRLogicIsValidSHA256Hex(const char *hex) {
    if (!hex) return 0;
    size_t len = strlen(hex);
    if (len != 64) return 0;
    for (size_t i = 0; i < 64; i++) {
        unsigned char c = (unsigned char)hex[i];
        if (!((c >= '0' && c <= '9') ||
              (c >= 'a' && c <= 'f') ||
              (c >= 'A' && c <= 'F'))) {
            return 0;
        }
    }
    return 1;
}

/* Validate an identifier (ASCII alphanumeric, underscore, hyphen). */
static inline int PRLogicIsSafeIdentifier(const char *name) {
    if (!name || !*name) return 0;
    for (const char *p = name; *p; p++) {
        unsigned char c = (unsigned char)*p;
        if (!((c >= 'a' && c <= 'z') ||
              (c >= 'A' && c <= 'Z') ||
              (c >= '0' && c <= '9') ||
              c == '_' || c == '-')) {
            return 0;
        }
    }
    return 1;
}

/* ------------------------------------------------------------------------- */
/* Check A: gk_mac_offline (Offline Stapled Launch / Ticket Validation)      */
/* ------------------------------------------------------------------------- */

typedef enum {
    PR_OFFLINE_TARGET_NONE = 0,
    PR_OFFLINE_TARGET_APP = 1,
    PR_OFFLINE_TARGET_DMG = 2,
    PR_OFFLINE_TARGET_PKG = 3,
} PRLogicOfflineTargetKind;

static inline PRLogicOfflineTargetKind PRLogicClassifyOfflineTarget(const char *path) {
    if (!path || !*path) return PR_OFFLINE_TARGET_NONE;
    size_t len = strlen(path);
    /* Trim trailing slashes (e.g. "Foo.app/"). */
    while (len > 0 && path[len - 1] == '/') {
        len--;
    }
    if (len < 5) return PR_OFFLINE_TARGET_NONE;
    const char *dot = NULL;
    for (size_t i = len; i > 0; i--) {
        if (path[i - 1] == '/') break;
        if (path[i - 1] == '.') {
            dot = path + (i - 1);
            break;
        }
    }
    if (!dot) return PR_OFFLINE_TARGET_NONE;
    size_t elen = (size_t)((path + len) - (dot + 1));
    if (elen == 3) {
        char e0 = (char)tolower((unsigned char)dot[1]);
        char e1 = (char)tolower((unsigned char)dot[2]);
        char e2 = (char)tolower((unsigned char)dot[3]);
        if (e0 == 'a' && e1 == 'p' && e2 == 'p') return PR_OFFLINE_TARGET_APP;
        if (e0 == 'd' && e1 == 'm' && e2 == 'g') return PR_OFFLINE_TARGET_DMG;
        if (e0 == 'p' && e1 == 'k' && e2 == 'g') return PR_OFFLINE_TARGET_PKG;
    }
    return PR_OFFLINE_TARGET_NONE;
}

static inline const char *PRLogicSpctlTypeForOfflineTarget(PRLogicOfflineTargetKind kind) {
    switch (kind) {
        case PR_OFFLINE_TARGET_APP: return "execute";
        case PR_OFFLINE_TARGET_DMG: return "open";
        case PR_OFFLINE_TARGET_PKG: return "install";
        case PR_OFFLINE_TARGET_NONE: return NULL;
    }
    return NULL;
}

static inline int PRLogicStaplerOutputLooksValid(const char *output) {
    if (!output || !*output) return 0;
    return PRLogicContainsCaseInsensitive(output, "validate action worked") ||
           PRLogicContainsCaseInsensitive(output, "worked!");
}

typedef struct {
    int code;                 /* PR_LOGIC_CODE_* */
    int needs_hardware;       /* 1 if yellow Needs Hardware */
    int has_stapled_ticket;   /* 1 if stapler validate succeeded with valid output */
    int spctl_ok;             /* 1 if spctl --assess exited 0 */
    int offline_pass;         /* 1 if both stapled ticket and spctl passed */
} PRLogicOfflineEvalResult;

/*
 * Evaluate offline stapled launch / ticket validation for gk_mac_offline.
 * Missing target or unavailable xcrun/stapler/spctl tools ALWAYS report yellow
 * Needs Hardware (PR_LOGIC_CODE_NEEDS_HARDWARE), never red Fail.
 */
static inline PRLogicOfflineEvalResult PRLogicEvaluateOfflineTicket(int has_target,
                                                                    int is_explicit_target,
                                                                    int tool_unavailable,
                                                                    int timed_out,
                                                                    int stapler_exit,
                                                                    const char *stapler_output,
                                                                    int spctl_exit) {
    PRLogicOfflineEvalResult res;
    res.code = PR_LOGIC_CODE_NEEDS_HARDWARE;
    res.needs_hardware = 1;
    res.has_stapled_ticket = 0;
    res.spctl_ok = 0;
    res.offline_pass = 0;

    if (!has_target || tool_unavailable) {
        return res;
    }
    if (timed_out) {
        res.code = PR_LOGIC_CODE_WARN;
        res.needs_hardware = 0;
        return res;
    }

    int ticket_ok = (stapler_exit == 0 && PRLogicStaplerOutputLooksValid(stapler_output));
    int spctl_ok = (spctl_exit == 0);
    res.has_stapled_ticket = ticket_ok;
    res.spctl_ok = spctl_ok;

    if (ticket_ok && spctl_ok) {
        res.code = PR_LOGIC_CODE_PASS;
        res.needs_hardware = 0;
        res.offline_pass = 1;
        return res;
    }

    if (stapler_exit == 0 && !ticket_ok) {
        /* Malformed or unexpected stapler stdout/stderr when exit code was 0. */
        res.code = PR_LOGIC_CODE_WARN;
        res.needs_hardware = 0;
        return res;
    }

    if (!is_explicit_target) {
        /* Self-bundle only (e.g. ad-hoc local build with no notarised ticket stapled yet). */
        res.code = PR_LOGIC_CODE_NEEDS_HARDWARE;
        res.needs_hardware = 1;
        return res;
    }

    res.code = PR_LOGIC_CODE_FAIL;
    res.needs_hardware = 0;
    return res;
}

/* ------------------------------------------------------------------------- */
/* Check B: xcode_resource_oracles                                           */
/* ------------------------------------------------------------------------- */

typedef struct {
    int code;                 /* PR_LOGIC_CODE_* */
    int needs_hardware;       /* 1 if tool unavailable on host */
    int ok;                   /* 1 if compile exited 0 and produced valid digest */
    double duration_ms;       /* sanitized non-negative ms */
} PRLogicXcodeToolEval;

static inline PRLogicXcodeToolEval PRLogicEvaluateXcodeTool(int tool_found,
                                                            int failed_to_launch,
                                                            int timed_out,
                                                            int exit_code,
                                                            const char *output_sha256,
                                                            double raw_duration_ms) {
    PRLogicXcodeToolEval ev;
    ev.duration_ms = PRLogicSanitizeDurationMs(raw_duration_ms);
    ev.ok = 0;

    if (!tool_found || failed_to_launch) {
        ev.code = PR_LOGIC_CODE_NEEDS_HARDWARE;
        ev.needs_hardware = 1;
        return ev;
    }
    if (timed_out) {
        ev.code = PR_LOGIC_CODE_WARN;
        ev.needs_hardware = 0;
        return ev;
    }
    if (exit_code != 0 || !PRLogicIsValidSHA256Hex(output_sha256)) {
        ev.code = PR_LOGIC_CODE_FAIL;
        ev.needs_hardware = 0;
        return ev;
    }
    ev.code = PR_LOGIC_CODE_PASS;
    ev.needs_hardware = 0;
    ev.ok = 1;
    return ev;
}

static inline int PRLogicAggregateOracleStatuses(const int *codes,
                                                 size_t count,
                                                 size_t *out_pass,
                                                 size_t *out_needs_hw,
                                                 size_t *out_warn,
                                                 size_t *out_fail) {
    size_t p = 0, nh = 0, w = 0, f = 0;
    if (out_pass) *out_pass = 0;
    if (out_needs_hw) *out_needs_hw = 0;
    if (out_warn) *out_warn = 0;
    if (out_fail) *out_fail = 0;

    if (!codes || count == 0) {
        return PR_LOGIC_CODE_NEEDS_HARDWARE;
    }

    for (size_t i = 0; i < count; i++) {
        if (codes[i] == PR_LOGIC_CODE_PASS) p++;
        else if (codes[i] == PR_LOGIC_CODE_NEEDS_HARDWARE) nh++;
        else if (codes[i] == PR_LOGIC_CODE_WARN) w++;
        else f++;
    }

    if (out_pass) *out_pass = p;
    if (out_needs_hw) *out_needs_hw = nh;
    if (out_warn) *out_warn = w;
    if (out_fail) *out_fail = f;

    if (f > 0) return PR_LOGIC_CODE_FAIL;
    if (w > 0) return PR_LOGIC_CODE_WARN;
    if (nh > 0) return PR_LOGIC_CODE_NEEDS_HARDWARE;
    return PR_LOGIC_CODE_PASS;
}

/* Format a single oracle tool result as a validated JSON object. Returns 1 on success. */
static inline int PRLogicFormatOracleToolJSON(char *buf,
                                              size_t buf_size,
                                              const char *tool,
                                              const char *status,
                                              int exit_code,
                                              double duration_ms,
                                              const char *sha256_hex) {
    if (!buf || buf_size == 0) return 0;
    if (!PRLogicIsSafeIdentifier(tool) || !PRLogicIsSafeIdentifier(status)) return 0;

    double clean_ms = PRLogicSanitizeDurationMs(duration_ms);
    int n = 0;
    if (sha256_hex && PRLogicIsValidSHA256Hex(sha256_hex)) {
        n = snprintf(buf,
                     buf_size,
                     "{\"tool\":\"%s\",\"status\":\"%s\",\"exitCode\":%d,\"duration_ms\":%.3f,\"sha256\":\"%s\"}",
                     tool,
                     status,
                     exit_code,
                     clean_ms,
                     sha256_hex);
    } else {
        n = snprintf(buf,
                     buf_size,
                     "{\"tool\":\"%s\",\"status\":\"%s\",\"exitCode\":%d,\"duration_ms\":%.3f,\"sha256\":null}",
                     tool,
                     status,
                     exit_code,
                     clean_ms);
    }
    return (n > 0 && (size_t)n < buf_size) ? 1 : 0;
}

/* ------------------------------------------------------------------------- */
/* Check C: perf_baseline (>= 1:1 Native Apple Silicon Timing Baseline)      */
/* ------------------------------------------------------------------------- */

static inline int PRLogicHostIsAppleSilicon(const char *uname_m, const char *brand_string) {
    if (uname_m && strcmp(uname_m, "arm64") == 0) {
        return 1;
    }
    if (brand_string && PRLogicContainsCaseInsensitive(brand_string, "Apple")) {
        return 1;
    }
    return 0;
}

static inline int PRLogicEvaluatePerfBaseline(int is_apple_silicon,
                                              int has_brand,
                                              int has_os_version,
                                              double raw_total_duration_ms,
                                              size_t recorded_checks) {
    if (raw_total_duration_ms != raw_total_duration_ms ||
        raw_total_duration_ms < 0.0 ||
        raw_total_duration_ms > 1e15) {
        return PR_LOGIC_CODE_WARN;
    }
    if (recorded_checks == 0 || !has_os_version) {
        return PR_LOGIC_CODE_WARN;
    }
    if (!is_apple_silicon) {
        return PR_LOGIC_CODE_NEEDS_HARDWARE;
    }
    if (!has_brand) {
        return PR_LOGIC_CODE_WARN;
    }
    return PR_LOGIC_CODE_PASS;
}

static inline const char *PRLogicCodeToStatusKey(int code) {
    switch (code) {
        case PR_LOGIC_CODE_PASS: return "pass";
        case PR_LOGIC_CODE_NEEDS_HARDWARE: return "needs_hardware";
        case PR_LOGIC_CODE_WARN: return "warn";
        case PR_LOGIC_CODE_FAIL: return "fail";
    }
    return "warn";
}

#endif /* INIX_PARITY_CHECKS_LOGIC_H */
