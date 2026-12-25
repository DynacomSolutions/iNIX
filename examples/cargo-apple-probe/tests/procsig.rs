//! 10.INIX-831: signals sent to the process while the main thread waits in the kernel (os_unfair_lock_lock, pthread_cond_wait, read with
//! SA_RESTART), another thread spins and the sender blocks them. XNU gives every one to the waiting main thread and ends its wait for the
//! handler (Mac run 43607486258). Under dxrun such a signal stayed pending on the waiting thread until the wait ended, or (with an earlier
//! change) went to another thread.
//! No test harness (Cargo.toml: harness = false): the harness's own main thread would also take the signal. Output is libtest's
//! "test NAME ... ok" lines, as ci.py and mac_oracle.sh read them; their arguments (--test-threads=1) are ignored.
use std::sync::atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};

const N: usize = 20;

static MAIN: AtomicU64 = AtomicU64::new(0);
static OTHER: AtomicU64 = AtomicU64::new(0);
static ON_MAIN: AtomicUsize = AtomicUsize::new(0);
static ON_OTHER: AtomicUsize = AtomicUsize::new(0);
static ELSEWHERE: AtomicUsize = AtomicUsize::new(0);
static READY: AtomicBool = AtomicBool::new(false);
static SENDER: AtomicU64 = AtomicU64::new(0);
static LAST_ELSEWHERE: AtomicU64 = AtomicU64::new(0);

extern "C" fn hit(_: libc::c_int, _: *mut libc::siginfo_t, _: *mut libc::c_void) {
    let me = unsafe { libc::pthread_self() } as u64;
    if me == MAIN.load(Ordering::SeqCst) {
        ON_MAIN.fetch_add(1, Ordering::SeqCst);
    } else if me == OTHER.load(Ordering::SeqCst) {
        ON_OTHER.fetch_add(1, Ordering::SeqCst);
    } else {
        LAST_ELSEWHERE.store(me, Ordering::SeqCst);
        ELSEWHERE.fetch_add(1, Ordering::SeqCst);
    }
}

fn total() -> usize {
    ON_MAIN.load(Ordering::SeqCst) + ON_OTHER.load(Ordering::SeqCst) + ELSEWHERE.load(Ordering::SeqCst)
}

fn install(restart: bool) {
    unsafe {
        let mut sa: libc::sigaction = std::mem::zeroed();
        sa.sa_sigaction = hit as *const () as usize;
        sa.sa_flags = libc::SA_SIGINFO | if restart { libc::SA_RESTART } else { 0 };
        assert_eq!(libc::sigaction(libc::SIGUSR2, &sa, std::ptr::null_mut()), 0);
    }
}

fn block_here() {
    unsafe {
        let mut set: libc::sigset_t = std::mem::zeroed();
        libc::sigemptyset(&mut set);
        libc::sigaddset(&mut set, libc::SIGUSR2);
        assert_eq!(libc::pthread_sigmask(libc::SIG_BLOCK, &set, std::ptr::null_mut()), 0);
    }
}

