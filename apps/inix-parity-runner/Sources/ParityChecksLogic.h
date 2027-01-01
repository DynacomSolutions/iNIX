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

/* Distinct result codes for UI / JSON serialization where warn vs needs_hardware vs partial matter. */
#define PR_LOGIC_CODE_PASS           1
#define PR_LOGIC_CODE_NEEDS_HARDWARE 2
#define PR_LOGIC_CODE_PARTIAL        3
#define PR_LOGIC_CODE_WARN           4
#define PR_LOGIC_CODE_FAIL           5

/* Status values mirroring PkgCheckLogic.h (kept explicit to avoid raw enum casts). */
#define PR_LOGIC_PKG_PASS 1
#define PR_LOGIC_PKG_WARN 3
#define PR_LOGIC_PKG_FAIL 4

/* Per-tool timeout (seconds) for bounded Xcode resource compiler oracle runs. */
#define PR_XCODE_ORACLE_TIMEOUT_SECONDS 30.0

/* Canonical list of Xcode resource compiler tools probed by xcode_resource_oracles. */
#define PR_XCODE_ORACLE_TOOL_COUNT 6

/* CloudKit network unreachable exit code returned by xcrun stapler validate when offline. */
#define PR_STAPLER_OFFLINE_EXIT_CODE 68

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

