#ifndef INIX_RELEASE_TARGETS_LOGIC_H
#define INIX_RELEASE_TARGETS_LOGIC_H

#include <ctype.h>
#include <stddef.h>
#include <string.h>

/*
 * Pure C99 helpers for GitHub Releases target matching, strict URL/filename/tag
 * validation, SHA256SUMS parsing, and multi-target ordering/deduplication
 * (Wave 4E, mo-jtlhfd). Zero Objective-C / Apple dependencies.
 */

static inline int PRRelStartsWith(const char *str, const char *prefix) {
    if (!str || !prefix) return 0;
    size_t plen = strlen(prefix);
    return strncmp(str, prefix, plen) == 0 ? 1 : 0;
}

static inline int PRRelEndsWith(const char *str, const char *suffix) {
    if (!str || !suffix) return 0;
    size_t slen = strlen(str);
    size_t xlen = strlen(suffix);
    if (xlen == 0 || slen < xlen) return 0;
    return strcmp(str + (slen - xlen), suffix) == 0 ? 1 : 0;
}

static inline int PRRelContainsDotDot(const char *str) {
    if (!str) return 0;
    return strstr(str, "..") != NULL ? 1 : 0;
}

static inline int PRRelIsSafeAssetFilename(const char *name) {
    if (!name || !*name) return 0;
    size_t len = strlen(name);
    if (len > 255) return 0;
    if (strcmp(name, ".") == 0 || strcmp(name, "..") == 0) return 0;
    if (name[0] == '-') return 0;
    if (PRRelContainsDotDot(name)) return 0;
    for (size_t i = 0; i < len; i++) {
        unsigned char c = (unsigned char)name[i];
        int ok = ((c >= 'A' && c <= 'Z') ||
                  (c >= 'a' && c <= 'z') ||
                  (c >= '0' && c <= '9') ||
                  c == '.' || c == '_' || c == '+' || c == '-');
        if (!ok) {
            return 0;
        }
    }
    return 1;
}

static inline int PRRelIsSafeTagName(const char *tag) {
    if (!tag || !*tag) return 0;
    size_t len = strlen(tag);
    if (len > 128) return 0;
    if (tag[0] == '-' || tag[0] == '.') return 0;
    if (PRRelContainsDotDot(tag)) return 0;
    for (size_t i = 0; i < len; i++) {
        unsigned char c = (unsigned char)tag[i];
        int ok = ((c >= 'a' && c <= 'z') ||
                  (c >= 'A' && c <= 'Z') ||
                  (c >= '0' && c <= '9') ||
                  c == '.' || c == '_' || c == '-');
        if (!ok) return 0;
    }
    return 1;
}

static inline int PRRelIsAllowedKind(const char *kind) {
    if (!kind || !*kind) return 0;
    return (strcmp(kind, "pkg") == 0 ||
            strcmp(kind, "dmg") == 0 ||
            strcmp(kind, "app") == 0 ||
            strcmp(kind, "zip") == 0) ? 1 : 0;
}

