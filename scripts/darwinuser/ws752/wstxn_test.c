/* Build with a host C compiler. No Darwin SDK or root is required. */
#include <assert.h>
#include <stdio.h>
#include "wstxn.h"

static const uint64_t reader = UINT64_C(1);
static const uint64_t other = UINT64_C(1) << 63;

static void append(struct txn_log *log, unsigned i, uint64_t pending)
{
    txn_append(log, (struct txn){ .gen = 13 + 4 * i, .seq = 0xc0 + 0x1c * i, .pending = pending });
}

static void expect_read(struct txn_log *log, uint64_t client, unsigned i)
{
    struct txn entry;
    assert(txn_read(log, client, &entry));
    assert(entry.gen == 13 + 4 * i);
    assert(entry.seq == 0xc0 + 0x1c * i);
}

static void transactions_are_read_once_by_each_client(void)
{
    struct txn_log log = {0};
    struct txn entry;

    append(&log, 0, reader | other);
    append(&log, 1, reader);
    append(&log, 2, reader | other);
    assert(!txn_read(&log, UINT64_C(2), &entry));
    expect_read(&log, reader, 0);
    expect_read(&log, reader, 1);
    expect_read(&log, other, 0);
    assert(log.count == 1);
    txn_disconnect(&log, other);
    assert(log.count == 1);
    assert(!txn_read(&log, other, &entry));
    expect_read(&log, reader, 2);
    assert(log.count == 0);

    append(&log, 3, other);
    txn_disconnect(&log, other);
    assert(log.count == 0);

    for (unsigned i = 0; i < 1025; i++) {
        append(&log, i, reader);
        expect_read(&log, reader, i);
        assert(log.count == 0);
    }

    for (unsigned i = 0; i < 1025; i++) {
        append(&log, i, reader | other);
        expect_read(&log, reader, i);
        assert(log.count <= TXN_LOG_LIMIT);
    }
    assert(log.count == TXN_LOG_LIMIT);
    for (unsigned i = 1025 - TXN_LOG_LIMIT; i < 1025; i++) expect_read(&log, other, i);
    assert(log.count == 0);
    assert(!txn_read(&log, other, &entry));
}

/* mo-734w4v: the input events */

/* A left click at 250,1004 as CGEventPost sent it to wshost under dxrun (our own probe): the entry of routine 32025 */
static const uint32_t click[] = {
    0, 0x174, 0x03000000, 0x14035, 0, 0x14036, 0, 0x14037, 1, 0x2c038, 0x7a43, 0x7b44, 0x2c039, 0, 0, 0x1003a, 0, 0, 0x1403b, 0x20000000,
    0x14033, 0, 0x14034, 0, 0x14029, 0x1581, 0x1402b, 1000, 0x1402c, 1000, 0x14065, 0, 0x1002a, 0, 0, 0x1402d, 0, 0x14066, 0x3f, 0x14067, 0,
    0x14068, 0, 0x10057, 0, 0, 0x14028, 0, 0x24027, 0, 0, 0x14055, 0, 0x14069, 0, 0x1406a, 0, 0x1406b, 0, 0x14001, 1, 0x1c002, 0x803f, 0x14003, 0,
    0x14007, 0, 0x14059, 0, 0x1405a, 0, 0x1405b, 0, 0x1405c, 0, 0x1406c, 1, 0x1403c, 0, 0x1003d, 0, 0, 0x1003e, 0, 0, 0x1403f, 0,
    0x1406d, 0, 0x1406e, 0, 0x1406f, 0, 0x14070, 0 };

static unsigned char e[WSE_MAX];

/* A copy of the click with one word changed, and the number of its bytes */
static unsigned with(unsigned word, uint32_t value)
{
    memcpy(e, click, sizeof click);
    if (word < sizeof click / 4) wse_wr(e + 4 * word, value);
    return sizeof click;
}

static void a_click_is_valid_and_its_fields_are_found(void)
{
    unsigned n = with(~0u, 0);
    assert(wse_valid(e, n));
    assert(wse_u32(e, WSE_TYPE) == WSE_LEFT_DOWN);
    assert(wse_float(wse_field(e, WSE_LOCATION, 8)) == 250 && wse_float(wse_field(e, WSE_LOCATION, 8) + 4) == 1004);
    assert(!wse_field(e, 0x7f, 4));                 /* a field that the event does not have */
    assert(!wse_field(e, WSE_LOCATION, 4));         /* a field with another size */
}

