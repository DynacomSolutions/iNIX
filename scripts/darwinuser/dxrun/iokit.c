/* dxrun: an IOKit stand-in for simulator processes (10.INIX-663).
 *
 * On a Mac an iOS simulator process talks to the host kernel's IOKit: host_get_io_main (mach_host MIG 205) gives the IOKit main port,
 * and the iokit MIG subsystem (2800, osfmk/device/device.defs) looks registry entries up, matches services and opens user clients.
 * dxrun plays that kernel. The registry it shows is the part a simulator process was seen to use on the Mac oracle
 * (docs/research/inix-663-coresimulator.md): the root entry, the IOSurfaceRoot service (its user client is in iosurface.c), the display
 * (class AppleParavirtDisplay, an IOMobileFramebuffer) and IOPMrootDomain. Only IOSurfaceRoot can be opened.
 *
 * Message layouts follow the MIG definitions in device.defs and the public IOKitLib.h; matching dictionaries arrive in the binary
 * serialisation of libkern/c++/OSSerializeBinary.cpp (open source). Every object is a kernel-object port whose dx_port.io is its
 * index in objs[]; a registry entry keeps one port name per process, as xnu does.
 */
#include "dx.h"
#include "iokit.h"

#define kIOReturnSuccess 0
#define kIOReturnNotFound ((int)0xe00002f0)
#define kIOReturnBadArgument ((int)0xe00002c2)
#define kIOReturnUnsupported ((int)0xe00002c7)
#define kIOReturnNoMemory ((int)0xe00002bd)
#define kIOReturnNoResources ((int)0xe00002be)
#define kIOReturnNoDevice ((int)0xe00002c0)
#define MIG_BAD_ID (-303)

enum { O_FREE, O_MAIN, O_ENTRY, O_ITER, O_CONN };
struct ioobj { int type; int entry; int pos; int conn_type; u32 name; int user; int nlist; int list[8]; }; /* list: an iterator of these entries (10.INIX-758) */
static struct ioobj objs[1024];
DX_LOCK(iolock);

/* the registry: index 0 is the root of the IOService plane */
struct ioentry { const char *name, *cls, *isa; int parent; u64 id; };   /* isa: a superclass that IOProviderClass also matches */
static const struct ioentry entries[] = {
    { "Root", "IORegistryEntry", 0, -1, 0x100000100ul },
    { "IOSurfaceRoot", "IOSurfaceRoot", 0, 0, 0x100000200ul },
    { "AppleParavirtDisplay", "AppleParavirtDisplay", "IOMobileFramebuffer", 0, 0x100000300ul },
    { "IOPMrootDomain", "IOPMrootDomain", 0, 0, 0x100000400ul },
    /* 10.INIX-758: the platform expert, a child of the root as on the Mac (VirtualMac2,1 of the Mac oracle, run 43564273866): its
     * IOPlatformUUID and IOPlatformSerialNumber name the host (dx_platform_uuid); consumer app hashes the UUID into its licence hardware ID */
    { "VMA2MACOSAP", "IOPlatformExpertDevice", 0, 0, 0x10000012dul },
};
#define NENTRIES ((int)(sizeof entries / sizeof *entries))
static u32 entry_port[NENTRIES];
#define E_PLATFORM 4

/* 10.INIX-758: the host's platform UUID, upper-case 8-4-4-4-12 as IOPlatformUUID shows it: DXRUN_PLATFORM_UUID when set (a UUID), else a keyed
 * SHA-256 of the Linux machine ID (/etc/machine-id, then /var/lib/dbus/machine-id), else of the boot ID (changes at each boot). Stable for the machine as the Mac's is; gethostuuid
 * answers the same (on the Mac gethostuuid equals IOPlatformUUID). */
