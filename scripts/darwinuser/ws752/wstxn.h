#ifndef WSTXN_H
#define WSTXN_H
/* What routine 30117 hands out to a client: the display transactions, and the input events (mo-734w4v). */

#include <stdint.h>
#include <string.h>

#define TXN_LOG_LIMIT 256

struct txn {
    unsigned seq, gen;
    uint64_t pending;
};

struct txn_log {
    struct txn entries[TXN_LOG_LIMIT];
    unsigned count;
};

static void txn_remove(struct txn_log *log, unsigned index)
{
    log->count--;
    memmove(&log->entries[index], &log->entries[index + 1],
            (log->count - index) * sizeof log->entries[0]);
}

/* Keep the newest records if a client stops reading. The display state is independent of the log. */
static void txn_append(struct txn_log *log, struct txn entry)
{
    if (log->count == TXN_LOG_LIMIT) txn_remove(log, 0);
    log->entries[log->count++] = entry;
}

static int txn_read(struct txn_log *log, uint64_t client, struct txn *entry)
{
    for (unsigned i = 0; i < log->count; i++) {
        struct txn *next = &log->entries[i];
        if (!(next->pending & client)) continue;
        *entry = *next;
        next->pending &= ~client;
        if (!next->pending) txn_remove(log, i);
        return 1;
    }
    return 0;
}

static void txn_disconnect(struct txn_log *log, uint64_t client)
{
    unsigned kept = 0;
    for (unsigned i = 0; i < log->count; i++) {
        struct txn entry = log->entries[i];
        entry.pending &= ~client;
        if (entry.pending) log->entries[kept++] = entry;
    }
    log->count = kept;
}

/* mo-734w4v: input events on the WindowServer wire. CGEventPost sends an event to routine 32025, and routine 30117 hands out events in the same layout:
 *   entry  {kind 0, size, record of SIZE bytes}
 *   record {version 0x03000000, then fields {tag, values}}, tag = count << 16 | type << 12 | field
 * The field numbers are the public CGEventField ones where CGEventTypes.h names them (1 click state, 9 key code, 0x5b window under the pointer, ...). The types seen:
 * 0 (64-bit), 1 (bytes, padded to a word), 4 (32-bit), 0xc (32-bit float, big endian). All other words are little endian.
 * Evidence: our own probes' messages (ws_act_ev in wsdata.h, and a click that a probe posted under dxrun). Every length is checked before it is used. */
enum { WSE_WINDOW = 0x33, WSE_CONNECTION = 0x34, WSE_TYPE = 0x37, WSE_LOCATION = 0x38, WSE_WINDOW_LOCATION = 0x39, WSE_TIME = 0x3a, WSE_TARGET_PSN = 0x27, WSE_TARGET_PID = 0x28,
       WSE_POINTER_WINDOW = 0x5b, WSE_POINTER_WINDOW_ACCEPTS = 0x5c };
enum { WSE_LEFT_DOWN = 1, WSE_LEFT_UP = 2, WSE_RIGHT_DOWN = 3, WSE_RIGHT_UP = 4, WSE_MOVED = 5, WSE_LEFT_DRAGGED = 6, WSE_RIGHT_DRAGGED = 7,
       WSE_SCROLL = 22, WSE_OTHER_DOWN = 25, WSE_OTHER_UP = 26, WSE_OTHER_DRAGGED = 27 };
#define WSE_VERSION 0x03000000u
#define WSE_MAX 1024      /* bytes of one entry: a click has 380 */
#define WSE_QUEUE 128     /* events that wait for their clients */

static uint32_t wse_rd(const unsigned char *p) { uint32_t v; memcpy(&v, p, 4); return v; }
static void wse_wr(unsigned char *p, uint32_t v) { memcpy(p, &v, 4); }