/// While the main thread runs WAIT: a thread that spins in user code (it can take the signal) and a sender that blocks the signal,
/// sends N process signals one at a time (each must be handled within 5 s), then runs RELEASE. Returns WAIT's result and a report.
fn case<P: FnOnce() + Send + 'static, W: FnOnce() -> i64, R: FnOnce() + Send + 'static>(
    restart: bool,
    prepare: P,
    wait: W,
    release: R,
) -> (i64, Result<(), String>) {
    install(restart);
    for c in [&ON_MAIN, &ON_OTHER, &ELSEWHERE] {
        c.store(0, Ordering::SeqCst);
    }
    MAIN.store(unsafe { libc::pthread_self() } as u64, Ordering::SeqCst);
    let stop = Arc::new(AtomicBool::new(false));
    let s2 = stop.clone();
    let spinner = std::thread::spawn(move || {
        OTHER.store(unsafe { libc::pthread_self() } as u64, Ordering::SeqCst);
        while !s2.load(Ordering::SeqCst) {
            std::hint::spin_loop();
        }
    });
    let sender = std::thread::spawn(move || {
        block_here();
        SENDER.store(unsafe { libc::pthread_self() } as u64, Ordering::SeqCst);
        prepare();
        READY.store(true, Ordering::SeqCst);
        while OTHER.load(Ordering::SeqCst) == 0 {
            std::thread::yield_now();
        }
        std::thread::sleep(Duration::from_millis(400)); // the main thread is in its wait
        let mut r = Ok(());
        for i in 0..N {
            let before = total();
            assert_eq!(unsafe { libc::kill(libc::getpid(), libc::SIGUSR2) }, 0);
            let t = Instant::now();
            while total() == before {
                if t.elapsed() > Duration::from_secs(5) {
                    r = Err(format!("signal {} of {N} not handled within 5 s", i + 1));
                    break;
                }
                std::thread::sleep(Duration::from_millis(1));
            }
            if r.is_err() {
                break;
            }
            // the handler has run; while it runs the signal is blocked on that thread, so the next one waits until it is back in its wait
            std::thread::sleep(Duration::from_millis(50));
        }
        release();
        let mut cur: libc::sigset_t = unsafe { std::mem::zeroed() };
        unsafe { libc::pthread_sigmask(libc::SIG_BLOCK, std::ptr::null(), &mut cur) };
        if unsafe { libc::sigismember(&cur, libc::SIGUSR2) } != 1 {
            return Err("the sender's mask lost SIGUSR2".into());
        }
        r
    });
    while !READY.load(Ordering::SeqCst) {
        std::thread::yield_now();
    }
    let res = wait();
    READY.store(false, Ordering::SeqCst);
    let r = sender.join().unwrap();
    stop.store(true, Ordering::SeqCst);
    spinner.join().unwrap();
    let (m, o, e) = (ON_MAIN.load(Ordering::SeqCst), ON_OTHER.load(Ordering::SeqCst), ELSEWHERE.load(Ordering::SeqCst));
    eprintln!("  {N} process signals: {m} on the waiting main thread, {o} on the spinning thread, {e} elsewhere");
    if e > 0 {
        eprintln!("  elsewhere: thread 0x{:x} (main 0x{:x}, spinner 0x{:x}, sender 0x{:x})", LAST_ELSEWHERE.load(Ordering::SeqCst),
            MAIN.load(Ordering::SeqCst), OTHER.load(Ordering::SeqCst), SENDER.load(Ordering::SeqCst));
    }
    let r = r.and_then(|_| if m + o == N && e == 0 { Ok(()) } else { Err(format!("handled {m}+{o}+{e}, want {N} on the two threads")) });
    // XNU gives a process signal to the waiting main thread, which takes its handler in the middle of the wait (Mac run 43607486258:
    // 20 of 20 in each case). dxrun passed it on to the spinning thread before.
    let r = r.and_then(|_| if m == N { Ok(()) } else { Err(format!("{m} of {N} ran on the waiting main thread, want all (as XNU)")) });
    (res, r)
}

/// pthread_cond_wait: (wakes before the release, result)
fn cond_wait() -> Result<(), String> {
    struct S(libc::pthread_mutex_t, libc::pthread_cond_t, AtomicBool);
    let s: &'static mut S = Box::leak(Box::new(S(libc::PTHREAD_MUTEX_INITIALIZER, libc::PTHREAD_COND_INITIALIZER, AtomicBool::new(false))));
    let p = s as *mut S as usize;
    let early = AtomicUsize::new(0);
    let (res, r) = case(
        true,
        || {},
        || unsafe {
            let s = &mut *(p as *mut S);
            libc::pthread_mutex_lock(&mut s.0);
            while !s.2.load(Ordering::SeqCst) {
                let e = libc::pthread_cond_wait(&mut s.1, &mut s.0);
                if e != 0 {
                    libc::pthread_mutex_unlock(&mut s.0);
                    return -(e as i64);
                }
                if !s.2.load(Ordering::SeqCst) {
                    early.fetch_add(1, Ordering::SeqCst);
                }
            }
            libc::pthread_mutex_unlock(&mut s.0);
            0
        },
        move || unsafe {
            let s = &mut *(p as *mut S);
            libc::pthread_mutex_lock(&mut s.0);
            s.2.store(true, Ordering::SeqCst);
            libc::pthread_cond_signal(&mut s.1);
            libc::pthread_mutex_unlock(&mut s.0);
        },
    );
    eprintln!("  pthread_cond_wait returned {res}, {} wakes before the release", early.load(Ordering::SeqCst));
    r?;
    if res != 0 {
        return Err(format!("pthread_cond_wait: {res}"));
    }
    Ok(())
}

