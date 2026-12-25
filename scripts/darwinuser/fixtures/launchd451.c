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

static pipe_routine_t routine;
static void *launchd_pipe;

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
    puts("launchd451: loaded job, idle monitor and empty manager matched");
    return 0;
}