const char *dx_platform_uuid(void)
{
    static char u[37];
    if (__atomic_load_n(&u[0], __ATOMIC_ACQUIRE)) return u;
    char hex[33]; int nh = 0, from_file = 0;
    const char *v = 0;
    for (int j = 0; j < dx.nkeepenv; j++) if (!strncmp(dx.keepenv[j], "DXRUN_PLATFORM_UUID=", 20)) v = dx.keepenv[j] + 20;
    static const char *files[] = { "/etc/machine-id", "/var/lib/dbus/machine-id", "/proc/sys/kernel/random/boot_id" };
    char b[128];
    for (int f = -1; f < 3 && nh < 32; f++) {
        const char *src = v;
        if (f >= 0) {
            long fd = lsys4(L_openat, L_AT_FDCWD, files[f], L_O_CLOEXEC, 0); if (fd < 0) continue;
            long n = lsys3(L_read, fd, b, sizeof b - 1); lsys1(L_close, fd); if (n <= 0) continue;
            b[n] = 0; src = b;
        }
        if (!src) continue;
        nh = 0; from_file = f >= 0;
        for (const char *q = src; *q && nh < 32; q++) {
            char c = *q;
            if (c >= 'a' && c <= 'f') c = (char)(c - 32);
            if ((c >= '0' && c <= '9') || (c >= 'A' && c <= 'F')) hex[nh++] = c;
        }
    }
    /* machine-id(5): the machine ID is confidential, so a program gets a hash of it, never the ID itself (consumer app sends a hash of this
     * UUID to its licence server). A UUID from DXRUN_PLATFORM_UUID is used as given. */
    if (from_file && nh == 32) {
        u8 in[64], h[32]; static const char key[] = "dxrun IOPlatformUUID 10.INIX-758 ";
        size_t kl = sizeof key - 1; memcpy(in, key, kl); memcpy(in + kl, hex, 32);
        dx_sha256(in, kl + 32, h);
        for (int k = 0; k < 16; k++) { hex[2 * k] = "0123456789ABCDEF"[h[k] >> 4]; hex[2 * k + 1] = "0123456789ABCDEF"[h[k] & 15]; }
    }
    while (nh < 32) hex[nh++] = '0';
    char t[37];
    for (int i = 0, k = 0; i < 36; i++) t[i] = (i == 8 || i == 13 || i == 18 || i == 23) ? '-' : hex[k++];
    t[36] = 0;
    memcpy(u + 1, t + 1, 36);                       /* every thread computes the same bytes; u[0] set last tells a reader the rest is there */
    __atomic_store_n(&u[0], t[0], __ATOMIC_RELEASE);
    return u;
}

/* the serial number: 10 characters of Apple's alphabet (digits and capitals without I and O), from the UUID */
static const char *platform_serial(void)
{
    static char s[11];
    if (s[0]) return s;
    static const char al[] = "0123456789ABCDEFGHJKLMNPQRSTUVWXYZ";
    const char *u = dx_platform_uuid(); u64 h = 1469598103934665603ul;
    for (const char *q = u; *q; q++) { h ^= (u8)*q; h *= 1099511628211ul; }
    for (int i = 0; i < 10; i++) { s[i] = al[h % 34]; h /= 34; if (!h) h = 0x9e3779b97f4a7c15ul; }
    return s;
}

/* ---- 10.INIX-758: the platform expert's properties, as the Mac oracle's VirtualMac2,1 shows them (ioreg -rd1 -c IOPlatformExpertDevice,
 * run 43564273866): the same 25 keys and value types; the identity values come from dx_platform_uuid. ---- */
