/* Mach-O loading for the kernel's part of exec (main executable and dyld) and instruction patching. */
#include "dx.h"
#include "ldra.h"

#define MH_MAGIC_64 0xfeedfacf
#define FAT_MAGIC 0xcafebabe
#define FAT_MAGIC_64 0xcafebabf
#define CPU_TYPE_ARM64 0x0100000c
#define CPU_SUBTYPE_ARM64E 2
#define CPU_SUBTYPE_MASK 0x00ffffffu
#define LC_SEGMENT_64 0x19
#define LC_ID_DYLIB 0xd
#define LC_IDFVMLIB 0xf
#define LC_LOAD_DYLINKER 0xe
#define MH_DYLINKER 7
#define MH_DYLIB_IN_CACHE 0x80000000u
#define LC_UNIXTHREAD 0x5
#define LC_MAIN 0x80000028
#define S_ATTR_PURE_INSTRUCTIONS 0x80000000u
#define S_ATTR_SOME_INSTRUCTIONS 0x400u

struct mh64 { u32 magic, cputype, cpusubtype, filetype, ncmds, sizeofcmds, flags, reserved; };
struct lc { u32 cmd, cmdsize; };
struct seg64 { u32 cmd, cmdsize; char segname[16]; u64 vmaddr, vmsize, fileoff, filesize; u32 maxprot, initprot, nsects, flags; };
struct sect64 { char sectname[16], segname[16]; u64 addr, size; u32 offset, align, reloff, nreloc, flags, r1, r2, r3; };

static u32 be32(u32 v) { return __builtin_bswap32(v); }
static u64 be64(u64 v) { return __builtin_bswap64(v); }

static int is_arm64e(const struct mh64 *h)
{
    return h->cputype == CPU_TYPE_ARM64 && (h->cpusubtype & CPU_SUBTYPE_MASK) == CPU_SUBTYPE_ARM64E;
}

static long n_patched_svc, n_patched_mrs;

/* Pointer authentication is off in every Darwin process here, as XNU has it for an arm64 (not arm64e) program:
 * Apple's tools are arm64 and their pointers are unsigned, while the system code is arm64e and authenticates. On
 * hardware XNU clears SCTLR_ELx.EnIA and friends; qemu-user has no such switch (PR_PAC_SET_ENABLED_KEYS), and many
 * arm64 servers have no PAC at all, so the instructions are rewritten to what they do with the keys disabled.
 * mkroot.py unpac does the same to the shared cache.
 * 10.INIX-676: DXRUN_PAC=1 skips this rewrite. The instructions then run on the CPU's FEAT_PAuth (qemu's emulated one under
 * qemu-aarch64 -cpu neoverse-n2, or the host's): an arm64e program signs and authenticates with its own per-process keys. */
static u32 unpac(u32 w, int arm64e)
{
    const u32 NOP = 0xd503201fu;
    if ((w & 0xffffc000u) == 0xdac10000u || (w & 0xfffffbe0u) == 0xdac143e0u) return NOP;          /* PAC*, AUT*, XPAC* */
    if ((w & 0xfffff000u) == 0xd5032000u) {                                                        /* hint space */
        switch (w) {
        case 0xd50320ffu: case 0xd503211fu: case 0xd503215fu: case 0xd503219fu: case 0xd50321dfu:  /* XPACLRI, *1716 */
        case 0xd503231fu: case 0xd503233fu: case 0xd503235fu: case 0xd503237fu:                    /* PACIAZ, PACIASP, PACIBZ, PACIBSP */
        case 0xd503239fu: case 0xd50323bfu: case 0xd50323dfu: case 0xd50323ffu: return NOP;        /* AUTIAZ, AUTIASP, AUTIBZ, AUTIBSP */
        }
        return w;
    }
    if ((w & 0xffe0fc00u) == 0x9ac03000u) return 0xd2800000u | (w & 31);                           /* PACGA: a constant signature */
    if ((w & 0xfffff81fu) == 0xd61f081fu || (w & 0xfffff800u) == 0xd71f0800u) return 0xd61f0000u | (w & 0x3e0); /* BRA[AB][Z]: BR */
    if ((w & 0xfffff81fu) == 0xd63f081fu || (w & 0xfffff800u) == 0xd73f0800u) return 0xd63f0000u | (w & 0x3e0); /* BLRA[AB][Z]: BLR */
    if ((w & 0xfffffbffu) == 0xd65f0bffu) return 0xd65f03c0u;                                      /* RETA[AB]: RET */
    /* Inline data in plain arm64 text can match the LDRA encoding. */
    if (arm64e && dx_is_ldra(w)) return dx_unpac_ldra(w);
    return w;
}

static inline u32 patch_clock(u32 w)
{
    u32 op = w & ~31u;
    if (op == 0xd53be040u || op == 0xd53be0c0u) /* CNTVCT_EL0, CNTVCTSS_EL0 */
        return DX_CLOCK_BRK | ((w & 31u) << 5);
    if (op == 0xd53be000u) /* CNTFRQ_EL0 */
        return DX_CLOCK_BRK | ((32u | (w & 31u)) << 5);
    return w;
}

