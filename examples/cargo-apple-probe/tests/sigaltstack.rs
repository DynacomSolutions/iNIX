//! 10.INIX-831: per-thread alternate signal stacks, as Go's runtime uses them. Every Go thread registers its own gsignal stack with
//! sigaltstack and installs its handlers with SA_ONSTACK; the handler checks that it runs on that stack. Async preemption (SIGURG) then
//! moves the interrupted pc to asyncPreempt. dxrun kept one alternate stack for the whole process and ran every handler on the
//! interrupted stack, so Go's handler took its "signal on a non-Go stack" path and never returned: every Go program (esbuild) hung.
use std::sync::atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

const SS_ONSTACK: libc::c_int = 1;
const STACK: usize = 64 * 1024;
const UC_MCONTEXT: usize = 48; // struct __darwin_ucontext: uc_mcontext
const MC_PC: usize = 272; // struct __darwin_mcontext64: __ss.__pc (after __es 16, __x[29], __fp, __lr, __sp)

// the tests share one signal disposition each, so they run one at a time
static SERIAL: Mutex<()> = Mutex::new(());

static HANDLER_SP: AtomicU64 = AtomicU64::new(0);
static HANDLER_ONSTACK: AtomicU64 = AtomicU64::new(0);
static HANDLER_RUNS: AtomicUsize = AtomicUsize::new(0);

fn sp() -> u64 {
    let x = 0u8;
    std::hint::black_box(&x) as *const u8 as u64
}

fn altstack() -> (Vec<u8>, libc::stack_t) {
    let mut mem = vec![0u8; STACK];
    let ss = libc::stack_t { ss_sp: mem.as_mut_ptr().cast(), ss_size: STACK, ss_flags: 0 };
    assert_eq!(unsafe { libc::sigaltstack(&ss, std::ptr::null_mut()) }, 0, "sigaltstack: {}", std::io::Error::last_os_error());
    (mem, ss)
}

fn install(sig: libc::c_int, h: extern "C" fn(libc::c_int, *mut libc::siginfo_t, *mut libc::c_void), restart: bool) {
    unsafe {
        let mut sa: libc::sigaction = std::mem::zeroed();
        sa.sa_sigaction = h as usize;
        sa.sa_flags = libc::SA_SIGINFO | libc::SA_ONSTACK | if restart { libc::SA_RESTART } else { 0 };
        assert_eq!(libc::sigaction(sig, &sa, std::ptr::null_mut()), 0);
    }
}

extern "C" fn record(_: libc::c_int, _: *mut libc::siginfo_t, _: *mut libc::c_void) {
    HANDLER_SP.store(sp(), Ordering::SeqCst);
    let mut cur: libc::stack_t = unsafe { std::mem::zeroed() };
    unsafe { libc::sigaltstack(std::ptr::null(), &mut cur) };
    HANDLER_ONSTACK.store(cur.ss_flags as u64, Ordering::SeqCst);
    HANDLER_RUNS.fetch_add(1, Ordering::SeqCst);
}

fn within(p: u64, ss: &libc::stack_t) -> bool {
    p >= ss.ss_sp as u64 && p < ss.ss_sp as u64 + ss.ss_size as u64
}

#[test]
fn each_thread_has_its_own_sigaltstack_and_onstack_handlers_use_it() {
    let _g = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    install(libc::SIGUSR1, record, true);
    let threads: Vec<_> = (0..3)
        .map(|i| {
            std::thread::spawn(move || {
                let (_mem, ss) = altstack();
                std::thread::sleep(Duration::from_millis(50 * (3 - i))); // the others set theirs in between
                let mut cur: libc::stack_t = unsafe { std::mem::zeroed() };
                assert_eq!(unsafe { libc::sigaltstack(std::ptr::null(), &mut cur) }, 0);
                assert_eq!((cur.ss_sp, cur.ss_size, cur.ss_flags), (ss.ss_sp, ss.ss_size, 0), "thread {i}: another thread's alternate stack");
                let before = HANDLER_RUNS.load(Ordering::SeqCst);
                assert_eq!(unsafe { libc::pthread_kill(libc::pthread_self(), libc::SIGUSR1) }, 0);
                let t = Instant::now();
                while HANDLER_RUNS.load(Ordering::SeqCst) == before {
                    assert!(t.elapsed() < Duration::from_secs(10), "thread {i}: no handler");
                    std::thread::yield_now();
                }
                let (hsp, onstack) = (HANDLER_SP.load(Ordering::SeqCst), HANDLER_ONSTACK.load(Ordering::SeqCst));
                assert!(within(hsp, &ss), "thread {i}: handler sp 0x{hsp:x} is not on this thread's alternate stack {:p}+0x{:x}", ss.ss_sp, ss.ss_size);
                assert_eq!(onstack as libc::c_int & SS_ONSTACK, SS_ONSTACK, "thread {i}: SS_ONSTACK in the handler");
            })
        })
        .collect();
    for t in threads {
        t.join().unwrap();
    }
}

