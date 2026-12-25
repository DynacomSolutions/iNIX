//! 10.INIX-831: a thread-directed signal to a thread blocked in each kind of kernel wait. XNU runs the handler at once and then restarts
//! the call (SA_RESTART) or fails it (EINTR, MACH_RCV_INTERRUPTED), per wait. Each test records (handler ran while the thread was blocked,
//! the call returned before it was unblocked, the call's result) and compares it with the Mac's (mac-oracle.json, xctest-oracle runs).
//! dxrun held a signal that arrived during a wait until the wait ended, and some waits restart by themselves, so the handler never ran.
use std::ffi::c_void;
use std::sync::atomic::{AtomicBool, AtomicI64, AtomicU64, AtomicUsize, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

static SERIAL: Mutex<()> = Mutex::new(());
static HITS: AtomicUsize = AtomicUsize::new(0);

extern "C" fn hit(_: libc::c_int, _: *mut libc::siginfo_t, _: *mut c_void) {
    HITS.fetch_add(1, Ordering::SeqCst);
}

fn install(restart: bool) {
    unsafe {
        let mut sa: libc::sigaction = std::mem::zeroed();
        sa.sa_sigaction = hit as *const () as usize;
        sa.sa_flags = libc::SA_SIGINFO | if restart { libc::SA_RESTART } else { 0 };
        assert_eq!(libc::sigaction(libc::SIGUSR1, &sa, std::ptr::null_mut()), 0);
    }
}

/// (handler ran while blocked, returned before unblock, result)
type Outcome = (bool, bool, i64);

/// Run START on a new thread (it blocks), send that thread SIGUSR1, then run UNBLOCK. START returns the call's result.
fn blocked<S, U>(restart: bool, start: S, unblock: U) -> Outcome
where
    S: FnOnce() -> i64 + Send + 'static,
    U: FnOnce(),
{
    install(restart);
    let tid = std::sync::Arc::new(AtomicU64::new(0));
    let done = std::sync::Arc::new(AtomicBool::new(false));
    let result = std::sync::Arc::new(AtomicI64::new(i64::MIN));
    let (t2, d2, r2) = (tid.clone(), done.clone(), result.clone());
    let h = std::thread::spawn(move || {
        t2.store(unsafe { libc::pthread_self() } as u64, Ordering::SeqCst);
        let r = start();
        r2.store(r, Ordering::SeqCst);
        d2.store(true, Ordering::SeqCst);
    });
    while tid.load(Ordering::SeqCst) == 0 {
        std::thread::yield_now();
    }
    std::thread::sleep(Duration::from_millis(400)); // the thread is in its wait
    let before = HITS.load(Ordering::SeqCst);
    assert_eq!(unsafe { libc::pthread_kill(tid.load(Ordering::SeqCst) as libc::pthread_t, libc::SIGUSR1) }, 0);
    let t = Instant::now();
    while HITS.load(Ordering::SeqCst) == before && !done.load(Ordering::SeqCst) && t.elapsed() < Duration::from_secs(5) {
        std::thread::sleep(Duration::from_millis(5));
    }
    let ran = HITS.load(Ordering::SeqCst) > before;
    std::thread::sleep(Duration::from_millis(400));
    let early = done.load(Ordering::SeqCst);
    unblock();
    let t = Instant::now();
    while !done.load(Ordering::SeqCst) {
        assert!(t.elapsed() < Duration::from_secs(10), "the blocked call did not return 10 s after it was unblocked (ran {ran})");
        std::thread::sleep(Duration::from_millis(5));
    }
    h.join().unwrap();
    (ran, early, result.load(Ordering::SeqCst))
}

fn errno() -> i64 {
    std::io::Error::last_os_error().raw_os_error().unwrap() as i64
}

// ---- read(2) on a pipe ----

fn read_case(restart: bool) -> Outcome {
    let mut fds = [0; 2];
    assert_eq!(unsafe { libc::pipe(fds.as_mut_ptr()) }, 0);
    let (rd, wr) = (fds[0], fds[1]);
    let o = blocked(
        restart,
        move || {
            let mut b = [0u8; 1];
            let n = unsafe { libc::read(rd, b.as_mut_ptr().cast(), 1) };
            if n < 0 { -errno() } else { n as i64 }
        },
        move || {
            unsafe { libc::write(wr, b"x".as_ptr().cast(), 1) };
        },
    );
    unsafe { libc::close(rd); libc::close(wr) };
    o
}

#[test]
fn read_with_sa_restart() {
    let _g = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    assert_eq!(read_case(true), (true, false, 1), "(handler ran, returned early, result)");
}

#[test]
fn read_without_sa_restart() {
    let _g = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    assert_eq!(read_case(false), (true, true, -(libc::EINTR as i64)), "(handler ran, returned early, result)");
}

// ---- kevent(2) on a kqueue ----

fn kevent_case(restart: bool) -> Outcome {
    let kq = unsafe { libc::kqueue() };
    assert!(kq >= 0);
    let mut fds = [0; 2];
    assert_eq!(unsafe { libc::pipe(fds.as_mut_ptr()) }, 0);
    let (rd, wr) = (fds[0], fds[1]);
    let ch = libc::kevent { ident: rd as usize, filter: libc::EVFILT_READ, flags: libc::EV_ADD, fflags: 0, data: 0, udata: std::ptr::null_mut() };
    assert_eq!(unsafe { libc::kevent(kq, &ch, 1, std::ptr::null_mut(), 0, std::ptr::null()) }, 0);
    let o = blocked(
        restart,
        move || {
            let mut ev: libc::kevent = unsafe { std::mem::zeroed() };
            let n = unsafe { libc::kevent(kq, std::ptr::null(), 0, &mut ev, 1, std::ptr::null()) };
            if n < 0 { -errno() } else { n as i64 }
        },
        move || {
            unsafe { libc::write(wr, b"x".as_ptr().cast(), 1) };
        },
    );
    unsafe { libc::close(rd); libc::close(wr); libc::close(kq) };
    o
}

#[test]
fn kevent_with_sa_restart() {
    let _g = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    assert_eq!(kevent_case(true), (true, true, -(libc::EINTR as i64)), "(handler ran, returned early, result)");
}

#[test]
fn kevent_without_sa_restart() {
    let _g = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    assert_eq!(kevent_case(false), (true, true, -(libc::EINTR as i64)), "(handler ran, returned early, result)");
}

// ---- mach_msg receive ----

#[repr(C)]
#[derive(Clone, Copy)]
struct MsgHeader {
    bits: u32,
    size: u32,
    remote: u32,
    local: u32,
    voucher: u32,
    id: i32,
}

extern "C" {
    static mach_task_self_: u32;
    fn mach_port_allocate(task: u32, right: u32, name: *mut u32) -> i32;
    fn mach_port_insert_right(task: u32, name: u32, right: u32, kind: u32) -> i32;
    fn mach_port_mod_refs(task: u32, name: u32, right: u32, delta: i32) -> i32;
    fn mach_port_deallocate(task: u32, name: u32) -> i32;
    fn mach_msg(msg: *mut MsgHeader, option: i32, send_size: u32, rcv_size: u32, rcv_name: u32, timeout: u32, notify: u32) -> i32;
}

const MACH_SEND_MSG: i32 = 1;
const MACH_RCV_MSG: i32 = 2;
const MACH_RCV_INTERRUPT: i32 = 0x400;
const MACH_MSG_TYPE_MAKE_SEND: u32 = 20;
const MACH_PORT_RIGHT_RECEIVE: u32 = 1;

fn mach_case(restart: bool, option: i32) -> Outcome {
    let task = unsafe { mach_task_self_ };
    let mut port = 0u32;
    assert_eq!(unsafe { mach_port_allocate(task, MACH_PORT_RIGHT_RECEIVE, &mut port) }, 0);
    assert_eq!(unsafe { mach_port_insert_right(task, port, port, MACH_MSG_TYPE_MAKE_SEND) }, 0);
    let o = blocked(
        restart,
        move || {
            let mut buf = [0u64; 32];
            let h = buf.as_mut_ptr().cast::<MsgHeader>();
            unsafe { mach_msg(h, MACH_RCV_MSG | option, 0, 256, port, 0, 0) as i64 }
        },
        move || {
            let mut m = MsgHeader { bits: MACH_MSG_TYPE_MAKE_SEND, size: 24, remote: port, local: 0, voucher: 0, id: 831 };
            unsafe { mach_msg(&mut m, MACH_SEND_MSG, 24, 0, 0, 0, 0) };
        },
    );
    unsafe {
        mach_port_mod_refs(task, port, MACH_PORT_RIGHT_RECEIVE, -1);
        mach_port_deallocate(task, port);
    }
    o
}

const MACH_RCV_INTERRUPTED: i64 = 0x10004005;

#[test]
fn mach_msg_receive_with_rcv_interrupt() {
    let _g = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    assert_eq!(mach_case(true, MACH_RCV_INTERRUPT), (true, true, MACH_RCV_INTERRUPTED), "SA_RESTART: (handler ran, returned early, result)");
    assert_eq!(mach_case(false, MACH_RCV_INTERRUPT), (true, true, MACH_RCV_INTERRUPTED), "no SA_RESTART: (handler ran, returned early, result)");
}

#[test]
fn mach_msg_receive_retried_by_libsystem() {
    let _g = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    assert_eq!(mach_case(true, 0), (true, false, 0), "SA_RESTART: (handler ran, returned early, result)");
    assert_eq!(mach_case(false, 0), (true, false, 0), "no SA_RESTART: (handler ran, returned early, result)");
}

// ---- pthread_cond_wait (psynch_cvwait) ----

fn cond_case(restart: bool) -> Outcome {
    let pair = std::sync::Arc::new((Mutex::new(false), std::sync::Condvar::new()));
    let p2 = pair.clone();
    blocked(
        restart,
        move || {
            let (m, c) = &*p2;
            let mut g = m.lock().unwrap();
            let mut wakes = 0i64;
            while !*g {
                g = c.wait(g).unwrap();
                wakes += 1;
            }
            let _ = wakes;
            0
        },
        move || {
            *pair.0.lock().unwrap() = true;
            pair.1.notify_all();
        },
    )
}

#[test]
fn cond_wait_with_and_without_sa_restart() {
    let _g = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    assert_eq!(cond_case(true), (true, false, 0), "SA_RESTART: (handler ran, returned early, result)");
    assert_eq!(cond_case(false), (true, false, 0), "no SA_RESTART: (handler ran, returned early, result)");
}

// ---- os_unfair_lock (ulock_wait) ----

#[repr(C)]
struct UnfairLock(u32);
extern "C" {
    fn os_unfair_lock_lock(l: *mut UnfairLock);
    fn os_unfair_lock_unlock(l: *mut UnfairLock);
}

fn ulock_case(restart: bool) -> Outcome {
    let lock: &'static mut UnfairLock = Box::leak(Box::new(UnfairLock(0)));
    let lp = lock as *mut UnfairLock as usize;
    unsafe { os_unfair_lock_lock(lp as *mut UnfairLock) };
    let (tx, rx) = std::sync::mpsc::channel::<()>();
    blocked(
        restart,
        move || {
            unsafe {
                os_unfair_lock_lock(lp as *mut UnfairLock);
                os_unfair_lock_unlock(lp as *mut UnfairLock);
            }
            let _ = tx.send(());
            0
        },
        move || {
            unsafe { os_unfair_lock_unlock(lp as *mut UnfairLock) }; // os_unfair_lock: unlocked by its owner, this thread
            let _ = rx.recv_timeout(Duration::from_secs(10));
        },
    )
}

#[test]
fn unfair_lock_with_and_without_sa_restart() {
    let _g = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    assert_eq!(ulock_case(true), (true, false, 0), "SA_RESTART: (handler ran, returned early, result)");
    assert_eq!(ulock_case(false), (true, false, 0), "no SA_RESTART: (handler ran, returned early, result)");
}

// ---- idle workqueue and workloop threads (libdispatch) ----

extern "C" {
    fn dispatch_get_global_queue(identifier: isize, flags: usize) -> *mut c_void;
    fn dispatch_workloop_create(label: *const libc::c_char) -> *mut c_void;
    fn dispatch_async_f(queue: *mut c_void, ctx: *mut c_void, work: extern "C" fn(*mut c_void));
}

static WQ_THREAD: AtomicU64 = AtomicU64::new(0);

extern "C" fn note_thread(_: *mut c_void) {
    WQ_THREAD.store(unsafe { libc::pthread_self() } as u64, Ordering::SeqCst);
}

/// pthread_kill's result for SIGUSR1 sent to a dispatch worker thread that has gone idle after its block, and whether the handler ran
fn idle_worker_case(queue: *mut c_void) -> (i32, bool) {
    install(true);
    WQ_THREAD.store(0, Ordering::SeqCst);
    unsafe { dispatch_async_f(queue, std::ptr::null_mut(), note_thread) };
    let t = Instant::now();
    while WQ_THREAD.load(Ordering::SeqCst) == 0 {
        assert!(t.elapsed() < Duration::from_secs(10), "the dispatch block did not run");
        std::thread::sleep(Duration::from_millis(5));
    }
    std::thread::sleep(Duration::from_millis(300)); // the worker parks
    let before = HITS.load(Ordering::SeqCst);
    let r = unsafe { libc::pthread_kill(WQ_THREAD.load(Ordering::SeqCst) as libc::pthread_t, libc::SIGUSR1) };
    let t = Instant::now();
    while HITS.load(Ordering::SeqCst) == before && t.elapsed() < Duration::from_secs(2) {
        std::thread::sleep(Duration::from_millis(5));
    }
    (r, HITS.load(Ordering::SeqCst) > before)
}

#[test]
fn signal_to_an_idle_workqueue_thread() {
    let _g = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    let q = unsafe { dispatch_get_global_queue(0, 0) };
    // XNU: pthread_kill refuses a workqueue thread (ENOTSUP, Mac run 43605150819)
    assert_eq!(idle_worker_case(q), (libc::ENOTSUP, false), "(pthread_kill, handler ran)");
}

#[test]
fn signal_to_an_idle_workloop_thread() {
    let _g = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    let q = unsafe { dispatch_workloop_create(c"inix-831".as_ptr()) };
    assert_eq!(idle_worker_case(q), (libc::ENOTSUP, false), "(pthread_kill, handler ran)");
}

// ---- semaphore_wait (Mach semaphore) ----

extern "C" {
    fn semaphore_create(task: u32, sem: *mut u32, policy: i32, value: i32) -> i32;
    fn semaphore_destroy(task: u32, sem: u32) -> i32;
    fn semaphore_wait(sem: u32) -> i32;
    fn semaphore_signal(sem: u32) -> i32;
}

fn sema_case(restart: bool) -> Outcome {
    let task = unsafe { mach_task_self_ };
    let mut sem = 0u32;
    assert_eq!(unsafe { semaphore_create(task, &mut sem, 0 /* SYNC_POLICY_FIFO */, 0) }, 0);
    let o = blocked(restart, move || unsafe { semaphore_wait(sem) as i64 }, move || {
        unsafe { semaphore_signal(sem) };
    });
    unsafe { semaphore_destroy(task, sem) };
    o
}

const KERN_ABORTED: i64 = 14;

#[test]
fn semaphore_wait_with_and_without_sa_restart() {
    let _g = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    assert_eq!(sema_case(true), (true, true, KERN_ABORTED), "SA_RESTART: (handler ran, returned early, result)");
    assert_eq!(sema_case(false), (true, true, KERN_ABORTED), "no SA_RESTART: (handler ran, returned early, result)");
}


// ---- pthread_sigmask ----

/// 10.INIX-831: a Darwin call runs in dxrun's trap handler, whose return restored the mask saved on entry, so pthread_sigmask and
/// sigprocmask changed nothing: a blocked signal ran its handler at once and the mask read back empty
#[test]
fn pthread_sigmask_blocks_a_signal_until_it_is_unblocked() {
    let _g = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    install(true);
    std::thread::spawn(|| unsafe {
        let mut set: libc::sigset_t = std::mem::zeroed();
        libc::sigemptyset(&mut set);
        libc::sigaddset(&mut set, libc::SIGUSR1);
        assert_eq!(libc::pthread_sigmask(libc::SIG_BLOCK, &set, std::ptr::null_mut()), 0);
        let mut cur: libc::sigset_t = std::mem::zeroed();
        assert_eq!(libc::pthread_sigmask(libc::SIG_BLOCK, std::ptr::null(), &mut cur), 0);
        assert_eq!(libc::sigismember(&cur, libc::SIGUSR1), 1, "the mask read back after SIG_BLOCK");
        let before = HITS.load(Ordering::SeqCst);
        assert_eq!(libc::pthread_kill(libc::pthread_self(), libc::SIGUSR1), 0);
        std::thread::sleep(Duration::from_millis(300));
        assert_eq!(HITS.load(Ordering::SeqCst), before, "the handler ran while the signal was blocked");
        let mut pend: libc::sigset_t = std::mem::zeroed();
        assert_eq!(libc::sigpending(&mut pend), 0);
        assert_eq!(libc::sigismember(&pend, libc::SIGUSR1), 1, "sigpending while blocked");
        assert_eq!(libc::pthread_sigmask(libc::SIG_UNBLOCK, &set, std::ptr::null_mut()), 0);
        let t = Instant::now();
        while HITS.load(Ordering::SeqCst) == before {
            assert!(t.elapsed() < Duration::from_secs(5), "no handler after SIG_UNBLOCK");
            std::thread::sleep(Duration::from_millis(5));
        }
        assert_eq!(HITS.load(Ordering::SeqCst), before + 1);
        assert_eq!(libc::pthread_sigmask(libc::SIG_BLOCK, std::ptr::null(), &mut cur), 0);
        assert_eq!(libc::sigismember(&cur, libc::SIGUSR1), 0, "the mask read back after SIG_UNBLOCK");
    })
    .join()
    .unwrap();
}