enum { S_DICT = 0x01, S_ARRAY = 0x02, S_SET = 0x03, S_NUMBER = 0x04, S_SYMBOL = 0x08, S_STRING = 0x09, S_DATA = 0x0a, S_BOOL = 0x0b, S_OBJECT = 0x0c };
struct ioprop { const char *key; int type; const char *val; u32 len; int pad; }; /* data: len bytes; pad: the string, then zeros to len */
#define PD(k, v) { k, S_DATA, v, sizeof v, 0 }   /* data: the bytes of a literal with its NUL, as the device tree holds them */
static const struct ioprop platform_props[] = {
    PD("#address-cells", "\x02\x00\x00"), PD("AAPL,phandle", "\x01\x00\x00"), { "serial-number", S_DATA, 0, 32, 1 },
    { "IOBusyInterest", S_STRING, "IOCommand is not serializable", 0 }, PD("target-type", "VMA2MACOS"),
    { "platform-name", S_DATA, "vmapple2", 32, 1 }, PD("name", "device-tree"), PD("secure-root-prefix", "md"), { "region-info", S_DATA, "B/A", 32, 1 },
    PD("manufacturer", "Apple Inc."), PD("target-sub-type", "VMA2MACOSAP"), PD("compatible", "VMA2MACOSAP\0VirtualMac2,1\0AppleVirtualPlatformARM"),
    { "config-number", S_DATA, "", 64, 1 }, { "IOPlatformSerialNumber", S_STRING, 0, 0 }, PD("time-stamp", "Sat Apr 18 16:30:27 PDT 2026"),
    PD("clock-frequency", "\x00\x36\x6e"), PD("model", "VirtualMac2,1"), PD("device-tree-tag", "EmbeddedDeviceTrees-11156.120.31"),
    { "mlb-serial-number", S_DATA, 0, 32, 1 }, { "model-number", S_DATA, "VM0001", 32, 1 }, { "IOConsoleSecurityInterest", S_STRING, "IOCommand is not serializable", 0 },
    { "IONWInterrupts", S_STRING, "IONWInterrupts", 0 }, PD("device_type", "bootrom"), PD("#size-cells", "\x02\x00\x00"), { "IOPlatformUUID", S_STRING, 0, 0 },
};
#undef PD
#define NPROPS ((int)(sizeof platform_props / sizeof *platform_props))

/* OSSerializeBinary (libkern/c++/OSSerializeBinary.cpp): a signature word, then per object a word (end-of-collection bit 31, type in
 * bits 24-30, length in 0-23) and its bytes padded to 4 */
struct ser { u8 *b; u32 n, cap; };
static void ser_put(struct ser *z, u32 type, int end, const void *p, u32 len, u32 bytes)
{
    if (z->n + 4 + ((bytes + 3) & ~3u) > z->cap) { z->n = z->cap + 1; return; }
    *(u32 *)(z->b + z->n) = (end ? 0x80000000u : 0) | type << 24 | len; z->n += 4;
    memset(z->b + z->n, 0, (bytes + 3) & ~3u); if (p) memcpy(z->b + z->n, p, bytes); z->n += (bytes + 3) & ~3u;
}
static void ser_prop(struct ser *z, const struct ioprop *pr, int end)
{
    const char *v = pr->val;
    if (!strcmp(pr->key, "IOPlatformUUID")) v = dx_platform_uuid();
    else if (!strcmp(pr->key, "IOPlatformSerialNumber") || !strcmp(pr->key, "serial-number") || !strcmp(pr->key, "mlb-serial-number")) v = platform_serial();
    if (pr->type == S_STRING) { u32 l = (u32)strlen(v); ser_put(z, S_STRING, end, v, l, l); return; }
    char d[64]; memset(d, 0, sizeof d);
    u32 l = pr->len > sizeof d ? sizeof d : pr->len;
    if (v) { size_t c = pr->pad ? strlen(v) : l; memcpy(d, v, c < l ? c : l); }
    ser_put(z, S_DATA, end, d, l, l);
}
/* KEY's value (KEY null: the whole property table as a dictionary) of entry E; the length, 0 when E has no such property */
static u32 ser_props(int e, const char *key, u8 *buf, u32 cap)
{
    struct ser z = { buf, 0, cap };
    if (e != E_PLATFORM) { if (key) return 0; *(u32 *)buf = 0xd3; z.n = 4; ser_put(&z, S_DICT, 1, 0, 0, 0); return z.n; }
    *(u32 *)buf = 0xd3; z.n = 4;
    if (key) {
        for (int i = 0; i < NPROPS; i++) if (!strcmp(platform_props[i].key, key)) { ser_prop(&z, &platform_props[i], 1); return z.n > cap ? 0 : z.n; }
        return 0;
    }
    ser_put(&z, S_DICT, 1, 0, 2 * NPROPS, 0);
    for (int i = 0; i < NPROPS; i++) {
        u32 kl = (u32)strlen(platform_props[i].key) + 1;
        ser_put(&z, S_SYMBOL, 0, platform_props[i].key, kl, kl);
        ser_prop(&z, &platform_props[i], i == NPROPS - 1);
    }
    return z.n > cap ? 0 : z.n;
}