/* Extract lowercase host, optional port, and path from an https:// URL. Rejects userinfo and non-443 ports. */
static inline int PRRelParseStrictHTTPS(const char *url,
                                        char *out_host,
                                        size_t host_size,
                                        const char **out_path) {
    if (!url || !out_host || host_size < 2 || !out_path) return 0;
    if (strlen(url) < 9) return 0;
    /* Case-insensitive "https://" check */
    const char *scheme = "https://";
    for (int i = 0; i < 8; i++) {
        if (tolower((unsigned char)url[i]) != scheme[i]) return 0;
    }
    const char *auth = url + 8;
    if (!*auth) return 0;
    /* Find end of authority */
    const char *path = strpbrk(auth, "/?#");
    size_t auth_len = path ? (size_t)(path - auth) : strlen(auth);
    if (auth_len == 0) return 0;
    /* Reject userinfo (@) */
    for (size_t i = 0; i < auth_len; i++) {
        if (auth[i] == '@' || auth[i] == '\\' || (unsigned char)auth[i] < 33 || (unsigned char)auth[i] == 127) {
            return 0;
        }
    }
    /* Optional port: allow only :443 */
    const char *colon = memchr(auth, ':', auth_len);
    size_t host_len = auth_len;
    if (colon) {
        host_len = (size_t)(colon - auth);
        size_t port_len = auth_len - host_len - 1;
        if (port_len != 3 || strncmp(colon + 1, "443", 3) != 0) return 0;
    }
    if (host_len == 0 || host_len >= host_size) return 0;
    for (size_t i = 0; i < host_len; i++) {
        out_host[i] = (char)tolower((unsigned char)auth[i]);
    }
    out_host[host_len] = '\0';
    const char *p = (path && *path == '/') ? path : "/";
    if (PRRelContainsDotDot(p)) return 0;
    for (const char *c = p; *c; c++) {
        if ((unsigned char)*c < 33 || (unsigned char)*c == 127 || *c == '\\') return 0;
    }
    *out_path = p;
    return 1;
}

static inline int PRRelIsAllowedGitHubAPIURL(const char *url) {
    char host[128];
    const char *path = NULL;
    if (!PRRelParseStrictHTTPS(url, host, sizeof(host), &path)) return 0;
    return (strcmp(host, "api.github.com") == 0 &&
            PRRelStartsWith(path, "/repos/DynacomSolutions/iNIX/")) ? 1 : 0;
}

static inline int PRRelIsAllowedGitHubFeedURL(const char *url) {
    char host[128];
    const char *path = NULL;
    if (!PRRelParseStrictHTTPS(url, host, sizeof(host), &path)) return 0;
    return (strcmp(host, "github.com") == 0 &&
            strcmp(path, "/DynacomSolutions/iNIX/releases.atom") == 0) ? 1 : 0;
}

static inline int PRRelIsStableParityRunnerTag(const char *tag) {
    static const char *prefix = "inix-parity-runner-v";
    if (!PRRelIsSafeTagName(tag)) return 0;
    if (!PRRelStartsWith(tag, prefix)) return 0;
    const char *p = tag + strlen(prefix);
    /* Expect strictly <digits>.<digits>.<digits>-<digits> with exact end-of-string. */
    for (int part = 0; part < 3; part++) {
        const char *start = p;
        while (*p >= '0' && *p <= '9') p++;
        if (p == start) return 0;
        if (part < 2) {
            if (*p != '.') return 0;
            p++;
        }
    }
    if (*p != '-') return 0;
    p++;
    const char *bstart = p;
    while (*p >= '0' && *p <= '9') p++;
    if (p == bstart) return 0;
    return *p == '\0' ? 1 : 0;
}

static inline int PRRelMatchPrereleaseToken(const char *s, const char *tok) {
    size_t tlen = strlen(tok);
    for (size_t i = 0; i < tlen; i++) {
        if (!s[i] || tolower((unsigned char)s[i]) != tok[i]) return 0;
    }
    unsigned char next = (unsigned char)s[tlen];
    if (next == '\0' || (next >= '0' && next <= '9') ||
        next == '.' || next == '-' || next == '_') {
        return 1;
    }
    return 0;
}

static inline int PRRelIsPrereleaseTag(const char *tag) {
    if (!tag || !*tag) return 0;
    static const char *const markers[] = {
        "-pre", "-prerelease", "-preview", "-rc", "-alpha", "-beta", "-dev", "-nightly", NULL
    };
    for (const char *p = tag; *p; p++) {
        if (*p != '-') continue;
        for (size_t m = 0; markers[m] != NULL; m++) {
            if (PRRelMatchPrereleaseToken(p, markers[m])) return 1;
        }
    }
    return 0;
}

