/* Exercise launchd's copyJobsManagedBy reply through libxpc and machbroker. */
#include <assert.h>
#include <dlfcn.h>
#include <mach/mach.h>
#include <stdio.h>
#include <string.h>
#include <xpc/xpc.h>

typedef void *(*pipe_create_t)(mach_port_t, uint64_t);
typedef int (*pipe_routine_t)(void *, uint64_t, xpc_object_t, xpc_object_t *, uint64_t);
typedef mach_port_t (*extract_mach_recv_t)(xpc_object_t, const char *);
typedef mach_port_t (*copy_mach_send_t)(xpc_object_t, const char *);

static pipe_routine_t routine;
static void *launchd_pipe;

static void check_trampoline_rendezvous(void)
{
    copy_mach_send_t copy_send = (copy_mach_send_t)dlsym(RTLD_DEFAULT, "xpc_dictionary_copy_mach_send");
    assert(copy_send);
    xpc_object_t req = xpc_dictionary_create(NULL, NULL, 0);
    xpc_dictionary_set_string(req, "name", "com.apple.xpc.sim.launchd.rendezvous");
    xpc_object_t rep = NULL;
    assert(routine(launchd_pipe, 0x0cf, req, &rep, 0) == 0 && rep);
    xpc_release(req);
    mach_port_t rdv = copy_send(rep, "port");
    xpc_release(rep);
    assert(MACH_PORT_VALID(rdv));

    mach_port_t sp = MACH_PORT_NULL, reply_port = MACH_PORT_NULL;
    assert(mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &sp) == KERN_SUCCESS);
    assert(mach_port_insert_right(mach_task_self(), sp, sp, MACH_MSG_TYPE_MAKE_SEND) == KERN_SUCCESS);
    assert(mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &reply_port) == KERN_SUCCESS);

    /* 0x2c3 deposit: 40-byte complex message carrying MOVE_RECEIVE -> 36-byte MIG reply (id 0x327, KERN_SUCCESS). */
    struct {
        mach_msg_header_t h;
        mach_msg_body_t bd;
        mach_msg_port_descriptor_t d;
    } dep;
    _Static_assert(sizeof dep == 40, "0x2c3 request must be 40 bytes");
    memset(&dep, 0, sizeof dep);
    dep.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, MACH_MSG_TYPE_MAKE_SEND_ONCE) | MACH_MSGH_BITS_COMPLEX;
    dep.h.msgh_size = sizeof dep;
    dep.h.msgh_remote_port = rdv;
    dep.h.msgh_local_port = reply_port;
    dep.h.msgh_id = 0x2c3;
    dep.bd.msgh_descriptor_count = 1;
    dep.d.name = sp;
    dep.d.disposition = MACH_MSG_TYPE_MOVE_RECEIVE;
    dep.d.type = MACH_MSG_PORT_DESCRIPTOR;
    assert(mach_msg(&dep.h, MACH_SEND_MSG, sizeof dep, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL) == KERN_SUCCESS);

    struct {
        mig_reply_error_t r;
        mach_msg_trailer_t tr;
    } dep_rep;
    memset(&dep_rep, 0, sizeof dep_rep);
    assert(mach_msg(&dep_rep.r.Head, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof dep_rep, reply_port, 5000, MACH_PORT_NULL) == KERN_SUCCESS);
    assert((dep_rep.r.Head.msgh_bits & MACH_MSGH_BITS_COMPLEX) == 0);
    assert(dep_rep.r.Head.msgh_size == sizeof(mig_reply_error_t));
    assert(dep_rep.r.Head.msgh_id == 0x327);
    assert(dep_rep.r.RetCode == KERN_SUCCESS);

    /* 0x2c4 check-in: 24-byte simple header -> 40-byte complex reply (id 0x328) returning the deposited receive right. */
    mach_msg_header_t chk;
    memset(&chk, 0, sizeof chk);
    chk.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, MACH_MSG_TYPE_MAKE_SEND_ONCE);
    chk.msgh_size = sizeof chk;
    chk.msgh_remote_port = rdv;
    chk.msgh_local_port = reply_port;
    chk.msgh_id = 0x2c4;
    assert(mach_msg(&chk, MACH_SEND_MSG, sizeof chk, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL) == KERN_SUCCESS);

    struct {
        mach_msg_header_t h;
        mach_msg_body_t bd;
        mach_msg_port_descriptor_t d;
        mach_msg_trailer_t tr;
    } chk_rep;
    memset(&chk_rep, 0, sizeof chk_rep);
    assert(mach_msg(&chk_rep.h, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof chk_rep, reply_port, 5000, MACH_PORT_NULL) == KERN_SUCCESS);
    assert((chk_rep.h.msgh_bits & MACH_MSGH_BITS_COMPLEX) != 0);
    assert(chk_rep.h.msgh_size == sizeof(mach_msg_header_t) + sizeof(mach_msg_body_t) + sizeof(mach_msg_port_descriptor_t));
    assert(chk_rep.h.msgh_id == 0x328);
    assert(chk_rep.bd.msgh_descriptor_count == 1);
    assert(chk_rep.d.type == MACH_MSG_PORT_DESCRIPTOR && chk_rep.d.disposition == MACH_MSG_TYPE_PORT_RECEIVE);
    assert(chk_rep.d.name == sp);

    mach_port_type_t pt = 0;
    assert(mach_port_type(mach_task_self(), sp, &pt) == KERN_SUCCESS && (pt & MACH_PORT_TYPE_RECEIVE));
    assert(mach_port_mod_refs(mach_task_self(), sp, MACH_PORT_RIGHT_RECEIVE, -1) == KERN_SUCCESS);
    assert(mach_port_deallocate(mach_task_self(), sp) == KERN_SUCCESS);
    assert(mach_port_mod_refs(mach_task_self(), reply_port, MACH_PORT_RIGHT_RECEIVE, -1) == KERN_SUCCESS);
    assert(mach_port_deallocate(mach_task_self(), rdv) == KERN_SUCCESS);
}