/* the reply of the *_bin_buf routines (device.defs): the bytes go to the caller's buffer when they fit, else out of line, as xnu's
 * is_io_registry_entry_get_property_bin_buf does. Reply (iokitmig.h): header, body (1 descriptor), OOL descriptor, NDR, bufsize (u64), propertiesCnt. */
static void reply_bin_buf(u32 reply, u32 id, const u8 *data, u32 len, u64 buf, u64 bufsize)
{
    u32 m[16]; memset(m, 0, sizeof m);
    m[0] = 0x80000000u; /* MACH_MSGH_BITS_COMPLEX */
    m[6] = 1;
    u64 a = 0; u32 cnt = 0;
    if (buf && len <= bufsize) { memcpy((void *)buf, data, len); bufsize = len; }
    else {
        a = (u64)lsys6(L_mmap, 0, (len + 0x3fff) & ~0x3fffu, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0);
        if (a > (u64)-4096) { dx_reply_rc(reply, id, kIOReturnNoMemory); return; }
        memcpy((void *)a, data, len); cnt = len; bufsize = 0;
    }
    *(u64 *)(m + 7) = a; m[9] = 1u << 24 | 1u << 8; m[10] = cnt; /* deallocate 0, copy VIRTUAL, type OOL memory */
    m[11] = 0; m[12] = 1;                                         /* NDR */
    m[13] = (u32)bufsize; m[14] = (u32)(bufsize >> 32); m[15] = cnt;
    dx_reply_raw(reply, id, m, sizeof m);
}
static u32 main_port;
/* a new object under iolock, or the reply of a full table (the objects are never freed) */
#define NEWOBJ(var, ty) int var = new_obj(ty); if (var < 0) { dx_unlock(&iolock); dx_reply_rc(reply, id, kIOReturnNoResources); return 0; }

static int new_obj(int type)
{
    for (int i = 1; i < (int)(sizeof objs / sizeof *objs); i++) if (objs[i].type == O_FREE) { memset(&objs[i], 0, sizeof objs[i]); objs[i].type = type; return i; }
    return -1;
}

/* the port of an object, made once */
static u32 obj_port(int o)
{
    if (!objs[o].name) objs[o].name = dx_kobject_port(o);
    return objs[o].name;
}

u32 dx_iokit_main_port(void)
{
    dx_lock(&iolock);
    if (!main_port) { int o = new_obj(O_MAIN); main_port = obj_port(o); }
    dx_unlock(&iolock);
    return main_port;
}

static u32 entry_obj_port(int e)
{
    if (!entry_port[e]) { int o = new_obj(O_ENTRY); objs[o].entry = e; entry_port[e] = obj_port(o); }
    return entry_port[e];
}