/* the rewrite of one instruction word (svc #0x80, mrs TPIDR*, PAC) */
static u32 patch_word(u32 w, int count, int arm64e)
{
    if (w == SVC80_INSN) { if (count) n_patched_svc++; return DX_BRK_INSN; }
    /* An inline MRS bypasses libsyscall and the commpage. Retain the
     * single-instruction fast path on a 24 MHz machine. */
    if (dx.host_cntfrq != DX_MACH_HZ) {
        u32 clock = patch_clock(w);
        if (clock != w) return clock;
    }
    if ((w & ~0x1fu) == 0xd53bd040u) return 0xd2800000u | (w & 0x1f); /* Darwin's TPIDR_EL0 holds the CPU number: read as 0 */
    if ((w & ~0x1fu) == 0xd53bd060u) { if (count) n_patched_mrs++; return 0xd53bd040u | (w & 0x1f); }
    /* 14.INIX-814 G10: fast JIT write-protect. The commpage says SPRR (byte 0x10C = 2) with 0 in 0x110 and 0x118. Darwin's toggle writes that
     * value to S3_6_C15_C1_5 (APRR: S3_4_C15_C2_7), reads it back and traps on a difference: msr is a nop, mrs reads 0. The mapping stays RWX. */
    if ((w & ~0x1fu) == 0xd51ef1a0u || (w & ~0x1fu) == 0xd51cf2e0u) return 0xd503201fu;                         /* msr -> nop */
    if ((w & ~0x1fu) == 0xd53ef1a0u || (w & ~0x1fu) == 0xd53cf2e0u) return 0xd2800000u | (w & 0x1f);            /* mrs Xt -> movz Xt, #0 */
    if (!dx.pac) return unpac(w, arm64e); /* 10.INIX-676: DXRUN_PAC=1 leaves PAC instructions alone */
    return w;
}

/* 10.INIX-805: the top bytes of every word patch_word can rewrite (svc, mrs and hints 0xd4 0xd5; PAC*, AUT*, XPAC* 0xda; PACGA 0x9a;
 * BRA*, BLRA*, RETA* 0xd6 0xd7; LDRA* 0xf8). The scan runs in qemu, so skipping the rest with one table load halves its time.
 * DXRUN_PATCH_CHECK=1 patches each section both ways and stops if one byte differs (scripts/darwinuser/patch805_check.sh). */
static const u8 maybe[256] = { [0x9a] = 1, [0xd4] = 1, [0xd5] = 1, [0xd6] = 1, [0xd7] = 1, [0xda] = 1, [0xf8] = 1 };

static void dx_patch_text(u64 addr, u64 size, int arm64e)
{
    if (dx.nopatch) return; /* 10.INIX-686: Darwin code stays as Apple shipped it; dxtrap handles svc and mrs TPIDR* at run time */
    u32 *p = (u32 *)addr, *e = (u32 *)(addr + (size & ~3ul));
    u32 *ref = NULL; u64 n = (u64)(e - p);
    if (dx.patch_check && n) {
        long r = lsys6(L_mmap, 0, n * 4, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0);
        if (r < 0 && r >= -4095) dx_fatal("DXRUN_PATCH_CHECK: no memory for %lu bytes", n * 4);
        ref = (u32 *)r; memcpy(ref, p, n * 4);
        for (u64 i = 0; i < n; i++) ref[i] = patch_word(ref[i], 0, arm64e); /* every word, as before 10.INIX-805 */
    }
    for (; p < e; p++) {
        u32 w = *p;
        if (!maybe[w >> 24]) continue;
        u32 nw = patch_word(w, 1, arm64e);
        if (nw != w) *p = nw;
    }
    if (ref) {
        u32 *q = (u32 *)addr;
        for (u64 i = 0; i < n; i++) if (q[i] != ref[i]) dx_fatal("DXRUN_PATCH_CHECK: word at 0x%lx is 0x%x, every-word scan gives 0x%x", (u64)(q + i), q[i], ref[i]);
        dx.patch_checked += n * 4;
        lsys2(L_munmap, (u64)ref, n * 4);
    }
    __builtin___clear_cache((char *)addr, (char *)e);
}

/* mkroot already patched SVC, TLS and PAC. Reapplying its TLS rewrite
 * would turn a thread pointer into a CPU number. Only change clock reads. */
static void patch_cache_clocks(u8 *base, u64 off, u64 size, u8 *dirty)
{
    if (off & 3) return;
    u32 *p = (u32 *)(base + off);
    for (u64 i = 0; i < size / 4; i++) {
        u32 w = p[i];
        if ((w >> 8) != 0xd53be0) continue;
        u32 clock = patch_clock(w);
        if (clock == w) continue;
        p[i] = clock;
        u64 pg = (off + 4 * i) / 4096;
        dirty[pg / 8] |= 1u << (pg % 8);
        __builtin___clear_cache((char *)(p + i), (char *)(p + i + 1));
    }
}

/* Cached images use the unslid mapping address as the base. A segment
 * file offset in a subcache need not be zero. Check all offsets against
 * the actual bytes mapped, including headers near the end of the file. */
static void patch_image(struct mh64 *h, void *addr, size_t len, u64 textvm, u8 *dirty)
{
    size_t left = len - ((u8 *)h - (u8 *)addr);
    if (left < sizeof *h || h->magic != MH_MAGIC_64) return;
    if (h->sizeofcmds > left - sizeof *h) return;
    u8 *c = (u8 *)(h + 1), *ce = c + h->sizeofcmds;
    int have = dirty != NULL;
    /* cmdsize, nsects and the section ranges come from the file: every one is checked against what is left, by subtraction so that no sum can wrap */
    for (u8 *q = c; !have && (size_t)(ce - q) >= sizeof(struct lc); q += ((struct lc *)q)->cmdsize) {
        struct seg64 *s = (struct seg64 *)q;
        if (s->cmdsize < sizeof(struct lc) || s->cmdsize > (size_t)(ce - q)) break;
        if (s->cmd == LC_SEGMENT_64 && s->cmdsize >= sizeof *s && s->fileoff == 0 && s->filesize) { textvm = s->vmaddr; have = 1; break; }
    }
    if (!have) return;
    int arm64e = is_arm64e(h);
    for (u8 *q = c; (size_t)(ce - q) >= sizeof(struct lc); q += ((struct lc *)q)->cmdsize) {
        struct seg64 *s = (struct seg64 *)q;
        if (s->cmdsize < sizeof(struct lc) || s->cmdsize > (size_t)(ce - q)) break;
        if (s->cmd != LC_SEGMENT_64 || s->cmdsize < sizeof *s) continue;
        struct sect64 *sc = (struct sect64 *)(s + 1);
        u64 fit = (s->cmdsize - sizeof *s) / sizeof *sc;
        for (u32 i = 0; i < s->nsects && i < fit; i++) {
            if (!(sc[i].flags & (S_ATTR_PURE_INSTRUCTIONS | S_ATTR_SOME_INSTRUCTIONS))) continue;
            u64 off = sc[i].addr - textvm;
            if (off > len || sc[i].size > len - off) continue;
            if (dirty) {
                u64 in_segment = sc[i].addr - s->vmaddr;
                if (!(s->initprot & PROT_EXEC) || in_segment > s->filesize || sc[i].size > s->filesize - in_segment) continue;
                patch_cache_clocks(addr, off, sc[i].size, dirty);
            } else dx_patch_text((u64)addr + off, sc[i].size, arm64e);
        }
    }
}