static void broken_entries_are_refused(void)
{
    unsigned n = with(~0u, 0);
    for (unsigned k = 0; k < n; k++) assert(!wse_valid(e, k));   /* cut at every byte */
    assert(!wse_valid(e, WSE_MAX + 4));
    assert(!wse_valid(e, with(0, 1)));              /* another kind of entry */
    assert(!wse_valid(e, with(1, 0x178)));          /* the size is not the entry's */
    assert(!wse_valid(e, with(2, 0x02000000)));     /* another version */
    assert(!wse_valid(e, with(3, 0x12035)));        /* a type of field that we do not know */
    assert(!wse_valid(e, with(3, 0xffff4035)));     /* more values than the entry has bytes */
    assert(!wse_valid(e, with(3, 0xffff0035)));
}

static void an_address_fills_the_words_of_the_window_server(void)
{
    struct wse_target t = { .window = 56, .connection = 0x21817, .pid = 10008, .asn = 0x1001, .x = 100, .y = 868, .time = UINT64_C(0x1122334455) };
    unsigned n = with(~0u, 0);
    wse_address(e, &t);
    assert(wse_valid(e, n));
    assert(wse_u32(e, WSE_WINDOW) == 56 && wse_u32(e, WSE_CONNECTION) == 0x21817 && wse_u32(e, WSE_TARGET_PID) == 10008);
    assert(wse_u32(e, WSE_POINTER_WINDOW) == 56 && wse_u32(e, WSE_POINTER_WINDOW_ACCEPTS) == 56);
    assert(wse_rd(wse_field(e, WSE_TARGET_PSN, 8)) == 0x1001);
    assert(!memcmp(wse_field(e, WSE_TIME, 8), &t.time, 8));
    assert(wse_float(wse_field(e, WSE_WINDOW_LOCATION, 8)) == 150 && wse_float(wse_field(e, WSE_WINDOW_LOCATION, 8) + 4) == 136);
    assert(wse_float(wse_field(e, WSE_LOCATION, 8)) == 250);     /* the place on the screen stays */
}

static void a_key_has_no_place_in_the_window(void)
{
    struct wse_target t = { .window = 56, .connection = 1, .x = 10, .y = 10 };
    with(8, 10);                                    /* a key event */
    wse_address(e, &t);
    assert(wse_u32(e, WSE_WINDOW) == 56 && wse_u32(e, WSE_POINTER_WINDOW) == 0);
    assert(wse_rd(wse_field(e, WSE_WINDOW_LOCATION, 8)) == 0);
}

static void each_client_reads_its_own_events_in_order(void)
{
    static struct wse_queue q;
    static unsigned char out[4 * WSE_MAX];
    unsigned n = with(~0u, 0);
    for (uint32_t i = 0; i < 4; i++) { wse_set_u32(e, WSE_WINDOW, i); wse_push(&q, i % 2 ? 7 : 5, e, n); }
    assert(wse_waiting(&q, 5) && wse_waiting(&q, 7) && !wse_waiting(&q, 6));
    assert(wse_take(&q, 5, out, 2 * n - 1) == n && wse_u32(out, WSE_WINDOW) == 0);   /* room for one event only */
    assert(wse_take(&q, 5, out, sizeof out) == n && wse_u32(out, WSE_WINDOW) == 2);
    assert(!wse_waiting(&q, 5) && wse_take(&q, 5, out, sizeof out) == 0);
    assert(wse_take(&q, 7, out, sizeof out) == 2 * n && wse_u32(out, WSE_WINDOW) == 1 && wse_u32(out + n, WSE_WINDOW) == 3);
}

static void a_full_queue_loses_its_oldest_event_and_a_client_that_ends_leaves_none(void)
{
    static struct wse_queue q;
    static unsigned char out[WSE_MAX];
    unsigned n = with(~0u, 0);
    for (uint32_t i = 0; i <= WSE_QUEUE; i++) { wse_set_u32(e, WSE_WINDOW, i); wse_push(&q, 5, e, n); }
    assert(q.count == WSE_QUEUE);
    assert(wse_take(&q, 5, out, n) == n && wse_u32(out, WSE_WINDOW) == 1);
    wse_push(&q, 7, e, n);
    wse_disconnect(&q, 5);
    assert(q.count == 1 && wse_waiting(&q, 7));
}

int main(void)
{
    transactions_are_read_once_by_each_client();
    puts("ok transaction history is reclaimed and stalled clients have a bounded backlog");
    a_click_is_valid_and_its_fields_are_found();
    broken_entries_are_refused();
    an_address_fills_the_words_of_the_window_server();
    a_key_has_no_place_in_the_window();
    each_client_reads_its_own_events_in_order();
    a_full_queue_loses_its_oldest_event_and_a_client_that_ends_leaves_none();
    puts("ok input events are checked, addressed and handed to their own client in order");
    return 0;
}