/* ---- binary serialisation (OSSerializeBinary): enough to read a matching dictionary of strings, symbols, numbers, booleans ---- */
/* find the string value of KEY at the top level of a binary-serialised dictionary; returns its length, or -1 */
static int ser_find_string(const u8 *buf, u32 len, const char *key, char *out, u32 cap)
{
    if (len < 8 || *(const u32 *)buf != 0xd3) return -1;
    u32 off = 4; int depth = 0; int want = 0; int is_key = 0; int top = 0;
    while (off + 4 <= len) {
        u32 w = *(const u32 *)(buf + off); off += 4;
        u32 type = (w >> 24) & 0x7f, n = w & 0xffffff; int end = (w >> 31) & 1;
        u32 adv = 0;
        if (type == S_DICT && depth == 0 && !top) { top = 1; depth = 1; is_key = 1; continue; }
        if (type == S_SYMBOL || type == S_STRING || type == S_DATA) adv = (n + 3) & ~3u;
        else if (type == S_NUMBER) adv = 8;
        if (off + adv > len) return -1;
        if (depth == 1) {
            if (is_key && type == S_SYMBOL) want = !strcmp((const char *)(buf + off), key);
            else if (!is_key && want && (type == S_STRING || type == S_SYMBOL)) {
                u32 l = type == S_SYMBOL && n ? n - 1 : n;
                if (l >= cap) l = cap - 1;
                memcpy(out, buf + off, l); out[l] = 0; return (int)l;
            } else if (!is_key) want = 0;
            if (type == S_DICT || type == S_ARRAY || type == S_SET) { if (n) depth++; }
            is_key = !is_key;
        } else if (type == S_DICT || type == S_ARRAY || type == S_SET) { if (n) depth++; }
        off += adv;
        if (end && depth > 1) depth--;
    }
    return -1;
}

static int match(const u8 *m, u32 len)
{
    char v[128];
    if (ser_find_string(m, len, "IOProviderClass", v, sizeof v) >= 0)
        for (int e = 0; e < NENTRIES; e++) if (!strcmp(entries[e].cls, v) || (entries[e].isa && !strcmp(entries[e].isa, v))) return e;
    if (ser_find_string(m, len, "IONameMatch", v, sizeof v) >= 0)
        for (int e = 0; e < NENTRIES; e++) if (!strcmp(entries[e].name, v)) return e;
    return -1;
}

/* ---- replies ---- */
static void reply_string(u32 reply, u32 id, const char *s)
{
    u32 out[3 + 2 + 32]; u32 l = (u32)strlen(s) + 1; if (l > 128) l = 128;
    out[0] = 0; out[1] = 1; out[2] = 0; out[3] = 0; out[4] = l;
    memset(out + 5, 0, 128); memcpy(out + 5, s, l);
    dx_reply_simple(reply, id, out, 5 + (l + 3) / 4);
}

static void dump(u32 id, u32 *req, u32 size)
{
    DX_TRACE(1, "dxrun: iokit MIG %u size %u not implemented:", id, size);
    for (u32 i = 0; i < size / 4 && i < 64; i++) DX_TRACE(1, " %08x", req[i]);
    DX_TRACE(1, "\n");
}

