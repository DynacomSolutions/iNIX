//! 10.INIX-831: a signal that arrives just before a thread's wait starts. dxrun holds a signal that lands in its own code until the Darwin
//! call returns; one that landed between dxrun's last check and the host wait's svc did not end that wait (a lost wake-up). The window is
//! too short to hit on purpose, so dxrun has a test knob: DXRUN_TEST_WSYS_RAISE=<signal> raises that signal on a thread once, inside the
//! window, on its first read or futex wait. ci.py runs this binary a second time under dxrun with the knob and CARGO_APPLE_PROBE_WSYS set
//! (aarch64-apple-darwin only: simrun.sh gives a simulator process a clean environment).
//! Without CARGO_APPLE_PROBE_WSYS (the Mac, and the normal probe run) every test is "ignored": the Mac has no such knob.
//! No test harness (Cargo.toml: harness = false): each case needs a fresh thread, and the harness's threads would take the knob too.
use std::sync::atomic::{AtomicBool, AtomicI64, AtomicU64, AtomicUsize, Ordering};
use std::time::{Duration, Instant};

static TARGET: AtomicU64 = AtomicU64::new(0);
static ON_TARGET: AtomicUsize = AtomicUsize::new(0);

extern "C" fn hit(_: libc::c_int, _: *mut libc::siginfo_t, _: *mut libc::c_void) {
    if unsafe { libc::pthread_self() } as u64 == TARGET.load(Ordering::SeqCst) {
        ON_TARGET.fetch_add(1, Ordering::SeqCst);
    }
}

fn install(restart: bool) {
    unsafe {
        let mut sa: libc::sigaction = std::mem::zeroed();
        sa.sa_sigaction = hit as *const () as usize;
        sa.sa_flags = libc::SA_SIGINFO | if restart { libc::SA_RESTART } else { 0 };
        assert_eq!(libc::sigaction(libc::SIGUSR1, &sa, std::ptr::null_mut()), 0);
    }
}

struct Run {
    done: AtomicBool,
    result: AtomicI64,
}

/// Start BLOCK on a new thread, which the knob hits on its first read or futex wait. Once its handler ran (or after 5 s): (handler ran on it,
/// it returned), then UNBLOCK and wait up to 10 s for it to return. Returns (handler ran while it was blocked, returned before the unblock, result).
fn case(restart: bool, block: extern "C" fn(*mut libc::c_void) -> *mut libc::c_void, arg: usize, unblock: impl FnOnce()) -> Result<(bool, bool, i64), String> {
    install(restart);
    ON_TARGET.store(0, Ordering::SeqCst);
    TARGET.store(0, Ordering::SeqCst);
    let run: &'static Run = Box::leak(Box::new(Run { done: AtomicBool::new(false), result: AtomicI64::new(i64::MIN) }));
    let mut th: libc::pthread_t = unsafe { std::mem::zeroed() };
    ARG.store(arg, Ordering::SeqCst);
    RUN.store(run as *const Run as usize, Ordering::SeqCst);
    assert_eq!(unsafe { libc::pthread_create(&mut th, std::ptr::null(), block, std::ptr::null_mut()) }, 0);
    TARGET.store(th as u64, Ordering::SeqCst);
    // up to 5 s for the thread to reach its wait and take the handler (a new thread can be slow to start under load); then 300 ms more
    let t = Instant::now();
    while ON_TARGET.load(Ordering::SeqCst) == 0 && !run.done.load(Ordering::SeqCst) && t.elapsed() < Duration::from_secs(5) {
        std::thread::sleep(Duration::from_millis(5));
    }
    std::thread::sleep(Duration::from_millis(300));
    let (ran, early) = (ON_TARGET.load(Ordering::SeqCst) > 0, run.done.load(Ordering::SeqCst));
    unblock();
    let t = Instant::now();
    while !run.done.load(Ordering::SeqCst) {
        if t.elapsed() > Duration::from_secs(10) {
            return Err(format!("the thread did not return 10 s after it was unblocked (handler ran: {ran})"));
        }
        std::thread::sleep(Duration::from_millis(5));
    }
    unsafe { libc::pthread_join(th, std::ptr::null_mut()) };
    Ok((ran, early, run.result.load(Ordering::SeqCst)))
}

