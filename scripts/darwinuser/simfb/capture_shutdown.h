#ifndef INIX_CAPTURE_SHUTDOWN_H
#define INIX_CAPTURE_SHUTDOWN_H

#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdbool.h>
#include <unistd.h>

static pthread_mutex_t sw_capture_admission = PTHREAD_MUTEX_INITIALIZER;
static bool sw_capture_stopping;
static volatile sig_atomic_t sw_stop_write;
static int sw_stop_read;

static void sw_stop_signal(int sig) {
    int saved_errno = errno;
    char byte = (char)sig;
    // A full pipe already contains a stop request.
    ssize_t result;
    do {
        result = write(sw_stop_write, &byte, 1);
    } while (result < 0 && errno == EINTR);
    errno = saved_errno;
}

static void *sw_wait_for_stop(void *unused) {
    (void)unused;
    char byte;
    ssize_t received;
    do {
        received = read(sw_stop_read, &byte, 1);
    } while (received < 0 && errno == EINTR);
    if (received == 1) {
        // Close admission before placing the barrier on the publication queue.
        pthread_mutex_lock(&sw_capture_admission);
        sw_capture_stopping = true;
        pthread_mutex_unlock(&sw_capture_admission);
        inix_sfb_drain_captures();
        signal(SIGTERM, SIG_DFL);
        sigset_t term;
        sigemptyset(&term);
        sigaddset(&term, SIGTERM);
        pthread_sigmask(SIG_UNBLOCK, &term, NULL);
        raise(SIGTERM);
        _exit(128 + SIGTERM);
    }
    close(sw_stop_read);
    return NULL;
}

static bool sw_install_stop_handler(void) {
    int fds[2];
    if (pipe(fds) != 0) return false;
    pthread_t waiter;
    if (fcntl(fds[0], F_SETFD, FD_CLOEXEC) != 0 ||
        fcntl(fds[1], F_SETFD, FD_CLOEXEC) != 0 ||
        fcntl(fds[1], F_SETFL, O_NONBLOCK) != 0) {
        close(fds[0]);
        close(fds[1]);
        return false;
    }
    sw_stop_read = fds[0];
    sw_stop_write = fds[1];
    if (pthread_create(&waiter, NULL, sw_wait_for_stop, NULL) != 0) {
        close(fds[0]);
        close(fds[1]);
        return false;
    }
    pthread_detach(waiter);
    struct sigaction action = { .sa_handler = sw_stop_signal, .sa_flags = SA_RESTART };
    sigemptyset(&action.sa_mask);
    if (sigaction(SIGTERM, &action, NULL) == 0) return true;
    close(fds[1]);
    return false;
}

#endif