int dx_iokit_server(int o, u32 *req, u32 size, u32 reply)
{
    u32 id = req[5];
    u32 *a = req + 8; /* after header + NDR, simple messages */
    dx_lock(&iolock);
    struct ioobj *ob = &objs[o];
    int type = ob->type, e = ob->entry;
    dx_unlock(&iolock);
    DX_TRACE(1, "dxrun: iokit MIG %u on object %d (type %d entry %d)\n", id, o, type, e);
    switch (id) {
    case 2800: /* io_object_get_class */
        if (type == O_ENTRY) { reply_string(reply, id, entries[e].cls); return 0; }
        if (type == O_ITER) { reply_string(reply, id, "IOUserIterator"); return 0; }
        if (type == O_CONN) { reply_string(reply, id, dx_iosurface_class()); return 0; }
        dx_reply_rc(reply, id, kIOReturnBadArgument); return 0;
    case 2810: /* io_registry_entry_get_name */
    case 2843: /* io_registry_entry_get_name_in_plane: same name in the one plane shown */
        if (type != O_ENTRY) { dx_reply_rc(reply, id, kIOReturnBadArgument); return 0; }
        reply_string(reply, id, entries[e].name); return 0;
    case 2827: { /* io_registry_get_root_entry */
        dx_lock(&iolock); u32 p = entry_obj_port(0); dx_unlock(&iolock);
        dx_reply_port1(reply, id, p, 19 /* COPY_SEND */, NULL, 0); return 0;
    }
    case 2871: { /* io_registry_entry_get_registry_entry_id */
        if (type != O_ENTRY) { dx_reply_rc(reply, id, kIOReturnBadArgument); return 0; }
        u32 out[6] = { 0, 1, 0, 0, (u32)entries[e].id, (u32)(entries[e].id >> 32) };
        dx_reply_simple(reply, id, out, 5); /* NDR, RetCode, uint64 (packed at 4) */
        return 0;
    }
    case 2880: { /* io_service_get_matching_service_bin(main, matching: io_struct_inband_t) -> service */
        u32 cnt = a[0]; if (cnt > size - 36) cnt = size - 36;
        int m = match((const u8 *)(a + 1), cnt);
        if (m < 0) { dx_reply_rc(reply, id, kIOReturnNotFound); return 0; }
        dx_lock(&iolock); u32 p = entry_obj_port(m); dx_unlock(&iolock);
        dx_reply_port1(reply, id, p, 19, NULL, 0); return 0;
    }
    case 2881: { /* io_service_get_matching_services_bin -> iterator */
        u32 cnt = a[0]; if (cnt > size - 36) cnt = size - 36;
        int m = match((const u8 *)(a + 1), cnt);
        dx_lock(&iolock);
        NEWOBJ(it, O_ITER); objs[it].entry = m; objs[it].pos = 0;
        u32 p = obj_port(it);
        dx_unlock(&iolock);
        dx_reply_port1(reply, id, p, 19, NULL, 0); return 0;
    }
    case 2802: { /* io_iterator_next */
        if (type != O_ITER) { dx_reply_rc(reply, id, kIOReturnBadArgument); return 0; }
        dx_lock(&iolock);
        int m = ob->entry, pos = ob->pos++;
        u32 p = ob->nlist ? (pos < ob->nlist ? entry_obj_port(ob->list[pos]) : 0) : m >= 0 && pos == 0 ? entry_obj_port(m) : 0;
        dx_unlock(&iolock);
        if (!p) { dx_reply_rc(reply, id, kIOReturnNoDevice); return 0; }
        dx_reply_port1(reply, id, p, 19, NULL, 0); return 0;
    }
    case 2803: dx_lock(&iolock); ob->pos = 0; dx_unlock(&iolock); dx_reply_rc(reply, id, 0); return 0; /* io_iterator_reset */
    case 2834: { u32 out[4] = { 0, 1, 0, 1 }; dx_reply_simple(reply, id, out, 4); return 0; } /* io_iterator_is_valid */
    case 2801: { /* io_object_conforms_to(object, className) -> conforms */
        int c = 0;
        if (type == O_ENTRY) { const char *cn = (const char *)(a + 2); c = !strcmp(cn, entries[e].cls) || (entries[e].isa && !strcmp(cn, entries[e].isa)) || !strcmp(cn, "IORegistryEntry") || (e > 0 && !strcmp(cn, "IOService")); }
        u32 out[4] = { 0, 1, 0, (u32)c }; dx_reply_simple(reply, id, out, 4); return 0;
    }
    case 2809: { /* io_registry_entry_from_path(main, path: io_string_t): 12.INIX-677, securityd asks for "IOPower:/IOPowerConnection/IOPMrootDomain" */
        u32 cnt = a[1]; const char *path = (const char *)(a + 2);
        if (cnt > size - 40) cnt = size - 40;
        int m = -1;
        for (int k = 0; k < NENTRIES; k++) {
            size_t n = strlen(entries[k].name);
            if (k && cnt > n && path[cnt - 1] == 0 && cnt - 1 >= n + 1 && path[cnt - 2 - n] == '/' && !memcmp(path + cnt - 1 - n, entries[k].name, n)) m = k;
        }
        if (m < 0) { dx_reply_port1(reply, id, 0, 19, NULL, 0); return 0; } /* MACH_PORT_NULL, as IORegistryEntryFromPath for an unknown path */
        dx_lock(&iolock); u32 p = entry_obj_port(m); dx_unlock(&iolock);
        dx_reply_port1(reply, id, p, 19, NULL, 0); return 0;
    }
    case 2862: { /* io_service_open_extended(service, owningTask, connect_type, ndr, properties) -> result, connection */
        /* 12.INIX-677: IOPMrootDomain opens too (IORegisterForSystemPower), but takes no methods */
        if (type != O_ENTRY || (strcmp(entries[e].cls, "IOSurfaceRoot") && strcmp(entries[e].cls, "IOPMrootDomain"))) {
            u32 ex[3] = { 0, 1, (u32)kIOReturnUnsupported };
            dx_reply_port1(reply, id, 0, 19, ex, 3); return 0;
        }
        u32 ctype = req[1] >= 72 ? req[15] : 0; /* header 24, body 4, port 12, ool 16, NDR 8, connect_type */
        dx_lock(&iolock);
        NEWOBJ(c, O_CONN); objs[c].entry = e; objs[c].conn_type = (int)ctype;
        u32 p = obj_port(c);
        dx_unlock(&iolock);
        u32 ex[3] = { 0, 1, kIOReturnSuccess };
        dx_reply_port1(reply, id, p, 19, ex, 3); return 0;
    }
    case 2869: { /* io_service_add_interest_notification_64(service, type_of_interest, wake_port, reference) -> notification:
                  * 12.INIX-677, IORegisterForSystemPower; the notification object never fires (no sleep or wake happens here) */
        if (type != O_ENTRY) { dx_reply_rc(reply, id, kIOReturnBadArgument); return 0; }
        dx_lock(&iolock); NEWOBJ(n, O_ITER); objs[n].entry = -1; u32 p = obj_port(n); dx_unlock(&iolock);
        dx_reply_port1(reply, id, p, 19, NULL, 0); return 0;
    }
    case 2884: { /* io_service_add_notification_bin_64(main, notification_type: io_name_t, matching: io_struct_inband_t,
                  * wake_port, reference) -> notification. 10.INIX-734: diskarbitrationd asks for IOMedia's first-match and terminated
                  * notifications at start and exits 70 when the call fails (published DAMain.c). The notification is an iterator of the
                  * entries that match now (none for IOMedia: no disk is shown here); it never fires later, as nothing appears or goes.
                  * Layout: header 24, body 4, port descriptor 12, NDR 8, then the name (offset, count, bytes padded to 4), the matching
                  * dictionary (count, bytes padded to 4) and the reference. */
        u8 *b = (u8 *)req; u32 off = 48 + 4;
        if (size < off + 4) { dx_reply_rc(reply, id, MIG_BAD_ID); return 0; }
        u32 ncnt = *(u32 *)(b + off); off += 4 + ((ncnt + 3) & ~3u);
        if (ncnt > 128 || size < off + 4) { dx_reply_rc(reply, id, MIG_BAD_ID); return 0; }
        u32 mcnt = *(u32 *)(b + off); off += 4;
        if (mcnt > size - off) mcnt = size - off;
        int m = match(b + off, mcnt);
        dx_lock(&iolock); NEWOBJ(it, O_ITER); objs[it].entry = m; objs[it].pos = 0; u32 p = obj_port(it); dx_unlock(&iolock);
        dx_reply_port1(reply, id, p, 19, NULL, 0); return 0;
    }
    case 2813:   /* io_registry_entry_get_child_iterator(entry, plane) -> iterator: 10.INIX-758, IORegistryEntryGetChildIterator */
    case 2814: { /* io_registry_entry_get_parent_iterator(entry, plane) -> iterator: IORegistryEntryGetParentEntry. One plane is shown */
        if (type != O_ENTRY) { dx_reply_rc(reply, id, kIOReturnBadArgument); return 0; }
        dx_lock(&iolock);
        NEWOBJ(it, O_ITER); objs[it].entry = -1; objs[it].pos = 0;
        if (id == 2814) { if (entries[e].parent >= 0) objs[it].list[objs[it].nlist++] = entries[e].parent; }
        else for (int k = 0; k < NENTRIES && objs[it].nlist < 8; k++) if (entries[k].parent == e) objs[it].list[objs[it].nlist++] = k;
        u32 p = obj_port(it);
        dx_unlock(&iolock);
        dx_reply_port1(reply, id, p, 19, NULL, 0); return 0;
    }
    case 2888:   /* io_registry_entry_get_properties_bin_buf(entry, buf, inout bufsize) -> properties: 10.INIX-758, IORegistryEntryCreateCFProperties */
    case 2889: { /* io_registry_entry_get_property_bin_buf(entry, plane, property_name, options, buf, inout bufsize) -> properties:
                  * IORegistryEntryCreateCFProperty. Strings are offset, count (with the NUL), bytes padded to 4. A missing property is
                  * kIOReturnNotFound, and IOKitLib returns NULL for it, as on the Mac. */
        if (type != O_ENTRY) { dx_reply_rc(reply, id, kIOReturnBadArgument); return 0; }
        u8 *b = (u8 *)req; u32 off = 32; char key[129]; const char *kp = NULL;
        if (id == 2889) {
            if (size < off + 8) { dx_reply_rc(reply, id, MIG_BAD_ID); return 0; }
            u32 pc = *(u32 *)(b + off + 4); off += 8 + ((pc + 3) & ~3u);
            if (pc > 128 || size < off + 8) { dx_reply_rc(reply, id, MIG_BAD_ID); return 0; }
            u32 kc = *(u32 *)(b + off + 4); off += 8;
            if (kc > 128 || size < off + ((kc + 3) & ~3u) + 4 + 16) { dx_reply_rc(reply, id, MIG_BAD_ID); return 0; }
            memcpy(key, b + off, kc); key[kc] = 0; kp = key; off += (kc + 3) & ~3u;
            off += 4; /* options */
        }
        if (size < off + 16) { dx_reply_rc(reply, id, MIG_BAD_ID); return 0; }
        u64 ubuf = *(u64 *)(b + off), ubsz = *(u64 *)(b + off + 8);
        u8 out[4096]; u32 n = ser_props(e, kp, out, sizeof out);
        if (!n) { dx_reply_rc(reply, id, kIOReturnNotFound); return 0; }
        reply_bin_buf(reply, id, out, n, ubuf, ubsz);
        return 0;
    }
    case 2816: dx_reply_rc(reply, id, 0); return 0; /* io_service_close */
    case 2877: { /* io_server_version: IOKitLib serialises matching dictionaries in the binary format from 20140421 on (IOKitUser IOKitLib.c) */
        u64 v = 20140421;
        u32 out[5] = { 0, 1, 0, (u32)v, (u32)(v >> 32) };
        dx_reply_simple(reply, id, out, 5); return 0;
    }
    case 2865: /* io_connect_method */
    case 2872: /* io_connect_method_var_output */
        if (type != O_CONN) { dx_reply_rc(reply, id, kIOReturnBadArgument); return 0; }
        if (strcmp(entries[ob->entry].cls, "IOSurfaceRoot")) { dx_reply_rc(reply, id, kIOReturnUnsupported); return 0; }
        return dx_iosurface_method(id, req, size, reply);
    default:
        dump(id, req, size);
        if (dx.strict) dx_fatal("iokit MIG id %u not implemented", id);
        dx_reply_rc(reply, id, MIG_BAD_ID);
        return 0;
    }
}
