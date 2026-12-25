/* 14.INIX-830: a loaded job's MachServices (R3 run 36: InputUI's check-in of its own name got "unknown"), and lshost ending what it spawned.
 *   ms830 client NAME   looks NAME up (bootstrap_look_up) while its job is not running and sends it one message, id 830
 *   ms830 serve NAME    checks NAME in (bootstrap_check_in), waits up to 20 s for one message, prints its id, then ignores SIGTERM and stays
 *                       up 600 s (lshost must SIGKILL it when it ends)
 * Lines start with "ms830: ". */
#include <mach/mach.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

/* bootstrap.h is not in the simulator SDK: libSystem's declarations */
extern mach_port_t bootstrap_port;
kern_return_t bootstrap_look_up(mach_port_t bp, const char *name, mach_port_t *sp);
kern_return_t bootstrap_check_in(mach_port_t bp, const char *name, mach_port_t *sp);

int main(int argc, char **argv)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    if (argc < 3) { printf("ms830: usage\n"); return 2; }
    mach_port_t p = MACH_PORT_NULL;
    if (!strcmp(argv[1], "client")) {
        kern_return_t kr = bootstrap_look_up(bootstrap_port, argv[2], &p);
        printf("ms830: client look-up %s kr 0x%x\n", argv[2], kr);
        if (kr) return 1;
        mach_msg_header_t h = { .msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, 0), .msgh_size = sizeof h, .msgh_remote_port = p, .msgh_id = 830 };
        kr = mach_msg(&h, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof h, 0, MACH_PORT_NULL, 5000, MACH_PORT_NULL);
        printf("ms830: client send kr 0x%x\n", kr);
        return kr ? 1 : 0;
    }
    kern_return_t kr = bootstrap_check_in(bootstrap_port, argv[2], &p);
    printf("ms830: serve check-in %s kr 0x%x pid %d\n", argv[2], kr, getpid());
    if (kr) return 1;
    struct { mach_msg_header_t h; char b[256]; } m;
    kr = mach_msg(&m.h, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof m, p, 20000, MACH_PORT_NULL);
    printf("ms830: serve receive kr 0x%x id %d\n", kr, kr ? -1 : m.h.msgh_id);
    signal(SIGTERM, SIG_IGN);
    printf("ms830: serve lingering, SIGTERM ignored\n");
    sleep(600);
    printf("ms830: serve still up after 600 s\n");
    return 0;
}