void dx_patch_mapping(void *addr, size_t len)
{
    patch_image(addr, addr, len, 0, NULL);
}

/* Each dyld subcache starts with its own mapping table. Its text images
 * are page aligned, including dyld itself. Use the same section flags as
 * mkroot.py. A warm start copies only the changed pages from cache.c. */
static void patch_shared_cache(int fd, u64 off, u8 *addr, size_t len)
{
    if (fd < 0 || dx.nopatch || dx.host_cntfrq == DX_MACH_HZ) return;
    struct l_stat st;
    if (lsys2(L_fstat, fd, &st) < 0 || st.st_size <= 0 || off >= (u64)st.st_size) return;
    if (len > (u64)st.st_size - off) len = (u64)st.st_size - off;
    if (len < 24) return;
    u32 mo = *(u32 *)(addr + 16), mc = *(u32 *)(addr + 20);
    struct mapping { u64 vm, size, fileoff; u32 maxprot, initprot; };
    if (mo > len || (mo & 7) || mc > (len - mo) / sizeof(struct mapping)) return;
    struct mapping *maps = (struct mapping *)(addr + mo);
    for (u32 i = 0; i < mc; i++) {
        if (maps[i].fileoff != off || !(maps[i].initprot & PROT_EXEC)) continue;
        if (len > maps[i].size) len = maps[i].size;
        if (len < 4096 || (len & 4095)) return;
        if (!dx.patch_check && dx_pcache_map(fd, off, len, (u64)addr)) return;
        u64 bytes = (len / 4096 + 7) / 8;
        u8 *dirty = dx_alloc(bytes);
        memset(dirty, 0, bytes);
        for (u64 p = 4096; p < len; p += 4096) {
            struct mh64 *h = (struct mh64 *)(addr + p);
            if (h->magic != MH_MAGIC_64 || h->cputype != CPU_TYPE_ARM64 || !(h->flags & MH_DYLIB_IN_CACHE)) continue;
            patch_image(h, addr, len, maps[i].vm, dirty);
        }
        dx_pcache_store_dirty(fd, off, len, (u64)addr, dirty);
        dx_free(dirty);
        return;
    }
}

/* 14.806 Wave 6 (mo-k80e73): eliminate the O(E*N) Mach-O load-command walk in dyld_sim's
 * JustInTimeLoader::matchesPath(state, reqPath) when bit 20 (altInstallName) is set.
 *
 * In simulator mode, JustInTimeLoader::make prefixes loader->path with DYLD_ROOT_PATH while
 * LC_ID_DYLIB remains unprefixed (/System/Library/...), setting altInstallName on every cached
 * dylib. JustInTimeLoader::matchesPath then walks all Mach-O load commands (Loader::image ->
 * Header::installName -> Header::dylibInfo -> forEachLoadCommand + _Block_object_dispose) on
 * every non-matching loaded dylib during loadDependents/getLoader scans.
 *
 * We replace only the altInstallName lookup block with a call to dx_dyld_altname_match(), which
 * caches (mach_header_64* -> LC_ID_DYLIB string + length) in an open-addressed seqlocked table and
 * compares directly against reqPath. Unmapped or overwritten ranges invalidate matching entries in
 * dx_dyld_altname_unmapped(), preserving 100% parity for shared-cache dylibs, disk dylibs,
 * symlinks/aliases, @rpath, and dlclose/re-mmap reuse.
 *
 * Applied in memory after dx_pcache_map/store so the on-disk patch cache stays pure and
 * DXRUN_NO_DYLD_FAST=1 toggles cleanly. Pattern-matched; unrecognized builds fall back unpatched. */
#define DYLD_ID_CACHE_BITS 13u
#define DYLD_ID_CACHE_SIZE (1u << DYLD_ID_CACHE_BITS)
#define DYLD_ID_CACHE_MASK (DYLD_ID_CACHE_SIZE - 1u)
#define DYLD_ID_CLAIMING   1ul

struct dyld_id_ent {
    u64 tag;             /* 0 = empty, 1 = writer claiming, (epoch << 1) = valid for epoch */
    u64 mh;
    const char *name;
    u32 name_len;
};

static struct dyld_id_ent dyld_id_cache[DYLD_ID_CACHE_SIZE];
static u64 dyld_id_epoch = 1ul;
static u64 dyld_id_min_mh = ~0ul;
static u64 dyld_id_max_end;
static int dyld_id_any;

static inline u32 dyld_id_hash(u64 mh)
{
    u64 h = (mh >> 12) * 11400714819323198485ull;
    return (u32)(h >> (64 - DYLD_ID_CACHE_BITS));
}