static inline int PRRelTagAppendUnique(const char *candidate,
                                       size_t cand_len,
                                       char *out_tags,
                                       size_t tag_stride,
                                       size_t max_tags,
                                       size_t *count) {
    if (*count >= max_tags) return 0;
    if (!PRRelIsSafeTagName(candidate)) return 0;
    for (size_t i = 0; i < *count; i++) {
        if (strcmp(out_tags + i * tag_stride, candidate) == 0) return 0;
    }
    memcpy(out_tags + (*count) * tag_stride, candidate, cand_len + 1);
    (*count)++;
    return 1;
}

/* Single O(N) forward scan extracting published GitHub release tags in feed order. */
static inline int PRRelExtractAtomReleaseTags(const char *xml,
                                              char *out_tags,
                                              size_t tag_stride,
                                              size_t max_tags) {
    if (!xml || !out_tags || tag_stride < 2 || max_tags == 0) return 0;
    static const char *const href_dq = "href=\"https://github.com/DynacomSolutions/iNIX/releases/tag/";
    static const char *const href_sq = "href='https://github.com/DynacomSolutions/iNIX/releases/tag/";
    static const char *const id_pfx  = "<id>tag:github.com,2008:Repository/";
    size_t href_dq_len = strlen(href_dq);
    size_t href_sq_len = strlen(href_sq);
    size_t id_pfx_len  = strlen(id_pfx);

    size_t count = 0;
    const char *p = xml;
    while (*p && count < max_tags) {
        const char *lt = strchr(p, '<');
        if (!lt) break;
        p = lt;

        /* Skip <content ...>...</content> blocks so release notes cannot inject tags. */
        if (strncmp(p, "<content", 8) == 0) {
            unsigned char after = (unsigned char)p[8];
            if (after == '>' || after == '/' || after == ' ' || after == '\t' || after == '\r' || after == '\n') {
                const char *c_end = strstr(p + 8, "</content>");
                if (!c_end) break;
                p = c_end + 10;
                continue;
            }
        }

        if (strncmp(p, id_pfx, id_pfx_len) == 0) {
            const char *val = p + id_pfx_len;
            const char *end = strstr(val, "</id>");
            if (!end) break;
            p = end + 5;
            const char *slash = NULL;
            for (const char *s = val; s < end; s++) {
                if (*s == '/') slash = s;
            }
            if (slash && slash > val && slash + 1 < end) {
                int digits_ok = 1;
                for (const char *d = val; d < slash; d++) {
                    if (!isdigit((unsigned char)*d)) {
                        digits_ok = 0;
                        break;
                    }
                }
                if (digits_ok) {
                    const char *tstart = slash + 1;
                    size_t cand_len = (size_t)(end - tstart);
                    char candidate[129];
                    if (cand_len > 0 && cand_len < sizeof(candidate) && cand_len < tag_stride) {
                        memcpy(candidate, tstart, cand_len);
                        candidate[cand_len] = '\0';
                        PRRelTagAppendUnique(candidate, cand_len, out_tags, tag_stride, max_tags, &count);
                    }
                }
            }
            continue;
        }

        if (strncmp(p, "<link", 5) == 0 && (p[5] == ' ' || p[5] == '\t' || p[5] == '\r' || p[5] == '\n')) {
            const char *gt = strchr(p + 5, '>');
            if (!gt) break;
            const char *q = p + 5;
            while (q < gt && count < max_tags) {
                if (strncmp(q, href_dq, href_dq_len) == 0 || strncmp(q, href_sq, href_sq_len) == 0) {
                    int is_dq = (strncmp(q, href_dq, href_dq_len) == 0);
                    char quote = is_dq ? '"' : '\'';
                    const char *val = q + (is_dq ? href_dq_len : href_sq_len);
                    const char *end = memchr(val, quote, (size_t)(gt - val));
                    if (!end) break;
                    size_t cand_len = (size_t)(end - val);
                    char candidate[129];
                    if (cand_len > 0 && cand_len < sizeof(candidate) && cand_len < tag_stride) {
                        memcpy(candidate, val, cand_len);
                        candidate[cand_len] = '\0';
                        PRRelTagAppendUnique(candidate, cand_len, out_tags, tag_stride, max_tags, &count);
                    }
                    q = end + 1;
                } else {
                    q++;
                }
            }
            p = gt + 1;
            continue;
        }

        p++;
    }
    return (int)count;
}