/* Explicitly map PkgCheckLogic.h status integers to PR_LOGIC_CODE_* (never raw enum cast). */
static inline int PRPkgStatusToLogicCode(int pkg_status) {
    switch (pkg_status) {
        case PR_LOGIC_PKG_PASS: return PR_LOGIC_CODE_PASS;
        case PR_LOGIC_PKG_WARN: return PR_LOGIC_CODE_WARN;
        case PR_LOGIC_PKG_FAIL: return PR_LOGIC_CODE_FAIL;
    }
    return PR_LOGIC_CODE_WARN;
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

/* Case-insensitive comparison of two validated SHA-256 hex digests. */
static inline int PRLogicSHA256EqualsIgnoreCase(const char *a, const char *b) {
    if (!PRLogicIsValidSHA256Hex(a) || !PRLogicIsValidSHA256Hex(b)) return 0;
    for (size_t i = 0; i < 64; i++) {
        if (tolower((unsigned char)a[i]) != tolower((unsigned char)b[i])) {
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

/* Scan binary buffer for Apple Gatekeeper stapled ticket header magic "s8ch". */
static inline int PRLogicBufferContainsStaplerMagic(const unsigned char *buf, size_t len) {
    if (!buf || len < 4) return 0;
    for (size_t i = 0; i + 4 <= len; i++) {
        if (buf[i] == 's' && buf[i + 1] == '8' && buf[i + 2] == 'c' && buf[i + 3] == 'h') {
            return 1;
        }
    }
    return 0;
}

/* Validate strict CodeTicket file header (starts with "s8ch" at offset 0). */
static inline int PRLogicIsCodeTicketHeaderValid(const unsigned char *buf, size_t len) {
    if (!buf || len < 4) return 0;
    return (buf[0] == 's' && buf[1] == '8' && buf[2] == 'c' && buf[3] == 'h') ? 1 : 0;
}

/* Check XAR container magic ("xar!") at offset 0 for .pkg installers. */
static inline int PRLogicIsXarHeaderValid(const unsigned char *buf, size_t len) {
    if (!buf || len < 4) return 0;
    return (buf[0] == 'x' && buf[1] == 'a' && buf[2] == 'r' && buf[3] == '!') ? 1 : 0;
}

/* Check UDIF trailer magic ("koly") at end of .dmg images. */
static inline int PRLogicIsUdifTrailerValid(const unsigned char *buf, size_t len) {
    if (!buf || len < 512) return 0;
    const unsigned char *t = buf + (len - 512);
    return (t[0] == 'k' && t[1] == 'o' && t[2] == 'l' && t[3] == 'y') ? 1 : 0;
}

/* Detect missing Xcode component / Metal Toolchain errors (Xcode 26+ shim). */
static inline int PRLogicIsMissingXcodeToolchainError(const char *tool,
                                                      int exit_code,
                                                      const char *stderr_text) {
    (void)tool;
    if (exit_code == 0 || !stderr_text || !*stderr_text) return 0;
    return PRLogicContainsCaseInsensitive(stderr_text, "missing metal toolchain") ||
           PRLogicContainsCaseInsensitive(stderr_text, "cannot execute tool 'metal'") ||
           PRLogicContainsCaseInsensitive(stderr_text, "no metal toolchain") ||
           PRLogicContainsCaseInsensitive(stderr_text, "metal toolchain is not installed") ||
           PRLogicContainsCaseInsensitive(stderr_text, "unable to find utility") ||
           PRLogicContainsCaseInsensitive(stderr_text, "downloadPlatform") ||
           PRLogicContainsCaseInsensitive(stderr_text, "xcode-select: error");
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
    int has_stapled_ticket;   /* 1 if local ticket magic or stapler validate succeeded */
    int stapler_offline;      /* 1 if stapler exited 68 (CloudKit unreachable) */
    int spctl_ok;             /* 1 if spctl --assess exited 0 */
    int launch_probe_ok;      /* 1 if isolated launch/signature probe succeeded */
    int offline_pass;         /* 1 if offline ticket + spctl + probe all passed */
} PRLogicOfflineEvalResult;

/*
 * Evaluate offline stapled launch / ticket validation for gk_mac_offline.
 * - Missing target or missing xcrun/stapler tool with no local ticket ALWAYS reports
 *   yellow Needs Hardware.
 * - Local-ticket fallback applies ONLY when stapler exited 68 (CloudKit offline per
 *   inix-698) or the stapler binary is unavailable. It NEVER overrides an explicit
 *   stapler rejection (e.g. exit 65).
 * - When hardware ran on an explicit target and spctl or signature/launch probe
 *   rejected it, ALWAYS return red Fail (PARITY-INVARIANT.md §3).
 */
static inline PRLogicOfflineEvalResult PRLogicEvaluateOfflineTicket(int has_target,
                                                                    int is_explicit_target,
                                                                    int stapler_tool_missing,
                                                                    int timed_out,
                                                                    int local_ticket_found,
                                                                    int stapler_exit,
                                                                    const char *stapler_output,
                                                                    int spctl_exit,
                                                                    int launch_probe_ok) {
    PRLogicOfflineEvalResult res;
    res.code = PR_LOGIC_CODE_NEEDS_HARDWARE;
    res.needs_hardware = 1;
    res.has_stapled_ticket = local_ticket_found ? 1 : 0;
    res.stapler_offline = (stapler_exit == PR_STAPLER_OFFLINE_EXIT_CODE) ? 1 : 0;
    res.spctl_ok = (spctl_exit == 0) ? 1 : 0;
    res.launch_probe_ok = launch_probe_ok ? 1 : 0;
    res.offline_pass = 0;

    if (!has_target) {
        return res;
    }
    if (timed_out) {
        res.code = PR_LOGIC_CODE_WARN;
        res.needs_hardware = 0;
        return res;
    }

    /* Offline CloudKit case (exit 68) or missing stapler binary. */
    if (res.stapler_offline || stapler_tool_missing) {
        if (!res.has_stapled_ticket) {
            if (is_explicit_target && (!res.spctl_ok || !res.launch_probe_ok)) {
                res.code = PR_LOGIC_CODE_FAIL;
                res.needs_hardware = 0;
                return res;
            }
            res.code = PR_LOGIC_CODE_NEEDS_HARDWARE;
            res.needs_hardware = 1;
            return res;
        }
        if (res.spctl_ok && res.launch_probe_ok) {
            res.code = PR_LOGIC_CODE_PASS;
            res.needs_hardware = 0;
            res.offline_pass = 1;
            return res;
        }
        if (is_explicit_target) {
            /* Hardware ran and rejected the explicit target -> red Fail. */
            res.code = PR_LOGIC_CODE_FAIL;
            res.needs_hardware = 0;
            return res;
        }
        res.code = PR_LOGIC_CODE_NEEDS_HARDWARE;
        res.needs_hardware = 1;
        return res;
    }

    /* Online stapler ran: NEVER let local ticket bytes override an explicit rejection. */
    int stapler_ok = (stapler_exit == 0 && PRLogicStaplerOutputLooksValid(stapler_output));
    res.has_stapled_ticket = stapler_ok ? 1 : 0;

    if (stapler_ok && res.spctl_ok && res.launch_probe_ok) {
        res.code = PR_LOGIC_CODE_PASS;
        res.needs_hardware = 0;
        res.offline_pass = 1;
        return res;
    }

    if (stapler_exit == 0 && !stapler_ok) {
        res.code = PR_LOGIC_CODE_WARN;
        res.needs_hardware = 0;
        return res;
    }

    if (!is_explicit_target) {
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
    int needs_hardware;       /* 1 if tool/toolchain/reference digest missing */
    int ok;                   /* 1 if exit == 0 AND actual matched expected digest */
    int digest_matched;       /* 1 if expected_sha256 was provided and matched */
    int digest_mismatch;      /* 1 if expected_sha256 was provided and did NOT match */
    double duration_ms;       /* sanitized non-negative ms */
} PRLogicXcodeToolEval;

static inline PRLogicXcodeToolEval PRLogicEvaluateXcodeTool(const char *tool,
                                                            int tool_found,
                                                            int failed_to_launch,
                                                            int timed_out,
                                                            int exit_code,
                                                            const char *stderr_text,
                                                            const char *output_sha256,
                                                            const char *expected_sha256,
                                                            double raw_duration_ms) {
    PRLogicXcodeToolEval ev;
    ev.duration_ms = PRLogicSanitizeDurationMs(raw_duration_ms);
    ev.ok = 0;
    ev.digest_matched = 0;
    ev.digest_mismatch = 0;

    if (!tool_found || failed_to_launch) {
        ev.code = PR_LOGIC_CODE_NEEDS_HARDWARE;
        ev.needs_hardware = 1;
        return ev;
    }
    if (PRLogicIsMissingXcodeToolchainError(tool, exit_code, stderr_text)) {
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

    if (expected_sha256 && *expected_sha256) {
        if (!PRLogicIsValidSHA256Hex(expected_sha256)) {
            ev.code = PR_LOGIC_CODE_FAIL;
            ev.needs_hardware = 0;
            ev.digest_mismatch = 1;
            return ev;
        }
        if (PRLogicSHA256EqualsIgnoreCase(output_sha256, expected_sha256)) {
            ev.code = PR_LOGIC_CODE_PASS;
            ev.needs_hardware = 0;
            ev.ok = 1;
            ev.digest_matched = 1;
            return ev;
        }
        ev.code = PR_LOGIC_CODE_FAIL;
        ev.needs_hardware = 0;
        ev.digest_mismatch = 1;
        return ev;
    }

    /* Compiled cleanly, but no bundled Linux reference digest exists yet -> Partial (PARITY-INVARIANT.md §3). */
    ev.code = PR_LOGIC_CODE_PARTIAL;
    ev.needs_hardware = 0;
    return ev;
}

static inline int PRLogicAggregateOracleStatuses(const int *codes,
                                                 size_t count,
                                                 size_t *out_pass,
                                                 size_t *out_needs_hw,
                                                 size_t *out_partial,
                                                 size_t *out_warn,
                                                 size_t *out_fail) {
    size_t p = 0, nh = 0, pa = 0, w = 0, f = 0;
    if (out_pass) *out_pass = 0;
    if (out_needs_hw) *out_needs_hw = 0;
    if (out_partial) *out_partial = 0;
    if (out_warn) *out_warn = 0;
    if (out_fail) *out_fail = 0;

    if (!codes || count == 0) {
        return PR_LOGIC_CODE_NEEDS_HARDWARE;
    }

    for (size_t i = 0; i < count; i++) {
        if (codes[i] == PR_LOGIC_CODE_PASS) p++;
        else if (codes[i] == PR_LOGIC_CODE_NEEDS_HARDWARE) nh++;
        else if (codes[i] == PR_LOGIC_CODE_PARTIAL) pa++;
        else if (codes[i] == PR_LOGIC_CODE_WARN) w++;
        else f++;
    }

    if (out_pass) *out_pass = p;
    if (out_needs_hw) *out_needs_hw = nh;
    if (out_partial) *out_partial = pa;
    if (out_warn) *out_warn = w;
    if (out_fail) *out_fail = f;

    if (f > 0) return PR_LOGIC_CODE_FAIL;
    if (w > 0) return PR_LOGIC_CODE_WARN;
    if (pa > 0) return PR_LOGIC_CODE_PARTIAL;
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

/*
 * Match a host Xcode version (e.g. "26.0", "26.1", "27.1") against a manifest key
 * (e.g. "26", "27", "27.1"). Allows exact match, or treating "<major>.0" as equal
 * to "<major>". NEVER falls back "26.1" -> "26" or "27.2" -> "27".
 */
static inline int PRLogicXcodeVersionMatchesKey(const char *host_version, const char *manifest_key) {
    if (!host_version || !*host_version || !manifest_key || !*manifest_key) return 0;
    if (strcmp(host_version, manifest_key) == 0) return 1;
    size_t hlen = strlen(host_version);
    size_t klen = strlen(manifest_key);
    /* host_version == "<manifest_key>.0" */
    if (hlen == klen + 2 && strncmp(host_version, manifest_key, klen) == 0 &&
        host_version[klen] == '.' && host_version[klen + 1] == '0') {
        return 1;
    }
    /* manifest_key == "<host_version>.0" */
    if (klen == hlen + 2 && strncmp(manifest_key, host_version, hlen) == 0 &&
        manifest_key[hlen] == '.' && manifest_key[hlen + 1] == '0') {
        return 1;
    }
    return 0;
}

/*
 * Compute same-workload performance parity ratio: mac_ms / linux_ref_ms.
 * Returns -1.0 if either input is non-positive, NaN, or out of bounds.
 */
static inline double PRLogicComputePerfRatio(double mac_ms, double linux_ref_ms) {
    if (mac_ms != mac_ms || linux_ref_ms != linux_ref_ms) return -1.0;
    if (mac_ms <= 0.0 || linux_ref_ms <= 0.0) return -1.0;
    if (mac_ms > 1e15 || linux_ref_ms > 1e15) return -1.0;
    double ratio = mac_ms / linux_ref_ms;
    if (ratio != ratio || ratio <= 0.0 || ratio > 1e15) return -1.0;
    return ratio;
}

/*
 * Per PARITY-INVARIANT.md §4, Verified requires EVERY expected workload to be
 * measured AND achieve ratio = mac_ms / linux_ms >= 1.0. An aggregate total
 * ratio MUST never mask a single tool below 1:1 or a missing measurement.
 * - Non-Apple Silicon -> PR_LOGIC_CODE_NEEDS_HARDWARE
 * - Missing brand or OS version -> PR_LOGIC_CODE_WARN
 * - Any compared tool below 1:1 (tools_below_parity > 0) -> PR_LOGIC_CODE_WARN
 * - Zero expected tools or missing comparisons (compared_tools < expected_tools)
 *   -> PR_LOGIC_CODE_NEEDS_HARDWARE
 * - All expected tools compared and min_ratio >= 1.0 -> PR_LOGIC_CODE_PASS
 */
static inline int PRLogicEvaluatePerfBaseline(int is_apple_silicon,
                                              int has_brand,
                                              int has_os_version,
                                              int expected_tools,
                                              int compared_tools,
                                              int tools_below_parity,
                                              double min_ratio) {
    if (!has_os_version || !has_brand) {
        return PR_LOGIC_CODE_WARN;
    }
    if (!is_apple_silicon) {
        return PR_LOGIC_CODE_NEEDS_HARDWARE;
    }
    if (tools_below_parity > 0) {
        return PR_LOGIC_CODE_WARN;
    }
    if (expected_tools <= 0 || compared_tools != expected_tools) {
        return PR_LOGIC_CODE_NEEDS_HARDWARE;
    }
    if (min_ratio != min_ratio || min_ratio < 1.0) {
        return PR_LOGIC_CODE_WARN;
    }
    return PR_LOGIC_CODE_PASS;
}

static inline const char *PRLogicCodeToStatusKey(int code) {
    switch (code) {
        case PR_LOGIC_CODE_PASS: return "pass";
        case PR_LOGIC_CODE_NEEDS_HARDWARE: return "needs_hardware";
        case PR_LOGIC_CODE_PARTIAL: return "partial";
        case PR_LOGIC_CODE_WARN: return "warn";
        case PR_LOGIC_CODE_FAIL: return "fail";
    }
    return "warn";
}

/* ------------------------------------------------------------------------- */
/* Xcode DEVELOPER_DIR auto-detection helpers (mo-jtlhfd)                    */
/* ------------------------------------------------------------------------- */

/* Return 1 if entry name matches Xcode.app or Xcode*.app (case-sensitive prefix). */
static inline int PRLogicIsXcodeAppBundleName(const char *name) {
    if (!name || !*name) return 0;
    size_t len = strlen(name);
    if (len < 9) return 0; /* minimum "Xcode.app" */
    if (strncmp(name, "Xcode", 5) != 0) return 0;
    return (strcmp(name + len - 4, ".app") == 0) ? 1 : 0;
}

/*
 * Compare two Xcode bundle names descending, prioritizing exact "Xcode.app"
 * first, then sorting versioned "Xcode*.app" bundles descending by natural
 * numeric order with longer version tuples sorting before shorter prefixes
 * (e.g. Xcode-27.0.app before Xcode-26.5.1.app before Xcode-26.5.app,
 * Xcode-16.10.app before Xcode-16.2.app).
 */
static inline int PRLogicCompareXcodeAppNamesDesc(const char *a, const char *b) {
    if (!a && !b) return 0;
    if (!a) return 1;
    if (!b) return -1;
    int a_exact = (strcmp(a, "Xcode.app") == 0) ? 1 : 0;
    int b_exact = (strcmp(b, "Xcode.app") == 0) ? 1 : 0;
    if (a_exact != b_exact) return b_exact - a_exact;

    /* Strip trailing ".app" before comparing so "Xcode-26.5.1" > "Xcode-26.5". */
    size_t len_a = strlen(a);
    size_t len_b = strlen(b);
    if (len_a >= 4 && strcmp(a + len_a - 4, ".app") == 0) len_a -= 4;
    if (len_b >= 4 && strcmp(b + len_b - 4, ".app") == 0) len_b -= 4;

    const unsigned char *pa = (const unsigned char *)a;
    const unsigned char *pb = (const unsigned char *)b;
    const unsigned char *end_a = pa + len_a;
    const unsigned char *end_b = pb + len_b;
    while (pa < end_a && pb < end_b) {
        if (isdigit(*pa) && isdigit(*pb)) {
            /* Skip leading zeros to compare numeric magnitude. */
            const unsigned char *sa = pa;
            const unsigned char *sb = pb;
            while (sa + 1 < end_a && *sa == '0' && isdigit(sa[1])) sa++;
            while (sb + 1 < end_b && *sb == '0' && isdigit(sb[1])) sb++;
            const unsigned char *ea = sa;
            const unsigned char *eb = sb;
            while (ea < end_a && isdigit(*ea)) ea++;
            while (eb < end_b && isdigit(*eb)) eb++;
            size_t la = (size_t)(ea - sa);
            size_t lb = (size_t)(eb - sb);
            if (la != lb) return (lb > la) ? 1 : -1;
            int cmp = memcmp(sa, sb, la);
            if (cmp != 0) return -cmp; /* descending */
            /* Advance past both digit runs. */
            while (pa < end_a && isdigit(*pa)) pa++;
            while (pb < end_b && isdigit(*pb)) pb++;
            continue;
        }
        int ca = tolower(*pa);
        int cb = tolower(*pb);
        if (ca != cb) return cb - ca; /* descending */
        pa++;
        pb++;
    }
    if (pa == end_a && pb == end_b) return 0;
    /* Longer version tuple sorts first (e.g. Xcode-26.5.1 before Xcode-26.5). */
    return (pa < end_a) ? -1 : 1;
}

/*
 * Classify a DEVELOPER_DIR environment variable candidate:
 *   1: direct DEVELOPER_DIR has executable usr/bin/xcodebuild
 *   2: env_dir ends with ".app" (ignoring trailing slashes) and
 *      "<env_dir>/Contents/Developer/usr/bin/xcodebuild" is executable
 *   0: invalid
 */
static inline int PRLogicClassifyEnvDeveloperDir(const char *env_dir,
                                                 int direct_valid,
                                                 int bundle_dev_valid) {
    if (!env_dir || !*env_dir) return 0;
    if (direct_valid) return 1;
    if (!bundle_dev_valid) return 0;
    size_t len = strlen(env_dir);
    while (len > 0 && env_dir[len - 1] == '/') len--;
    if (len < 4) return 0;
    return (strncmp(env_dir + len - 4, ".app", 4) == 0) ? 2 : 0;
}

/*
 * Return the highest-priority valid Xcode DEVELOPER_DIR candidate.
 * Priority:
 *   0: env_dir (DEVELOPER_DIR) if valid
 *   1: xcode_select_dir (`xcode-select -p`) if valid
 *   2: applications_dir (pre-sorted best Xcode*.app/Contents/Developer) if valid
 * Returns NULL if no trusted candidate has an executable usr/bin/xcodebuild.
 */
static inline const char *PRLogicSelectXcodeDeveloperDir(const char *env_dir,
                                                         int env_valid,
                                                         const char *xcode_select_dir,
                                                         int xcode_select_valid,
                                                         const char *applications_dir,
                                                         int applications_valid) {
    if (env_dir && *env_dir && env_valid) return env_dir;
    if (xcode_select_dir && *xcode_select_dir && xcode_select_valid) return xcode_select_dir;
    if (applications_dir && *applications_dir && applications_valid) return applications_dir;
    return NULL;
}

#endif /* INIX_PARITY_CHECKS_LOGIC_H */
