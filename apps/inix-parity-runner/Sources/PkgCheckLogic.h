#ifndef INIX_PKG_CHECK_LOGIC_H
#define INIX_PKG_CHECK_LOGIC_H

#include <ctype.h>
#include <stddef.h>
#include <string.h>

/* Status levels matching PRCheckStatus ordering (higher = worse). */
#define PR_PKG_STATUS_PASS 1
#define PR_PKG_STATUS_WARN 3
#define PR_PKG_STATUS_FAIL 4

/* Hard cap on auto-discovered .pkg targets so unbounded directories cannot stall the runner. */
#define PR_MAX_DISCOVERED_PKG_TARGETS 4

static inline int PRPkgWorstStatus(int a, int b) {
    return b > a ? b : a;
}

static inline int PRPkgContainsCaseInsensitive(const char *haystack, const char *needle) {
    if (!haystack || !needle || !*needle) return 0;
    size_t nlen = strlen(needle);
    for (const char *p = haystack; *p; p++) {
        size_t i = 0;
        while (i < nlen && p[i] && tolower((unsigned char)p[i]) == tolower((unsigned char)needle[i])) {
            i++;
        }
        if (i == nlen) return 1;
    }
    return 0;
}

static inline int PRPkgHasExtension(const char *name, const char *ext) {
    if (!name || !ext) return 0;
    size_t nlen = strlen(name);
    size_t elen = strlen(ext);
    if (nlen <= elen + 1 || name[nlen - elen - 1] != '.') return 0;
    for (size_t i = 0; i < elen; i++) {
        if (tolower((unsigned char)name[nlen - elen + i]) != tolower((unsigned char)ext[i])) {
            return 0;
        }
    }
    return 1;
}

static inline int PRIsAdjacentPkgCandidate(const char *filename) {
    if (!filename || !PRPkgHasExtension(filename, "pkg")) return 0;
    return PRPkgContainsCaseInsensitive(filename, "inix") ||
           PRPkgContainsCaseInsensitive(filename, "parity");
}

static inline int PRPkgSignatureMatchesTeamID(const char *pkgutil_output, const char *expected_team_id) {
    if (!pkgutil_output || !expected_team_id || !*expected_team_id) return 0;
    return strstr(pkgutil_output, expected_team_id) != NULL;
}

typedef struct {
    int status;
    int team_id_ok;
    int needs_hardware;
    int run_quarantined_spctl;
    int quarantine_probe_ok;
} PRPkgEvalResult;

/* Evaluate one .pkg target's Gatekeeper status and fail-closed quarantine probe decision. */
static inline PRPkgEvalResult PRPkgEvaluateResult(int pkgutil_exit,
                                                  const char *pkgutil_output,
                                                  const char *expected_team_id,
                                                  int spctl_exit,
                                                  int run_quarantine_probe,
                                                  int ditto_exit,
                                                  int xattr_exit,
                                                  int qspctl_exit) {
    PRPkgEvalResult res;
    res.status = PR_PKG_STATUS_PASS;
    res.team_id_ok = 0;
    res.needs_hardware = 0;
    res.run_quarantined_spctl = 0;
    res.quarantine_probe_ok = 1;

    if (pkgutil_exit != 0) {
        res.status = PRPkgWorstStatus(res.status, PR_PKG_STATUS_FAIL);
    } else if (expected_team_id && *expected_team_id) {
        if (PRPkgSignatureMatchesTeamID(pkgutil_output, expected_team_id)) {
            res.team_id_ok = 1;
        } else {
            res.status = PRPkgWorstStatus(res.status, PR_PKG_STATUS_WARN);
            res.needs_hardware = 1;
        }
    } else {
        /* No expected Team ID available (e.g. ad-hoc dev build): keep Needs Hardware (Warn). */
        res.status = PRPkgWorstStatus(res.status, PR_PKG_STATUS_WARN);
        res.needs_hardware = 1;
    }

    if (spctl_exit != 0) {
        res.status = PRPkgWorstStatus(res.status, PR_PKG_STATUS_WARN);
    }

    if (run_quarantine_probe) {
        if (ditto_exit != 0 || xattr_exit != 0) {
            /* Fail closed: never run spctl on a missing or unquarantined copy. */
            res.run_quarantined_spctl = 0;
            res.quarantine_probe_ok = 0;
            res.status = PRPkgWorstStatus(res.status, PR_PKG_STATUS_WARN);
        } else {
            res.run_quarantined_spctl = 1;
            if (qspctl_exit != 0) {
                res.quarantine_probe_ok = 0;
                res.status = PRPkgWorstStatus(res.status, PR_PKG_STATUS_WARN);
            }
        }
    }

    return res;
}

/* Melted-in-iron rule: missing .pkg target is yellow (Warn / Needs Hardware), never red (Fail). */
static inline int PRPkgApplyMissingTargetRule(int current_status, int saw_installer) {
    if (!saw_installer) {
        return PRPkgWorstStatus(current_status, PR_PKG_STATUS_WARN);
    }
    return current_status;
}

#endif /* INIX_PKG_CHECK_LOGIC_H */