static void dyld_find_install_name(const struct mh64 *mh, const char **out_name, u32 *out_len)
{
    *out_name = "";
    *out_len = 0;
    if (!mh || mh->magic != MH_MAGIC_64) return;
    const u8 *q = (const u8 *)(mh + 1);
    const u8 *end = q + mh->sizeofcmds;
    for (u32 i = 0; i < mh->ncmds && q + sizeof(struct lc) <= end; i++) {
        const struct lc *lc = (const struct lc *)q;
        if (lc->cmdsize < sizeof(struct lc) || lc->cmdsize > (size_t)(end - q)) break;
        if ((lc->cmd | 2u) == LC_IDFVMLIB /* LC_ID_DYLIB (0xd) or LC_IDFVMLIB (0xf) */) {
            if (lc->cmdsize >= 24) {
                u32 noff = *(const u32 *)(q + 8);
                if (noff >= 24 && noff < lc->cmdsize) {
                    const char *s = (const char *)(q + noff);
                    u32 max_len = lc->cmdsize - noff, slen = 0;
                    while (slen < max_len && s[slen]) slen++;
                    *out_name = s;
                    *out_len = slen;
                }
            }
            return;
        }
        q += lc->cmdsize;
    }
}

static inline int dyld_str_eq_n(const char *req, const char *name, u32 n)
{
    if (!n) return req[0] == '\0';
    if (req[0] != name[0]) return 0;
    u32 i = 0;
    while (i + 8 <= n && (((uintptr_t)(req + i)) & 0xfffu) <= 0xff8u) {
        u64 rw, nw;
        __builtin_memcpy(&rw, req + i, 8);
        __builtin_memcpy(&nw, name + i, 8);
        if (rw != nw) return 0;
        i += 8;
    }
    while (i < n) {
        if (req[i] != name[i]) return 0;
        i++;
    }
    return req[n] == '\0';
}