static inline int PRRelIsAllowedDownloadURL(const char *url) {
    char host[128];
    const char *path = NULL;
    if (!PRRelParseStrictHTTPS(url, host, sizeof(host), &path)) return 0;
    return (strcmp(host, "github.com") == 0 &&
            PRRelStartsWith(path, "/DynacomSolutions/iNIX/releases/download/")) ? 1 : 0;
}

static inline int PRRelIsAllowedRedirectURL(const char *url) {
    if (PRRelIsAllowedDownloadURL(url)) return 1;
    char host[128];
    const char *path = NULL;
    if (!PRRelParseStrictHTTPS(url, host, sizeof(host), &path)) return 0;
    if (strcmp(host, "objects.githubusercontent.com") == 0) {
        return strlen(path) > 1 ? 1 : 0;
    }
    if (strcmp(host, "release-assets.githubusercontent.com") == 0) {
        return PRRelStartsWith(path, "/github-production-release-asset/");
    }
    return 0;
}

static inline int PRRelAssetMatchesTarget(const char *tag,
                                          const char *tag_prefix,
                                          const char *asset_name,
                                          const char *asset_suffix) {
    if (!tag_prefix || !*tag_prefix || !asset_suffix || !*asset_suffix) return 0;
    if (!PRRelIsSafeTagName(tag) || !PRRelIsSafeAssetFilename(asset_name)) return 0;
    if (!PRRelStartsWith(tag, tag_prefix)) return 0;
    if (!PRRelEndsWith(asset_name, asset_suffix)) return 0;
    return 1;
}

static inline int PRRelIsHexDigit(unsigned char c) {
    return ((c >= '0' && c <= '9') ||
            (c >= 'a' && c <= 'f') ||
            (c >= 'A' && c <= 'F')) ? 1 : 0;
}

/* Parse a single SHA256SUMS line and match against target_asset_name. Writes lowercase 64-char hex to out_hex. */
static inline int PRRelParseSHA256SumsLine(const char *line,
                                           const char *target_asset_name,
                                           char out_hex[65]) {
    if (!line || !PRRelIsSafeAssetFilename(target_asset_name)) return 0;
    while (*line == ' ' || *line == '\t') line++;
    size_t len = strlen(line);
    while (len > 0 && (line[len - 1] == '\r' || line[len - 1] == '\n' ||
                       line[len - 1] == ' ' || line[len - 1] == '\t')) {
        len--;
    }
    if (len < 66) return 0;
    for (size_t i = 0; i < 64; i++) {
        if (!PRRelIsHexDigit((unsigned char)line[i])) return 0;
    }
    size_t pos = 64;
    if (line[pos] != ' ' && line[pos] != '\t') return 0;
    while (pos < len && (line[pos] == ' ' || line[pos] == '\t')) pos++;
    if (pos < len && line[pos] == '*') pos++;
    size_t name_len = len - pos;
    if (name_len != strlen(target_asset_name)) return 0;
    if (strncmp(line + pos, target_asset_name, name_len) != 0) return 0;
    if (out_hex) {
        for (size_t i = 0; i < 64; i++) {
            out_hex[i] = (char)tolower((unsigned char)line[i]);
        }
        out_hex[64] = '\0';
    }
    return 1;
}