/// read(2) on a pipe, SA_RESTART: the read goes on and returns the byte written at the release
fn read_restart() -> Result<(), String> {
    let mut fds = [0; 2];
    assert_eq!(unsafe { libc::pipe(fds.as_mut_ptr()) }, 0);
    let (rd, wr) = (fds[0], fds[1]);
    let (res, r) = case(
        true,
        || {},
        || {
            let mut b = [0u8; 1];
            let n = unsafe { libc::read(rd, b.as_mut_ptr().cast(), 1) };
            if n < 0 { -(std::io::Error::last_os_error().raw_os_error().unwrap() as i64) } else { n as i64 }
        },
        move || {
            unsafe { libc::write(wr, b"x".as_ptr().cast(), 1) };
        },
    );
    unsafe {
        libc::close(rd);
        libc::close(wr);
    }
    eprintln!("  read returned {res}");
    r?;
    if res != 1 {
        return Err(format!("read: {res}, want 1 (restarted, then the byte)"));
    }
    Ok(())
}

#[repr(C)]
struct UnfairLock(u32);
extern "C" {
    fn os_unfair_lock_lock(l: *mut UnfairLock);
    fn os_unfair_lock_unlock(l: *mut UnfairLock);
}

/// os_unfair_lock that the sender owns: the main thread waits in ulock_wait, which XNU ends for a signal (libplatform waits again) and
/// dxrun does not; so under dxrun only another thread can take the signal at once
fn unfair_lock() -> Result<(), String> {
    let p = Box::leak(Box::new(UnfairLock(0))) as *mut UnfairLock as usize;
    let (res, r) = case(
        true,
        move || unsafe { os_unfair_lock_lock(p as *mut UnfairLock) },
        move || unsafe {
            os_unfair_lock_lock(p as *mut UnfairLock);
            os_unfair_lock_unlock(p as *mut UnfairLock);
            0
        },
        move || unsafe { os_unfair_lock_unlock(p as *mut UnfairLock) },
    );
    r?;
    if res != 0 {
        return Err(format!("os_unfair_lock_lock: {res}"));
    }
    Ok(())
}

fn main() {
    let filter: Vec<String> = std::env::args().skip(1).filter(|a| !a.starts_with('-')).collect();
    let tests: [(&str, fn() -> Result<(), String>); 3] = [
        ("process_signals_while_the_main_thread_waits_for_an_unfair_lock", unfair_lock),
        ("process_signals_while_the_main_thread_waits_in_cond_wait", cond_wait),
        ("process_signals_while_the_main_thread_waits_in_read", read_restart),
    ];
    let run: Vec<_> = tests.iter().filter(|(n, _)| filter.is_empty() || filter.iter().any(|f| n.contains(f.as_str()))).collect();
    println!("\nrunning {} tests", run.len());
    let mut failed = 0;
    for (name, f) in run {
        let r = f();
        println!("test {name} ... {}", if r.is_ok() { "ok" } else { "FAILED" });
        if let Err(e) = r {
            eprintln!("  {name}: {e}");
            failed += 1;
        }
    }
    println!("\ntest result: {}. {} failed", if failed == 0 { "ok" } else { "FAILED" }, failed);
    std::process::exit(if failed == 0 { 0 } else { 101 });
}