static WOKE: AtomicBool = AtomicBool::new(false);

extern "C" fn record_and_call(sig: libc::c_int, si: *mut libc::siginfo_t, uc: *mut libc::c_void) {
    unsafe { libc::getpid() }; // a system call on the alternate stack, as Go's handler makes them
    record(sig, si, uc);
}

#[test]
fn a_signal_during_a_blocking_call_runs_its_handler_on_the_alternate_stack() {
    let _g = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    install(libc::SIGUSR2, record_and_call, false);
    let mut fds = [0; 2];
    assert_eq!(unsafe { libc::pipe(fds.as_mut_ptr()) }, 0);
    let (rd, wr) = (fds[0], fds[1]);
    let tid = AtomicU64::new(0);
    std::thread::scope(|s| {
        let h = s.spawn(|| {
            let (_mem, ss) = altstack();
            tid.store(unsafe { libc::pthread_self() } as u64, Ordering::SeqCst);
            let before = HANDLER_RUNS.load(Ordering::SeqCst);
            let mut b = [0u8; 1];
            let n = unsafe { libc::read(rd, b.as_mut_ptr().cast(), 1) }; // blocks until the signal
            let e = std::io::Error::last_os_error().raw_os_error();
            assert_eq!((n, e), (-1, Some(libc::EINTR)), "read during the signal");
            assert_eq!(HANDLER_RUNS.load(Ordering::SeqCst), before + 1);
            let hsp = HANDLER_SP.load(Ordering::SeqCst);
            assert!(within(hsp, &ss), "handler sp 0x{hsp:x} is not on the alternate stack {:p}+0x{:x}", ss.ss_sp, ss.ss_size);
            WOKE.store(true, Ordering::SeqCst);
        });
        while tid.load(Ordering::SeqCst) == 0 {
            std::thread::yield_now();
        }
        std::thread::sleep(Duration::from_millis(300)); // the reader is in read
        assert_eq!(unsafe { libc::pthread_kill(tid.load(Ordering::SeqCst) as libc::pthread_t, libc::SIGUSR2) }, 0);
        let t = Instant::now();
        while !WOKE.load(Ordering::SeqCst) && !h.is_finished() {
            if t.elapsed() > Duration::from_secs(10) {
                unsafe { libc::write(wr, b"x".as_ptr().cast(), 1) };
                panic!("the reader did not return from read within 10 s");
            }
            std::thread::sleep(Duration::from_millis(10));
        }
        h.join().unwrap();
    });
    unsafe { libc::close(rd); libc::close(wr) };
}

static SPINNING: AtomicBool = AtomicBool::new(false);
static LANDED: AtomicBool = AtomicBool::new(false);

#[inline(never)]
extern "C" fn spin(_: *mut libc::c_void) -> *mut libc::c_void {
    SPINNING.store(true, Ordering::SeqCst);
    loop {
        std::hint::spin_loop(); // no calls: only a signal can get the thread out (as runtime.GC and a Go loop)
    }
}

extern "C" fn landing() -> ! {
    LANDED.store(true, Ordering::SeqCst);
    unsafe { libc::pthread_exit(std::ptr::null_mut()) }
}

extern "C" fn move_pc(_: libc::c_int, _: *mut libc::siginfo_t, uc: *mut libc::c_void) {
    // as Go's doSigPreempt: the handler rewrites the interrupted pc, sigreturn resumes there
    unsafe {
        let mc = *(uc.cast::<u8>().add(UC_MCONTEXT) as *const *mut u8);
        *(mc.add(MC_PC) as *mut u64) = landing as *const () as u64;
    }
}