static int dx_dyld_altname_match(const void *loader, const char *req_path)
{
    const struct mh64 *mh = *(const struct mh64 * const *)((const u8 *)loader + 0x20);
    if (!mh) return req_path[0] == '\0';
    u64 key = (u64)(uintptr_t)mh;
    u32 h = dyld_id_hash(key);
    u64 ep = __atomic_load_n(&dyld_id_epoch, __ATOMIC_ACQUIRE);
    u64 want_tag = ep << 1;

    /* Lock-free epoch-tagged lookup (safe under Darwin signals, dx_thread_suspend, siglongjmp, fork). */
    for (u32 step = 0; step < 16u; step++) {
        const struct dyld_id_ent *ent = &dyld_id_cache[(h + step) & DYLD_ID_CACHE_MASK];
        u64 t = __atomic_load_n(&ent->tag, __ATOMIC_ACQUIRE);
        if (!t) break;
        if (t == want_tag && __atomic_load_n(&ent->mh, __ATOMIC_RELAXED) == key) {
            const char *name = __atomic_load_n(&ent->name, __ATOMIC_RELAXED);
            u32 name_len = __atomic_load_n(&ent->name_len, __ATOMIC_RELAXED);
            __atomic_thread_fence(__ATOMIC_ACQUIRE);
            if (__atomic_load_n(&ent->tag, __ATOMIC_RELAXED) == want_tag &&
                __atomic_load_n(&dyld_id_epoch, __ATOMIC_RELAXED) == ep && name)
                return dyld_str_eq_n(req_path, name, name_len);
            break;
        }
    }

    /* Cache miss: widen tracked range before sampling epoch and walking mh so any concurrent
     * unmap/overwrite covering [key, mh_end) observes the range and bumps dyld_id_epoch. */
    u64 span = sizeof(*mh);
    if (mh->magic == MH_MAGIC_64) span += (u64)mh->sizeofcmds;
    u64 mh_end = (key > ~0ul - span) ? ~0ul : key + span;
    u64 cur_min = __atomic_load_n(&dyld_id_min_mh, __ATOMIC_ACQUIRE);
    while (key < cur_min &&
           !__atomic_compare_exchange_n(&dyld_id_min_mh, &cur_min, key,
                                        0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {}
    u64 cur_max = __atomic_load_n(&dyld_id_max_end, __ATOMIC_ACQUIRE);
    while (mh_end > cur_max &&
           !__atomic_compare_exchange_n(&dyld_id_max_end, &cur_max, mh_end,
                                        0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {}
    __atomic_store_n(&dyld_id_any, 1, __ATOMIC_RELEASE);
    __atomic_thread_fence(__ATOMIC_SEQ_CST);
    ep = __atomic_load_n(&dyld_id_epoch, __ATOMIC_ACQUIRE);
    want_tag = ep << 1;

    const char *name = NULL;
    u32 name_len = 0;
    dyld_find_install_name(mh, &name, &name_len);
    for (u32 step = 0; step < 16u; step++) {
        struct dyld_id_ent *ent = &dyld_id_cache[(h + step) & DYLD_ID_CACHE_MASK];
        u64 t = __atomic_load_n(&ent->tag, __ATOMIC_ACQUIRE);
        if (t == want_tag && __atomic_load_n(&ent->mh, __ATOMIC_RELAXED) == key) break;
        if (t == 0ul || (t != DYLD_ID_CLAIMING && t < want_tag)) {
            u64 expected = t;
            if (__atomic_compare_exchange_n(&ent->tag, &expected, DYLD_ID_CLAIMING,
                                            0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
                __atomic_store_n(&ent->mh, key, __ATOMIC_RELAXED);
                __atomic_store_n(&ent->name, name, __ATOMIC_RELAXED);
                __atomic_store_n(&ent->name_len, name_len, __ATOMIC_RELAXED);
                __atomic_store_n(&ent->tag, want_tag, __ATOMIC_RELEASE);
                break;
            }
        }
    }
    return dyld_str_eq_n(req_path, name, name_len);
}

void dx_dyld_altname_unmapped(u64 a, u64 size)
{
    if (!size) return;
    __atomic_thread_fence(__ATOMIC_SEQ_CST);
    if (!__atomic_load_n(&dyld_id_any, __ATOMIC_ACQUIRE)) return;
    u64 end = a + size;
    if (end < a) end = ~0ul;
    if (end <= __atomic_load_n(&dyld_id_min_mh, __ATOMIC_ACQUIRE) ||
        a >= __atomic_load_n(&dyld_id_max_end, __ATOMIC_ACQUIRE))
        return;
    __atomic_add_fetch(&dyld_id_epoch, 1ul, __ATOMIC_ACQ_REL);
}

static void dx_patch_dyld_sim(void *addr, size_t len)
{
    if (dx.no_dyld_fast || dx.nopatch) return;
    struct mh64 *h = addr;
    if (len < sizeof *h || h->magic != MH_MAGIC_64 || h->filetype != MH_DYLINKER) return;
    if (h->sizeofcmds > len - sizeof *h) return;
    u8 *c = (u8 *)(h + 1), *ce = c + h->sizeofcmds;
    u64 textvm = 0; int have = 0;
    for (u8 *q = c; q + sizeof(struct lc) <= ce; ) {
        struct lc *lc = (struct lc *)q;
        if (lc->cmdsize < sizeof(struct lc) || lc->cmdsize > (size_t)(ce - q)) break;
        if (lc->cmd == LC_SEGMENT_64 && lc->cmdsize >= sizeof(struct seg64)) {
            struct seg64 *s = (struct seg64 *)q;
            if (s->fileoff == 0 && s->filesize) { textvm = s->vmaddr; have = 1; break; }
        }
        q += lc->cmdsize;
    }
    if (!have) return;
    for (u8 *q = c; q + sizeof(struct lc) <= ce; ) {
        struct lc *lc = (struct lc *)q;
        if (lc->cmdsize < sizeof(struct lc) || lc->cmdsize > (size_t)(ce - q)) break;
        if (lc->cmd != LC_SEGMENT_64 || lc->cmdsize < sizeof(struct seg64)) { q += lc->cmdsize; continue; }
        struct seg64 *s = (struct seg64 *)q;
        if ((u64)s->nsects * sizeof(struct sect64) > s->cmdsize - sizeof(struct seg64)) { q += lc->cmdsize; continue; }
        struct sect64 *sc = (struct sect64 *)(s + 1);
        for (u32 i = 0; i < s->nsects; i++) {
            if (!(sc[i].flags & (S_ATTR_PURE_INSTRUCTIONS | S_ATTR_SOME_INSTRUCTIONS))) continue;
            if (sc[i].addr < textvm) continue;
            u64 off = sc[i].addr - textvm;
            if (off > len || sc[i].size > len - off || sc[i].size < 24 * 4) continue;
            u32 *w = (u32 *)((u8 *)addr + off);
            u64 nw = sc[i].size / 4;
            for (u64 k = 0; k + 23 < nw; k++) {
                /* Pattern: dyld4::JustInTimeLoader::matchesPath(RuntimeState const&, char const*) const
                 *   +0:  f9401416  ldr x22, [x0, #0x28]
                 *   +1:  8b362001  add x1, x0, w22, uxth
                 *   +2:  aa0203e0  mov x0, x2
                 *   +3:  94xxxxxx  bl  _strcmp
                 *   +4:  34xxxxxx  cbz w0, <ret1>
                 *   +5:  36a0xxxx  tbz w22, #0x14, <after>
                 *   +6:  910023e8  add x8, sp, #0x8
                 *   +7:  aa1303e0  mov x0, x19
                 *   +8:  aa1503e1  mov x1, x21
                 *   +9:  94xxxxxx  bl  Loader::image
                 *   +10: 910023e0  add x0, sp, #0x8
                 *   +11: 94xxxxxx  bl  Header::installName
                 *   +12: aa0003f5  mov x21, x0
                 *   +13: aa0103f6  mov x22, x1
                 *   +14: aa1403e0  mov x0, x20
                 *   +15: 94xxxxxx  bl  _strlen
                 *   +16: eb0002df  cmp x22, x0
                 *   +17: 540000c1  b.ne +0x18 (<after>)
                 *   +18: aa0003e2  mov x2, x0
                 *   +19: aa1503e0  mov x0, x21
                 *   +20: aa1403e1  mov x1, x20
                 *   +21: 94xxxxxx  bl  _memcmp
                 *   +22: 34xxxxxx  cbz w0, <ret1> */
                if (w[k + 0] != 0xf9401416u) continue;
                if (w[k + 1] != 0x8b362001u || w[k + 2] != 0xaa0203e0u) continue;
                if ((w[k + 3] & 0xfc000000u) != 0x94000000u) continue;
                if ((w[k + 4] & 0xff00001fu) != 0x34000000u) continue;
                if ((w[k + 5] & 0xfff8001fu) != 0x36a00016u) continue;
                if (w[k + 6] != 0x910023e8u || w[k + 7] != 0xaa1303e0u || w[k + 8] != 0xaa1503e1u) continue;
                if ((w[k + 9] & 0xfc000000u) != 0x94000000u || w[k + 10] != 0x910023e0u) continue;
                if ((w[k + 11] & 0xfc000000u) != 0x94000000u) continue;
                if (w[k + 12] != 0xaa0003f5u || w[k + 13] != 0xaa0103f6u || w[k + 14] != 0xaa1403e0u) continue;
                if ((w[k + 15] & 0xfc000000u) != 0x94000000u) continue;
                if (w[k + 16] != 0xeb0002dfu || w[k + 17] != 0x540000c1u) continue;
                if (w[k + 18] != 0xaa0003e2u || w[k + 19] != 0xaa1503e0u || w[k + 20] != 0xaa1403e1u) continue;
                if ((w[k + 21] & 0xfc000000u) != 0x94000000u) continue;
                if ((w[k + 22] & 0xff00001fu) != 0x34000000u) continue;

                i64 ret1_idx = (i64)(k + 4) + (((i32)(w[k + 4] << 8)) >> 13);
                i64 ret1_chk = (i64)(k + 22) + (((i32)(w[k + 22] << 8)) >> 13);
                i64 after_idx = (i64)(k + 5) + (((i32)(w[k + 5] << 13)) >> 18);
                if (ret1_idx != ret1_chk || after_idx != (i64)(k + 23)) continue;
                if (ret1_idx < 0 || (u64)ret1_idx >= nw || w[ret1_idx] != 0x52800020u) continue;

                i64 ret1_disp = ret1_idx - (i64)(k + 6 + 7);
                i64 after_disp = after_idx - (i64)(k + 6 + 8);
                if (ret1_disp < -262144 || ret1_disp > 262143) continue;

                /* Replace +6..+22 (17 words) with pure ARM64 instructions calling dx_dyld_altname_match(x19, x20). */
                u32 *p = &w[k + 6];
                u64 fn = (u64)(uintptr_t)&dx_dyld_altname_match;
                p[0] = 0xaa1303e0u;                                               /* mov x0, x19 */
                p[1] = 0xaa1403e1u;                                               /* mov x1, x20 */
                p[2] = 0xd2800010u | ((u32)(fn & 0xffffu) << 5);                  /* movz x16, #fn[15:0] */
                p[3] = 0xf2a00010u | ((u32)((fn >> 16) & 0xffffu) << 5);          /* movk x16, #fn[31:16], lsl #16 */
                p[4] = 0xf2c00010u | ((u32)((fn >> 32) & 0xffffu) << 5);          /* movk x16, #fn[47:32], lsl #32 */
                p[5] = 0xf2e00010u | ((u32)((fn >> 48) & 0xffffu) << 5);          /* movk x16, #fn[63:48], lsl #48 */
                p[6] = 0xd63f0200u;                                               /* blr x16 */
                p[7] = 0x35000000u | (((u32)ret1_disp & 0x7ffffu) << 5);          /* cbnz w0, <ret1> */
                p[8] = 0x14000000u | ((u32)after_disp & 0x3ffffffu);              /* b <after> */
                for (u32 r = 9u; r < 17u; r++) p[r] = 0xd503201fu;                /* nop */
                __builtin___clear_cache((char *)p, (char *)(p + 17));
                DX_TRACE(1, "dxrun: patched dyld_sim JustInTimeLoader::matchesPath altInstallName at +0x%lx\n",
                         (u64)((u8 *)&w[k] - (u8 *)addr));
                return;
            }
        }
        q += lc->cmdsize;
    }
}

/* 14.806: patch a private file-backed PROT_EXEC Mach-O mapping through the on-disk patch cache (10.INIX-873).
 * Private executable dyld mappings need only the clock pass. */
void dx_patch_mapping_fd(int fd, u64 off, void *addr, size_t len)
{
    if (len >= 24 && !memcmp(addr, "dyld_v1", 7)) {
        patch_shared_cache(fd, off, addr, len);
        return;
    }
    struct mh64 *h = addr;
    if (len < sizeof *h || h->magic != MH_MAGIC_64) return;
    if (h->sizeofcmds > len - sizeof *h) return;
    size_t clen = len;
    if (fd >= 0) {
        struct l_stat st;
        if (lsys2(L_fstat, fd, &st) == 0 && (st.st_mode & 0170000) == 0100000) {
            if (off >= (u64)st.st_size) return;
            u64 avail = (u64)st.st_size - off;
            if (avail < clen) clen = (size_t)avail;
        }
    }
    if (clen < sizeof *h || h->sizeofcmds > clen - sizeof *h) return;
    int can_cache = fd >= 0 && !dx.patch_check;
    if (can_cache && dx_pcache_map(fd, off, (u64)clen, (u64)addr)) {
        dx_patch_dyld_sim(addr, clen);
        __builtin___clear_cache((char *)addr, (char *)addr + clen);
        return;
    }
    dx_patch_mapping(addr, clen);
    if (can_cache) dx_pcache_store(fd, off, (u64)clen, (u64)addr);
    dx_patch_dyld_sim(addr, clen);
}

static int pick_slice(int fd, u64 *off, u64 *size)
{
    u8 buf[4096];
    long n = lsys4(L_pread64, fd, buf, sizeof buf, 0);
    if (n < 8) return -1;
    u32 m = *(u32 *)buf;
    *off = 0; *size = 0;
    if (m == MH_MAGIC_64) return 0;
    if (be32(m) == FAT_MAGIC || be32(m) == FAT_MAGIC_64) {
        int is64 = be32(m) == FAT_MAGIC_64;
        u32 nf = be32(((u32 *)buf)[1]);
        int best = -1; u64 bo = 0, bs = 0;
        for (u32 i = 0; i < nf && 8 + (i + 1) * (is64 ? 32 : 20) <= (u32)n; i++) {
            u8 *a = buf + 8 + i * (is64 ? 32 : 20);
            u32 ct = be32(*(u32 *)a), st = be32(*(u32 *)(a + 4)) & 0xff;
            u64 o = is64 ? be64(*(u64 *)(a + 8)) : be32(*(u32 *)(a + 8));
            u64 s = is64 ? be64(*(u64 *)(a + 16)) : be32(*(u32 *)(a + 12));
            if (ct != CPU_TYPE_ARM64) continue;
            int score = st == CPU_SUBTYPE_ARM64E ? 2 : 1; /* prefer arm64e: the shared cache is arm64e */
            if (score > best) { best = score; bo = o; bs = s; }
        }
        if (best < 0) return -2;
        *off = bo; *size = bs;
        return 0;
    }
    return -1;
}

/* 12.INIX-693: 1 when the Mach-O at host path HP has arm64 code (thin, or a slice of a fat file), 0 when it has none */
int dx_macho_arm64(const char *hp)
{
    int fd = (int)lsys4(L_openat, L_AT_FDCWD, hp, L_O_CLOEXEC, 0);
    if (fd < 0) return 1;
    u64 soff, ssize; struct mh64 h; int ok = 1;
    int ps = pick_slice(fd, &soff, &ssize);
    if (ps == -2) ok = 0;
    else if (ps == 0 && lsys4(L_pread64, fd, &h, sizeof h, soff) == sizeof h && h.magic == MH_MAGIC_64 && h.cputype != CPU_TYPE_ARM64) ok = 0;
    lsys1(L_close, fd);
    return ok;
}

/* 10.INIX-750: the protections of the Mach-O segment at host path HP that holds file offset OFF (as mapped: slice offset included), when HP
 * is still the file with inode INO. A mapping on Linux shows no exec bit under qemu-user, so proc_pidinfo(PROC_PIDREGIONPATHINFO) takes the
 * exec bit from the segment, as the Mac kernel maps it. 0, or -1 when HP is not that Mach-O or no segment holds OFF. */
int dx_macho_segprot(const char *hp, u64 ino, u64 off, u32 *initprot, u32 *maxprot)
{
    int fd = (int)lsys4(L_openat, L_AT_FDCWD, hp, L_O_CLOEXEC, 0);
    if (fd < 0) return -1;
    struct l_stat st; u64 soff, ssize; struct mh64 h; int r = -1;
    if (lsys2(L_fstat, fd, &st) == 0 && st.st_ino == ino && pick_slice(fd, &soff, &ssize) == 0
        && lsys4(L_pread64, fd, &h, sizeof h, soff) == sizeof h && h.magic == MH_MAGIC_64 && h.sizeofcmds <= 1 << 20) {
        u8 *cmds = dx_alloc(h.sizeofcmds);
        if (lsys4(L_pread64, fd, cmds, h.sizeofcmds, soff + sizeof h) == (long)h.sizeofcmds)
            for (u8 *q = cmds; q + sizeof(struct lc) <= cmds + h.sizeofcmds && r < 0; q += ((struct lc *)q)->cmdsize) {
                struct seg64 *s = (struct seg64 *)q;
                if (!s->cmdsize) break;
                if (s->cmd == LC_SEGMENT_64 && s->filesize && off >= soff + s->fileoff && off < soff + s->fileoff + s->filesize) {
                    *initprot = s->initprot; *maxprot = s->maxprot; r = 0;
                }
            }
        dx_free(cmds);
    }
    lsys1(L_close, fd);
    return r;
}

/* 10.INIX-724: the cpusubtype of the arm64 slice that would run (-1: none or unreadable) */
int dx_macho_subtype(const char *hp)
{
    int fd = (int)lsys4(L_openat, L_AT_FDCWD, hp, L_O_CLOEXEC, 0);
    if (fd < 0) return -1;
    u64 soff, ssize; struct mh64 h; int st = -1;
    if (pick_slice(fd, &soff, &ssize) == 0 && lsys4(L_pread64, fd, &h, sizeof h, soff) == sizeof h && h.magic == MH_MAGIC_64 && h.cputype == CPU_TYPE_ARM64) st = (int)h.cpusubtype;
    lsys1(L_close, fd);
    return st;
}

/* 10.INIX-873: under DXRUN_PATCH_CHECK=1, the cached segment mapped at a must equal the file's segment patched now (dx_patch_text
 * itself compares its pre-filtered scan with the every-word scan) */
static void pcache_check(int fd, u64 foff, struct seg64 *s, u64 len, u64 a, int arm64e)
{
    long r = lsys6(L_mmap, 0, len, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0);
    if (r < 0 && r >= -4095) dx_fatal("DXRUN_PATCH_CHECK: no memory for %lu bytes", len);
    u8 *c = (u8 *)r;
    for (u64 o = 0; o < s->filesize;) { long n = lsys4(L_pread64, fd, c + o, s->filesize - o, foff + o); if (n <= 0) dx_fatal("DXRUN_PATCH_CHECK: read failed"); o += (u64)n; }
    struct sect64 *sc = (struct sect64 *)(s + 1);
    for (u32 i = 0; i < s->nsects; i++)
        if (sc[i].flags & (S_ATTR_PURE_INSTRUCTIONS | S_ATTR_SOME_INSTRUCTIONS)) dx_patch_text((u64)c + (sc[i].addr - s->vmaddr), sc[i].size, arm64e);
    for (u64 i = 0; i < len; i++) if (c[i] != ((u8 *)a)[i]) dx_fatal("DXRUN_PATCH_CHECK: cached segment %.16s differs at +0x%lx", s->segname, i);
    dx.patch_cached += len;
    lsys2(L_munmap, r, len);
}

int dx_load_macho(const char *path, u64 want_slide, int anywhere, struct dx_image *img)
{
    memset(img, 0, sizeof *img);
    int fd = (int)lsys4(L_openat, L_AT_FDCWD, path, L_O_CLOEXEC, 0);
    if (fd < 0) return fd;
    u64 soff, ssize;
    /* a Mach-O with no arm64 code (x86_64 only): EBADARCH (86), as on an Apple silicon Mac without Rosetta (12.INIX-693) */
    { int ps = pick_slice(fd, &soff, &ssize); if (ps < 0) { lsys1(L_close, fd); return ps == -2 ? -86 : -8; } }
    struct mh64 h;
    if (lsys4(L_pread64, fd, &h, sizeof h, soff) != sizeof h || h.magic != MH_MAGIC_64 || h.cputype != CPU_TYPE_ARM64) { lsys1(L_close, fd); return h.magic == MH_MAGIC_64 ? -86 : -8; }
    int arm64e = is_arm64e(&h);
    u8 *cmds = dx_alloc(h.sizeofcmds);
    lsys4(L_pread64, fd, cmds, h.sizeofcmds, soff + sizeof h);
    u64 lo = ~0ul, hi = 0;
    for (u8 *q = cmds; q < cmds + h.sizeofcmds; q += ((struct lc *)q)->cmdsize) {
        struct seg64 *s = (struct seg64 *)q;
        if (!s->cmdsize) break;
        if (s->cmd != LC_SEGMENT_64 || !s->vmsize) continue;
        if (s->initprot == 0 && s->maxprot == 0 && s->fileoff == 0 && s->filesize == 0) continue; /* __PAGEZERO */
        if (s->vmaddr < lo) lo = s->vmaddr;
        if (s->vmaddr + s->vmsize > hi) hi = s->vmaddr + s->vmsize;
    }
    u64 slide = want_slide;
    if (anywhere) {
        u64 span = hi - lo + 0x4000;
        long r = lsys6(L_mmap, 0, span, PROT_NONE, L_MAP_PRIVATE | L_MAP_ANON | L_MAP_NORESERVE, -1, 0);
        if (r < 0 && r > -4096) return (int)r;
        u64 base = ((u64)r + 0x3fff) & ~0x3ffful;
        slide = base - lo;
    }
    img->slide = slide; img->vmlow = lo + slide; img->vmhigh = hi + slide;
    for (u8 *q = cmds; q < cmds + h.sizeofcmds; q += ((struct lc *)q)->cmdsize) {
        struct lc *l = (struct lc *)q;
        if (!l->cmdsize) break;
        if (l->cmd == LC_SEGMENT_64) {
            struct seg64 *s = (struct seg64 *)q;
            if (!s->vmsize || (s->initprot == 0 && s->maxprot == 0 && s->fileoff == 0 && s->filesize == 0)) continue;
            u64 a = s->vmaddr + slide;
            u64 fsz = (s->filesize + 0xfff) & ~0xffful;
            u64 vsz = (s->vmsize + 0xfff) & ~0xffful;
            if (s->filesize) {
                long r = lsys6(L_mmap, a, fsz, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_FIXED, fd, soff + s->fileoff);
                if (r != (long)a) dx_fatal("mmap segment %s of %s failed (%ld)", s->segname, path, r);
                if (s->filesize & 0xfff) memset((void *)(a + s->filesize), 0, fsz - s->filesize);
            }
            if (vsz > fsz) {
                long r = lsys6(L_mmap, a + fsz, vsz - fsz, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_FIXED | L_MAP_ANON, -1, 0);
                if (r != (long)(a + fsz)) dx_fatal("mmap zero fill of %s failed", s->segname);
            }
            if (s->fileoff == 0 && s->filesize) img->base = a;
            struct sect64 *sc = (struct sect64 *)(s + 1);
            int code = 0;
            for (u32 i = 0; i < s->nsects; i++) if (sc[i].flags & (S_ATTR_PURE_INSTRUCTIONS | S_ATTR_SOME_INSTRUCTIONS)) code = 1;
            /* 10.INIX-873: a patched copy from the on-disk cache (cache.c) replaces the scan */
            int cached = code && s->filesize && dx_pcache_map(fd, soff + s->fileoff, fsz, a);
            if (cached && dx.patch_check) pcache_check(fd, soff + s->fileoff, s, fsz, a, arm64e);
            for (u32 i = 0; i < s->nsects; i++) {
                if (!cached && (sc[i].flags & (S_ATTR_PURE_INSTRUCTIONS | S_ATTR_SOME_INSTRUCTIONS))) dx_patch_text(sc[i].addr + slide, sc[i].size, arm64e);
                if (h.filetype == 7 /* MH_DYLINKER */ && !strncmp(sc[i].sectname, "__all_image_info", 16)) dx_set_all_image_infos(sc[i].addr + slide, sc[i].size);
            }
            if (code && s->filesize && !cached) dx_pcache_store(fd, soff + s->fileoff, fsz, a);
            int prot = (s->initprot & 1 ? PROT_READ : 0) | (s->initprot & 2 ? PROT_WRITE : 0) | (s->initprot & 4 ? PROT_EXEC : 0);
            lsys3(L_mprotect, a, vsz, prot);
        } else if (l->cmd == LC_LOAD_DYLINKER) {
            u32 o = ((u32 *)q)[2];
            dx_strlcpy(img->dylinker, (char *)q + o, sizeof img->dylinker);
        } else if (l->cmd == LC_UNIXTHREAD) {
            u32 *t = (u32 *)q;
            if (t[2] == 6) img->entry = *(u64 *)((u8 *)q + 16 + 32 * 8) + slide; /* ARM_THREAD_STATE64: x0..x28, fp, lr, sp, pc */
        } else if (l->cmd == LC_MAIN) {
            img->has_main = 1;
            img->entry = *(u64 *)(q + 8);
        }
    }
    if (img->has_main) img->entry += img->base;
    dx_free(cmds);
    lsys1(L_close, fd);
    DX_TRACE(1, "dxrun: loaded %s at 0x%lx slide 0x%lx entry 0x%lx (patched %ld svc, %ld mrs)\n", path, img->base, slide, img->entry, n_patched_svc, n_patched_mrs);
    return 0;
}