static xpc_object_t send_request(uint64_t id, xpc_object_t msg)
{
    xpc_object_t reply = NULL;
    int rc = routine(launchd_pipe, id, msg, &reply, 0);
    xpc_release(msg);
    if (rc || !reply) fprintf(stderr, "launchd451: routine 0x%llx failed with %d\n", (unsigned long long)id, rc);
    assert(rc == 0 && reply);
    return reply;
}

static xpc_object_t request(uint64_t id, const char *key, const char *value)
{
    xpc_object_t msg = xpc_dictionary_create(NULL, NULL, 0);
    xpc_dictionary_set_string(msg, key, value);
    return send_request(id, msg);
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    pipe_create_t create = (pipe_create_t)dlsym(RTLD_DEFAULT, "xpc_pipe_create_from_port");
    routine = (pipe_routine_t)dlsym(RTLD_DEFAULT, "_xpc_pipe_interface_routine");
    assert(create && routine);
    mach_port_t port = MACH_PORT_NULL;
    assert(task_get_special_port(mach_task_self(), TASK_BOOTSTRAP_PORT, &port) == KERN_SUCCESS);
    assert(port != MACH_PORT_NULL);
    launchd_pipe = create(port, 0);
    assert(launchd_pipe);

    xpc_object_t reply = request(0x3ec, "manager", "com.apple.runningboard");
    if (!strcmp(argv[1], "unentitled")) {
        assert(xpc_dictionary_get_int64(reply, "error") == 144);
        puts("launchd451: unentitled request refused");
        xpc_release(reply);
        return 0;
    }

    xpc_object_t handles = xpc_dictionary_get_value(reply, "handles");
    assert(handles && xpc_get_type(handles) == XPC_TYPE_ARRAY);
    assert(xpc_array_get_count(handles) == 1);
    const unsigned char *listed = xpc_array_get_uuid(handles, 0);
    xpc_object_t job = request(0x3ed, "label", "com.inix.managed");
    const unsigned char *by_label = xpc_dictionary_get_uuid(job, "job-handle");
    assert(listed && by_label && !memcmp(listed, by_label, 16));
    extract_mach_recv_t extract_monitor = (extract_mach_recv_t)dlsym(RTLD_DEFAULT, "xpc_dictionary_extract_mach_recv");
    assert(extract_monitor);
    /* The final request follows 17 releases, past lshost's 16 monitor slots. */
    for (unsigned i = 0; i < 18; i++) {
        xpc_object_t monitor_msg = xpc_dictionary_create(NULL, NULL, 0);
        xpc_dictionary_set_uuid(monitor_msg, "job-handle", by_label);
        xpc_object_t monitor = send_request(0x3e9, monitor_msg);
        xpc_object_t state = xpc_dictionary_get_value(monitor, "job-state");
        assert(state && xpc_get_type(state) == XPC_TYPE_UINT64 && xpc_uint64_get_value(state) == 0);
        assert(!xpc_dictionary_get_value(monitor, "pid"));
        mach_port_t recv = extract_monitor(monitor, "monitor");
        xpc_release(monitor);
        mach_port_type_t type = 0;
        assert(MACH_PORT_VALID(recv));
        assert(mach_port_type(mach_task_self(), recv, &type) == KERN_SUCCESS && (type & MACH_PORT_TYPE_RECEIVE));
        assert(mach_port_mod_refs(mach_task_self(), recv, MACH_PORT_RIGHT_RECEIVE, -1) == KERN_SUCCESS);
    }
    xpc_release(job);
    xpc_release(reply);

    reply = request(0x3ec, "manager", "com.inix.unknown");
    handles = xpc_dictionary_get_value(reply, "handles");
    assert(handles && xpc_get_type(handles) == XPC_TYPE_ARRAY);
    assert(xpc_array_get_count(handles) == 0);
    xpc_release(reply);
    check_trampoline_rendezvous();
    puts("launchd451: loaded job, idle monitor and empty manager matched");
    return 0;
}