static inline int PRRelFindSHA256InChecksumsText(const char *checksums_text,
                                                 const char *target_asset_name,
                                                 char out_hex[65]) {
    if (!checksums_text || !PRRelIsSafeAssetFilename(target_asset_name)) return 0;
    const char *p = checksums_text;
    char linebuf[1024];
    while (*p) {
        const char *nl = strchr(p, '\n');
        size_t len = nl ? (size_t)(nl - p) : strlen(p);
        if (len < sizeof(linebuf)) {
            memcpy(linebuf, p, len);
            linebuf[len] = '\0';
            if (PRRelParseSHA256SumsLine(linebuf, target_asset_name, out_hex)) {
                return 1;
            }
        }
        p = nl ? (nl + 1) : (p + len);
    }
    return 0;
}

/* Parse SHA256SUMS and return the first safe filename ending with assetSuffix + its lowercase 64-hex digest. */
static inline int PRRelFindAssetInSha256Sums(const char *sums,
                                             const char *assetSuffix,
                                             char *outName,
                                             size_t outNameCap,
                                             char *outSha,
                                             size_t outShaCap) {
    if (!sums || !assetSuffix || !*assetSuffix ||
        !outName || outNameCap < 2 || !outSha || outShaCap < 65) {
        return 0;
    }
    const char *p = sums;
    char linebuf[1024];
    while (*p) {
        const char *nl = strchr(p, '\n');
        size_t raw_len = nl ? (size_t)(nl - p) : strlen(p);
        if (raw_len < sizeof(linebuf)) {
            memcpy(linebuf, p, raw_len);
            linebuf[raw_len] = '\0';
            const char *line = linebuf;
            while (*line == ' ' || *line == '\t') line++;
            size_t len = strlen(line);
            while (len > 0 && (line[len - 1] == '\r' || line[len - 1] == '\n' ||
                               line[len - 1] == ' ' || line[len - 1] == '\t')) {
                len--;
            }
            if (len >= 66) {
                int hex_ok = 1;
                for (size_t i = 0; i < 64; i++) {
                    if (!PRRelIsHexDigit((unsigned char)line[i])) {
                        hex_ok = 0;
                        break;
                    }
                }
                if (hex_ok && (line[64] == ' ' || line[64] == '\t')) {
                    size_t pos = 64;
                    while (pos < len && (line[pos] == ' ' || line[pos] == '\t')) pos++;
                    if (pos < len && line[pos] == '*') pos++;
                    size_t name_len = len - pos;
                    if (name_len > 0 && name_len < outNameCap && name_len <= 255) {
                        char namebuf[256];
                        memcpy(namebuf, line + pos, name_len);
                        namebuf[name_len] = '\0';
                        if (PRRelIsSafeAssetFilename(namebuf) &&
                            PRRelEndsWith(namebuf, assetSuffix)) {
                            memcpy(outName, namebuf, name_len + 1);
                            for (size_t i = 0; i < 64; i++) {
                                outSha[i] = (char)tolower((unsigned char)line[i]);
                            }
                            outSha[64] = '\0';
                            return 1;
                        }
                    }
                }
            }
        }
        p = nl ? (nl + 1) : (p + raw_len);
    }
    return 0;
}

static inline int PRRelTargetSortRank(const char *kind) {
    if (!kind) return 4;
    if (strcmp(kind, "pkg") == 0) return 0;
    if (strcmp(kind, "dmg") == 0) return 1;
    if (strcmp(kind, "app") == 0) return 2;
    if (strcmp(kind, "zip") == 0) return 3;
    return 4;
}

static inline int PRRelShouldDeduplicate(const char *id_a,
                                         const char *path_a,
                                         const char *id_b,
                                         const char *path_b) {
    if (id_a && *id_a && id_b && *id_b && strcmp(id_a, id_b) == 0) return 1;
    if (path_a && *path_a && path_b && *path_b && strcmp(path_a, path_b) == 0) return 1;
    return 0;
}

#endif /* INIX_RELEASE_TARGETS_LOGIC_H */