/* 1 when the N bytes at E are one event entry whose fields fill it exactly */
static int wse_valid(const unsigned char *e, unsigned n);
/* the values of FIELD in a valid entry when they have BYTES bytes, else NULL */
static unsigned char *wse_field(unsigned char *e, unsigned field, unsigned bytes)
{
    unsigned end = 8 + wse_rd(e + 4);
    for (unsigned o = 12; o < end;) {
        static const unsigned char width[16] = { [0] = 8, [1] = 1, [4] = 4, [0xc] = 4 };
        uint32_t tag = wse_rd(e + o);
        unsigned len = ((tag >> 16) * width[tag >> 12 & 15] + 3) & ~3u;
        if ((tag & 0xfff) == field) return len == bytes ? e + o + 4 : NULL;
        o += 4 + len;
    }
    return NULL;
}
static int wse_valid(const unsigned char *e, unsigned n)
{
    if (n < 16 || n > WSE_MAX || n % 4 || wse_rd(e) != 0 || wse_rd(e + 4) != n - 8 || wse_rd(e + 8) != WSE_VERSION) return 0;
    unsigned o = 12;
    while (o < n) {
        uint32_t tag = wse_rd(e + o);
        unsigned type = tag >> 12 & 15, width = type == 0 ? 8 : type == 1 ? 1 : type == 4 || type == 0xc ? 4 : 0;
        if (!width) return 0;
        unsigned len = ((tag >> 16) * width + 3) & ~3u;   /* at most 65535 * 8 */
        if (len > n - o - 4) return 0;
        o += 4 + len;
    }
    return 1;
}
static uint32_t wse_u32(unsigned char *e, unsigned field) { unsigned char *p = wse_field(e, field, 4); return p ? wse_rd(p) : 0; }
static void wse_set_u32(unsigned char *e, unsigned field, uint32_t v) { unsigned char *p = wse_field(e, field, 4); if (p) wse_wr(p, v); }
static float wse_float(const unsigned char *p) { uint32_t v = __builtin_bswap32(wse_rd(p)); float f; memcpy(&f, &v, 4); return f; }
static void wse_set_float(unsigned char *p, float f) { uint32_t v; memcpy(&v, &f, 4); wse_wr(p, __builtin_bswap32(v)); }

static int wse_is_down(uint32_t t) { return t == WSE_LEFT_DOWN || t == WSE_RIGHT_DOWN || t == WSE_OTHER_DOWN; }
static int wse_is_up(uint32_t t) { return t == WSE_LEFT_UP || t == WSE_RIGHT_UP || t == WSE_OTHER_UP; }
static int wse_is_drag(uint32_t t) { return t == WSE_LEFT_DRAGGED || t == WSE_RIGHT_DRAGGED || t == WSE_OTHER_DRAGGED; }
static int wse_is_pointer(uint32_t t) { return wse_is_down(t) || wse_is_up(t) || wse_is_drag(t) || t == WSE_MOVED || t == WSE_SCROLL; }

/* What the WindowServer adds before it hands an event to its client: the window and its connection, the place in the window (from its top left corner), the time and the target process */
struct wse_target { uint32_t window, connection, pid, asn; double x, y; uint64_t time; };
static void wse_address(unsigned char *e, const struct wse_target *t)
{
    unsigned char *p, *at = wse_field(e, WSE_LOCATION, 8);
    wse_set_u32(e, WSE_WINDOW, t->window);
    wse_set_u32(e, WSE_CONNECTION, t->connection);
    wse_set_u32(e, WSE_TARGET_PID, t->pid);
    if ((p = wse_field(e, WSE_TARGET_PSN, 8))) { wse_wr(p, t->asn); wse_wr(p + 4, 0); }
    if ((p = wse_field(e, WSE_TIME, 8))) memcpy(p, &t->time, 8);
    if (!wse_is_pointer(wse_u32(e, WSE_TYPE))) return;
    wse_set_u32(e, WSE_POINTER_WINDOW, t->window);
    wse_set_u32(e, WSE_POINTER_WINDOW_ACCEPTS, t->window);
    if (at && (p = wse_field(e, WSE_WINDOW_LOCATION, 8))) {
        wse_set_float(p, (float)(wse_float(at) - t->x));
        wse_set_float(p + 4, (float)(wse_float(at + 4) - t->y));
    }
}

/* The events that wait, oldest first. A client that stops reading loses the oldest ones. */
struct wse_queue { unsigned count; struct { uint32_t client; unsigned n; unsigned char e[WSE_MAX]; } q[WSE_QUEUE]; };
static void wse_drop(struct wse_queue *q, unsigned i) { q->count--; memmove(&q->q[i], &q->q[i + 1], (q->count - i) * sizeof q->q[0]); }
static void wse_push(struct wse_queue *q, uint32_t client, const unsigned char *e, unsigned n)
{
    if (q->count == WSE_QUEUE) wse_drop(q, 0);
    q->q[q->count].client = client; q->q[q->count].n = n; memcpy(q->q[q->count].e, e, n); q->count++;
}
/* moves the events of CLIENT to OUT, in order, as far as CAP bytes hold them; the number of bytes */
static unsigned wse_take(struct wse_queue *q, uint32_t client, unsigned char *out, unsigned cap)
{
    unsigned n = 0;
    for (unsigned i = 0; i < q->count;) {
        if (q->q[i].client != client) { i++; continue; }
        if (q->q[i].n > cap - n) break;
        memcpy(out + n, q->q[i].e, q->q[i].n); n += q->q[i].n;
        wse_drop(q, i);
    }
    return n;
}
static int wse_waiting(const struct wse_queue *q, uint32_t client)
{
    for (unsigned i = 0; i < q->count; i++) if (q->q[i].client == client) return 1;
    return 0;
}
static void wse_disconnect(struct wse_queue *q, uint32_t client)
{
    for (unsigned i = 0; i < q->count;) if (q->q[i].client == client) wse_drop(q, i); else i++;
}

#endif