static ARG: AtomicUsize = AtomicUsize::new(0);
static RUN: AtomicUsize = AtomicUsize::new(0);

fn finish(r: i64) {
    while TARGET.load(Ordering::SeqCst) == 0 {
        std::hint::spin_loop();
    }
    let run = unsafe { &*(RUN.load(Ordering::SeqCst) as *const Run) };
    run.result.store(r, Ordering::SeqCst);
    run.done.store(true, Ordering::SeqCst);
}

extern "C" fn do_read(_: *mut libc::c_void) -> *mut libc::c_void {
    while TARGET.load(Ordering::SeqCst) == 0 {
        std::hint::spin_loop(); // the handler counts by thread
    }
    let mut b = [0u8; 1];
    let n = unsafe { libc::read(ARG.load(Ordering::SeqCst) as i32, b.as_mut_ptr().cast(), 1) };
    finish(if n < 0 { -(std::io::Error::last_os_error().raw_os_error().unwrap() as i64) } else { n as i64 });
    std::ptr::null_mut()
}

fn read_case(restart: bool) -> Result<(bool, bool, i64), String> {
    let mut fds = [0; 2];
    assert_eq!(unsafe { libc::pipe(fds.as_mut_ptr()) }, 0);
    let wr = fds[1];
    let r = case(restart, do_read, fds[0] as usize, move || {
        unsafe { libc::write(wr, b"x".as_ptr().cast(), 1) };
    });
    unsafe {
        libc::close(fds[0]);
        libc::close(fds[1]);
    }
    r
}

#[repr(C)]
struct UnfairLock(u32);
extern "C" {
    fn os_unfair_lock_lock(l: *mut UnfairLock);
    fn os_unfair_lock_unlock(l: *mut UnfairLock);
}

extern "C" fn do_lock(_: *mut libc::c_void) -> *mut libc::c_void {
    while TARGET.load(Ordering::SeqCst) == 0 {
        std::hint::spin_loop();
    }
    let l = ARG.load(Ordering::SeqCst) as *mut UnfairLock;
    unsafe {
        os_unfair_lock_lock(l);
        os_unfair_lock_unlock(l);
    }
    finish(0);
    std::ptr::null_mut()
}

fn lock_case() -> Result<(bool, bool, i64), String> {
    let l = Box::leak(Box::new(UnfairLock(0))) as *mut UnfairLock;
    unsafe { os_unfair_lock_lock(l) };
    case(true, do_lock, l as usize, move || unsafe { os_unfair_lock_unlock(l) })
}

fn check(got: Result<(bool, bool, i64), String>, want: (bool, bool, i64)) -> Result<(), String> {
    let got = got?;
    if got == want { Ok(()) } else { Err(format!("(handler ran while blocked, returned before the unblock, result) {got:?}, want {want:?}")) }
}

fn main() {
    let on = std::env::var_os("CARGO_APPLE_PROBE_WSYS").is_some();
    let filter: Vec<String> = std::env::args().skip(1).filter(|a| !a.starts_with('-')).collect();
    let tests: [(&str, fn() -> Result<(), String>); 3] = [
        ("signal_before_the_wait_ends_a_read_with_sa_restart", || check(read_case(true), (true, false, 1))),
        ("signal_before_the_wait_ends_a_read_without_sa_restart", || check(read_case(false), (true, true, -(libc::EINTR as i64)))),
        ("signal_before_the_wait_ends_an_unfair_lock_wait", || check(lock_case(), (true, false, 0))),
    ];
    println!("\nrunning {} tests", tests.len());
    let mut failed = 0;
    for (name, f) in tests {
        if !filter.is_empty() && !filter.iter().any(|x| name.contains(x.as_str())) {
            continue;
        }
        if !on {
            println!("test {name} ... ignored");
            continue;
        }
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