#[test]
fn a_handler_on_the_alternate_stack_moves_a_spinning_threads_pc() {
    let _g = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    install(libc::SIGURG, move_pc, true);
    unsafe {
        let mut attr: libc::pthread_attr_t = std::mem::zeroed();
        libc::pthread_attr_init(&mut attr);
        let mut th: libc::pthread_t = std::mem::zeroed();
        assert_eq!(libc::pthread_create(&mut th, &attr, spin_with_altstack, std::ptr::null_mut()), 0);
        let t = Instant::now();
        while !SPINNING.load(Ordering::SeqCst) {
            assert!(t.elapsed() < Duration::from_secs(10));
            std::thread::yield_now();
        }
        std::thread::sleep(Duration::from_millis(100));
        assert_eq!(libc::pthread_kill(th, libc::SIGURG), 0);
        while !LANDED.load(Ordering::SeqCst) {
            assert!(t.elapsed() < Duration::from_secs(20), "the spinning thread never reached the pc its handler set");
            std::thread::sleep(Duration::from_millis(10));
        }
        assert_eq!(libc::pthread_join(th, std::ptr::null_mut()), 0);
    }
}

extern "C" fn spin_with_altstack(a: *mut libc::c_void) -> *mut libc::c_void {
    let (mem, _) = altstack();
    std::mem::forget(mem); // the thread ends in landing(), never here
    spin(a)
}

static PROC_RUNS: AtomicUsize = AtomicUsize::new(0);

extern "C" fn count(_: libc::c_int, _: *mut libc::siginfo_t, _: *mut libc::c_void) {
    PROC_RUNS.fetch_add(1, Ordering::SeqCst);
}

/// A signal sent to the process reaches a thread that can take it, while other threads wait in the kernel with SA_RESTART (XNU picks any
/// thread that does not block it). dxrun held such a signal on a waiting thread until its wait returned, and an SA_RESTART futex wait
/// restarts, so the handler never ran (tokio's SIGTERM test failed about once in ten).
#[test]
fn a_process_signal_reaches_a_running_thread_while_others_wait() {
    let _g = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    install(libc::SIGUSR1, count, true);
    let pair = std::sync::Arc::new((Mutex::new(false), std::sync::Condvar::new()));
    let stop = std::sync::Arc::new(AtomicBool::new(false));
    let waiters: Vec<_> = (0..8)
        .map(|_| {
            let p = pair.clone();
            std::thread::spawn(move || {
                let (m, c) = &*p;
                let mut done = m.lock().unwrap();
                while !*done {
                    done = c.wait(done).unwrap(); // blocked in dxrun (psynch_cvwait), SIGUSR1 not blocked
                }
            })
        })
        .collect();
    let s = stop.clone();
    let runner = std::thread::spawn(move || {
        while !s.load(Ordering::SeqCst) {
            std::hint::spin_loop(); // Darwin code, SIGUSR1 not blocked
        }
    });
    std::thread::sleep(Duration::from_millis(300));
    unsafe {
        let mut set: libc::sigset_t = std::mem::zeroed();
        libc::sigemptyset(&mut set);
        libc::sigaddset(&mut set, libc::SIGUSR1);
        assert_eq!(libc::pthread_sigmask(libc::SIG_BLOCK, &set, std::ptr::null_mut()), 0); // not this thread
        for k in 1..=5 {
            assert_eq!(libc::kill(libc::getpid(), libc::SIGUSR1), 0);
            let t = Instant::now();
            while PROC_RUNS.load(Ordering::SeqCst) < k {
                if t.elapsed() > Duration::from_secs(10) {
                    stop.store(true, Ordering::SeqCst);
                    *pair.0.lock().unwrap() = true;
                    pair.1.notify_all();
                    panic!("signal {k} sent to the process: no handler in 10 s");
                }
                std::thread::sleep(Duration::from_millis(5));
            }
        }
        libc::pthread_sigmask(libc::SIG_UNBLOCK, &set, std::ptr::null_mut());
    }
    stop.store(true, Ordering::SeqCst);
    *pair.0.lock().unwrap() = true;
    pair.1.notify_all();
    runner.join().unwrap();
    for w in waiters {
        w.join().unwrap();
    }
}
