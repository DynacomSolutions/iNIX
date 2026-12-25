//! 10.INIX-850: a child spawned with POSIX_SPAWN_START_SUSPENDED, started with pid_resume (BSD 434) and stopped with pid_suspend (433),
//! and task_info TASK_BASIC_INFO_64 (flavour 18 on arm64) on self and on the child's name port (task_name_for_pid). runningboardd
//! resumes the app it spawned suspended, and SpringBoard reads the app's CPU times with flavour 18; under dxrun both failed (ENOSYS,
//! KERN_INVALID_ARGUMENT). Values: the Mac runner's (xctest oracle runs 43700031334, 43700645176). The test binary runs as an ordinary user;
//! there darwin's pid_suspend and pid_resume are EPERM, and as root (runningboardd), and on the iOS simulator, they work one level deep. dxrun
//! follows root, so the darwin asserts take either Mac line, picked by the first pid_suspend. 14.INIX-914: dxrun's pid_suspend works again (bsd.c),
//! so no assert takes ENOSYS: the Mac never gives it. (A device with no SpringBoard gets DXRUN_PIDSUSPEND=0 from sim-launch; this test does not run there.)
#![cfg(target_vendor = "apple")]
use std::ffi::CString;
use std::time::{Duration, Instant};

extern "C" {
    fn pid_resume(pid: i32) -> i32;
    fn pid_suspend(pid: i32) -> i32;
    fn mach_task_self() -> u32;
    fn task_name_for_pid(t: u32, pid: i32, out: *mut u32) -> i32;
    fn task_info(t: u32, flavor: u32, info: *mut i32, cnt: *mut u32) -> i32;
    fn mach_port_deallocate(t: u32, n: u32) -> i32;
}

fn errno() -> i32 { std::io::Error::last_os_error().raw_os_error().unwrap_or(0) }
fn res(r: i32) -> String { if r == 0 { "0".into() } else { format!("-1/{}", errno()) } }

/// the child: write MARK, then sleep
#[test]
fn pid_resume_child() {
    if let Ok(p) = std::env::var("INIX850_MARK") { std::fs::write(p, "ran").unwrap(); std::thread::sleep(Duration::from_secs(20)); }
}

fn spawn(mark: &std::path::Path, suspended: bool) -> i32 { spawn_as(mark, suspended, "INIX850_MARK", "pid_resume_child") }

/// posix_spawn this test binary to run the test CHILD, with the environment variable VAR set to MARK
fn spawn_as(mark: &std::path::Path, suspended: bool, var: &str, child: &str) -> i32 {
    let exe = CString::new(std::env::current_exe().unwrap().to_str().unwrap()).unwrap();
    let args = [exe.clone(), CString::new("--exact").unwrap(), CString::new(child).unwrap(), CString::new("-q").unwrap()];
    let mut argv: Vec<*mut libc::c_char> = args.iter().map(|a| a.as_ptr() as *mut _).collect(); argv.push(std::ptr::null_mut());
    let envs: Vec<CString> = std::env::vars().map(|(k, v)| CString::new(format!("{k}={v}")).unwrap())
        .chain([CString::new(format!("{var}={}", mark.display())).unwrap()]).collect();
    let mut envp: Vec<*mut libc::c_char> = envs.iter().map(|a| a.as_ptr() as *mut _).collect(); envp.push(std::ptr::null_mut());
    let mut attr: libc::posix_spawnattr_t = std::ptr::null_mut();
    let mut fa: libc::posix_spawn_file_actions_t = std::ptr::null_mut();
    let mut pid = 0;
    unsafe {
        libc::posix_spawnattr_init(&mut attr);
        if suspended { libc::posix_spawnattr_setflags(&mut attr, 0x0080 /* POSIX_SPAWN_START_SUSPENDED */); }
        libc::posix_spawn_file_actions_init(&mut fa);
        let null = CString::new("/dev/null").unwrap();
        libc::posix_spawn_file_actions_addopen(&mut fa, 1, null.as_ptr(), libc::O_WRONLY, 0);
        libc::posix_spawn_file_actions_addopen(&mut fa, 2, null.as_ptr(), libc::O_WRONLY, 0);
        assert_eq!(libc::posix_spawn(&mut pid, exe.as_ptr(), &fa, &attr, argv.as_ptr(), envp.as_ptr()), 0);
        libc::posix_spawnattr_destroy(&mut attr); libc::posix_spawn_file_actions_destroy(&mut fa);
    }
    pid
}

/// whether MARK appears within MS milliseconds
fn ran_within(mark: &std::path::Path, ms: u64) -> bool {
    let t = Instant::now();
    while t.elapsed() < Duration::from_millis(ms) { if mark.exists() { return true; } std::thread::sleep(Duration::from_millis(20)); }
    mark.exists()
}

fn reap(pid: i32) { unsafe { libc::kill(pid, libc::SIGKILL); let mut s = 0; libc::waitpid(pid, &mut s, 0); } }

/// task_info flavour 18 (40 bytes): kr, count out, suspend_count, whether virtual and resident sizes are nonzero, policy, and whether the
/// user and system times (seconds, microseconds) are below 1000 s
fn basic_info(t: u32) -> String {
    let mut b = [0x5a5a5a5ai32; 12];
    let mut cnt: u32 = 10;
    let kr = unsafe { task_info(t, 18, b.as_mut_ptr(), &mut cnt) };
    if kr != 0 { return format!("kr {kr}"); }
    let u = |i: usize| b[i] as u32 as u64 | (b[i + 1] as u32 as u64) << 32;
    let times = (b[5] as u32) < 1000 && (b[6] as u32) < 1_000_000 && (b[7] as u32) < 1000 && (b[8] as u32) < 1_000_000;
    format!("kr 0 cnt {cnt} suspend {} vsize {} rss {} times {} policy {} tail {:#x}", b[0], (u(1) > 0) as i32, (u(3) > 0) as i32, times as i32, b[9], b[10])
}

#[test]
fn spawn_suspended_then_pid_resume_record() {
    let dir = std::env::temp_dir();
    let mark = dir.join(format!("inix850-{}", std::process::id()));
    let _ = std::fs::remove_file(&mark);
    let pid = spawn(&mark, true);
    let early = ran_within(&mark, 700);
    let mut name = 0u32;
    let tn = unsafe { task_name_for_pid(mach_task_self(), pid, &mut name) };
    let info_susp = if tn == 0 { basic_info(name) } else { "-".into() };
    let r1 = res(unsafe { pid_resume(pid) });
    let late = ran_within(&mark, 3000);
    let info_run = if tn == 0 { basic_info(name) } else { "-".into() };
    let r2 = res(unsafe { pid_resume(pid) });
    let s1 = res(unsafe { pid_suspend(pid) });
    let info_s = if tn == 0 { basic_info(name) } else { "-".into() };
    let s2 = res(unsafe { pid_suspend(pid) });
    let r3 = res(unsafe { pid_resume(pid) });
    let r4 = res(unsafe { pid_resume(pid) });
    if tn == 0 { unsafe { mach_port_deallocate(mach_task_self(), name) }; }
    reap(pid);
    let _ = std::fs::remove_file(&mark);
    let line = format!("ran before resume {} ; name port kr {tn} ; info suspended: {info_susp} ; resume {r1} ; ran after {} ; info running: {info_run} ; \
        resume again {r2} ; suspend {s1} ; info: {info_s} ; suspend again {s2} ; resume {r3} ; resume again {r4}", early as i32, late as i32);
    let info = |n: u32| format!("kr 0 cnt 10 suspend {} vsize 1 rss 1 times 1 policy 1 tail 0x5a5a5a5a", n);
    let head = format!("ran before resume 0 ; name port kr 0 ; info suspended: {} ; resume -1/1 ; ran after 0 ; info running: {} ; resume again -1/1", info(1), info(1));
    // pid_suspend: 0 (root, simulator) or EPERM (darwin user), the Mac's two lines; never ENOSYS (14.INIX-914)
    let want = if s1 == "0" { format!("{head} ; suspend 0 ; info: {} ; suspend again -1/1 ; resume 0 ; resume again -1/1", info(2)) }
        else { format!("{head} ; suspend -1/1 ; info: {} ; suspend again -1/1 ; resume -1/1 ; resume again -1/1", info(1)) };
    assert_eq!(line, want);
}

#[test]
fn pid_resume_errors_and_self_info_record() {
    let mark = std::env::temp_dir().join(format!("inix850b-{}", std::process::id()));
    let pid = spawn(&mark, false);
    ran_within(&mark, 3000);
    let not_susp = res(unsafe { pid_resume(pid) });
    reap(pid);
    let _ = std::fs::remove_file(&mark);
    let line = format!("resume not suspended {not_susp} ; resume reaped {} ; resume 99999 {} ; resume 1 {} ; resume 0 {} ; resume -1 {} ; self: {}",
        res(unsafe { pid_resume(pid) }), res(unsafe { pid_resume(99999) }), res(unsafe { pid_resume(1) }),
        res(unsafe { pid_resume(0) }), res(unsafe { pid_resume(-1) }), basic_info(unsafe { mach_task_self() }));
    assert_eq!(line, "resume not suspended -1/1 ; resume reaped -1/3 ; resume 99999 -1/3 ; resume 1 -1/1 ; resume 0 -1/1 ; resume -1 -1/3 ; self: kr 0 cnt 10 suspend 0 vsize 1 rss 1 times 1 policy 1 tail 0x5a5a5a5a");
}

extern "C" fn on_cont(_: i32) { if let Ok(p) = std::env::var("INIX850_SIG") { append(&p, b"C"); } }
fn append(p: &str, b: &[u8]) { use std::io::Write; if let Ok(mut f) = std::fs::OpenOptions::new().append(true).create(true).open(p) { let _ = f.write_all(b); } }

/// the child for the signal test: a SIGCONT handler without SA_RESTART, then read() on a pipe nobody writes; writes R when ready, C when the
/// handler runs, E when read() returns EINTR
#[test]
fn pid_suspend_child() {
    let Ok(p) = std::env::var("INIX850_SIG") else { return };
    unsafe {
        let mut sa: libc::sigaction = std::mem::zeroed();
        sa.sa_sigaction = on_cont as usize; sa.sa_flags = 0;
        libc::sigaction(libc::SIGCONT, &sa, std::ptr::null_mut());
        let mut fds = [0; 2]; libc::pipe(fds.as_mut_ptr());
        append(&p, b"R");
        let mut b = [0u8; 1];
        loop { if libc::read(fds[0], b.as_mut_ptr() as *mut _, 1) < 0 && errno() == libc::EINTR { append(&p, b"E"); } }
    }
}

fn wait_status(pid: i32) -> String {
    let mut s = 0;
    let r = unsafe { libc::waitpid(pid, &mut s, libc::WNOHANG | libc::WUNTRACED | libc::WCONTINUED) };
    if r <= 0 { return format!("{r}"); }
    if libc::WIFSTOPPED(s) { format!("stopped {}", libc::WSTOPSIG(s)) } else if libc::WIFCONTINUED(s) { "continued".into() } else { format!("status {s:#x}") }
}

#[test]
fn pid_suspend_is_not_a_signal_record() {
    let mark = std::env::temp_dir().join(format!("inix850c-{}", std::process::id()));
    let _ = std::fs::remove_file(&mark);
    // a suspended spawn, as runningboardd makes: what the parent's waitpid sees before the resume
    let pid0 = spawn(&mark.with_extension("x"), true);
    std::thread::sleep(Duration::from_millis(300));
    let w0 = wait_status(pid0);
    unsafe { pid_resume(pid0) };
    std::thread::sleep(Duration::from_millis(300));
    let w0b = wait_status(pid0);
    reap(pid0); let _ = std::fs::remove_file(mark.with_extension("x"));
    // a running child with a SIGCONT handler, blocked in read()
    let exe = std::env::current_exe().unwrap();
    let child = std::process::Command::new(&exe).args(["--exact", "pid_suspend_child", "-q"]).env("INIX850_SIG", &mark)
        .stdout(std::process::Stdio::null()).stderr(std::process::Stdio::null()).spawn().unwrap();
    let pid = child.id() as i32;
    let t = Instant::now(); while t.elapsed() < Duration::from_secs(5) && !mark.exists() { std::thread::sleep(Duration::from_millis(20)); }
    std::thread::sleep(Duration::from_millis(200));
    let s = res(unsafe { pid_suspend(pid) });
    std::thread::sleep(Duration::from_millis(300));
    let w1 = wait_status(pid);
    let r = res(unsafe { pid_resume(pid) });
    std::thread::sleep(Duration::from_millis(300));
    let w2 = wait_status(pid);
    let seen = String::from_utf8_lossy(&std::fs::read(&mark).unwrap_or_default()).to_string();
    reap(pid); let _ = std::fs::remove_file(&mark);
    // the Mac's waitpid(WUNTRACED) reports the held child as "stopped 0"; dxrun's hold is no host stop and reports nothing (0): the one
    // difference, docs/research/inix-850-pid-resume.md
    let w0 = if w0 == "0" { "stopped 0".to_string() } else { w0 };
    let line = format!("spawn suspended: waitpid {w0} ; after resume {w0b} ; running child: suspend {s} ; waitpid {w1} ; resume {r} ; waitpid {w2} ; child saw {seen}");
    // pid_suspend is 0 (root, simulator) or EPERM (darwin user); the resume answers the same, as the Mac does (never ENOSYS: 14.INIX-914)
    let x = if s == "0" { "0" } else { "-1/1" };
    assert_eq!(line, format!("spawn suspended: waitpid stopped 0 ; after resume 0 ; running child: suspend {x} ; waitpid 0 ; resume {x} ; waitpid 0 ; child saw R"));
}

/// 10.INIX-850: four threads spawn suspended at once; each posix_spawn returns with its own child held. (dxrun named each child's sync pipe in
/// one string shared by all spawning threads: two children could get the same pipe and a posix_spawn waited for ever.)
#[test]
fn spawn_suspended_from_four_threads_at_once() {
    let dir = std::env::temp_dir();
    let (tx, rx) = std::sync::mpsc::channel();
    for k in 0..4 {
        let tx = tx.clone(); let mark = dir.join(format!("inix850d-{}-{k}", std::process::id()));
        std::thread::spawn(move || { let _ = std::fs::remove_file(&mark); let pid = spawn(&mark, true); let _ = tx.send((pid, mark)); });
    }
    let mut got = Vec::new();
    for _ in 0..4 { if let Ok(x) = rx.recv_timeout(Duration::from_secs(60)) { got.push(x); } }
    let ran = got.iter().filter(|(_, m)| m.exists()).count();
    for (pid, m) in &got { reap(*pid); let _ = std::fs::remove_file(m); }
    assert_eq!(format!("spawned {} ; ran while held {ran}", got.len()), "spawned 4 ; ran while held 0");
}

extern "C" {
    fn mach_port_allocate(t: u32, right: u32, name: *mut u32) -> i32;
    fn mach_port_mod_refs(t: u32, name: u32, right: u32, delta: i32) -> i32;
}

/// 14.INIX-914: the counters of the lock test. A MAP_SHARED file mapping of SLOTS u64 values: each child thread owns one slot and the parent reads
/// all of them directly. The child cannot hide a thread that runs during a hold, as a count that one thread wrote to a file could.
const PORT_THREADS: usize = 4;
const CHURN_THREADS: usize = 2;
/// slot 0 is the main thread, then the port threads, then the thread-churn threads: one slot for each writer, so none stays 0
const SLOTS: usize = 1 + PORT_THREADS + CHURN_THREADS;

fn map_counters(path: &std::path::Path) -> Option<&'static [std::sync::atomic::AtomicU64]> {
    use std::os::unix::io::AsRawFd;
    let f = std::fs::OpenOptions::new().read(true).write(true).open(path).ok()?;
    unsafe {
        let m = libc::mmap(std::ptr::null_mut(), SLOTS * 8, libc::PROT_READ | libc::PROT_WRITE, libc::MAP_SHARED, f.as_raw_fd(), 0);
        if m == libc::MAP_FAILED { return None; }
        Some(std::slice::from_raw_parts(m as *const std::sync::atomic::AtomicU64, SLOTS))
    }
}

fn slots_of(c: &[std::sync::atomic::AtomicU64]) -> Vec<u64> { c.iter().map(|a| a.load(std::sync::atomic::Ordering::Relaxed)).collect() }

/// 14.INIX-914: the child of the lock test. Slots 1 to 4: four threads make and drop mach ports in a loop (dxrun takes its port table lock in each
/// call). Slots 5 and 6: two threads make and join a short thread in a loop (new threads made during and after a hold must be held too), and the
/// short thread counts in its parent's slot. Slot 0: the main thread does the port loop as well. It stops by itself after 60 s.
#[test]
fn pid_suspend_lock_child() {
    use std::sync::atomic::Ordering;
    let Ok(p) = std::env::var("INIX914_COUNT") else { return };
    let c = map_counters(std::path::Path::new(&p)).expect("the child cannot map the counters");
    fn ports(slot: &'static std::sync::atomic::AtomicU64) {
        let mut name = 0u32;
        unsafe {
            if mach_port_allocate(mach_task_self(), 1 /* MACH_PORT_RIGHT_RECEIVE */, &mut name) == 0 {
                mach_port_mod_refs(mach_task_self(), name, 1, -1);
            }
        }
        slot.fetch_add(1, Ordering::Relaxed);
    }
    for i in 1..=PORT_THREADS { let s = &c[i]; std::thread::spawn(move || loop { ports(s); }); }
    for i in PORT_THREADS + 1..=PORT_THREADS + CHURN_THREADS {
        let s = &c[i];
        std::thread::spawn(move || loop {
            let h = std::thread::spawn(move || { s.fetch_add(1, Ordering::Relaxed); });
            let _ = h.join();
            s.fetch_add(1, Ordering::Relaxed);
        });
    }
    let t = Instant::now();
    while t.elapsed() < Duration::from_secs(60) { ports(&c[0]); }
}

/// 14.INIX-914: pid_suspend of a process whose threads take dxrun's own locks all the time (the port table's), then pid_resume, twenty times. dxrun's
/// hold used to start in the signal handler, on whatever thread took the signal, even one that held a dxrun lock: the hold then waited for a thread that
/// waited for that lock, the process stayed stopped after pid_resume, and the task port requests timed out. Each round: the call returns, every thread's
/// counter (a MAP_SHARED file the parent reads directly) stands still while held, and it runs again after pid_resume. An ordinary Mac user gets EPERM for pid_suspend: the rounds then only check that
/// the process runs.
#[test]
fn pid_suspend_under_lock_contention_ends_running() {
    let mark = std::env::temp_dir().join(format!("inix914-{}", std::process::id()));
    let _ = std::fs::remove_file(&mark);
    std::fs::write(&mark, [0u8; SLOTS * 8]).unwrap();
    let c = map_counters(&mark).expect("the parent cannot map the counters");
    let total = |c: &[std::sync::atomic::AtomicU64]| slots_of(c).iter().sum::<u64>();
    let pid = spawn_as(&mark, false, "INIX914_COUNT", "pid_suspend_lock_child");
    let t = Instant::now();
    while t.elapsed() < Duration::from_secs(60) && slots_of(c).iter().any(|&v| v == 0) { std::thread::sleep(Duration::from_millis(50)); }
    assert!(slots_of(c).iter().all(|&v| v > 0), "a child thread never counted: {:?}", slots_of(c));
    let mut log = String::new();
    let mut held_rounds = 0;
    for round in 0..20 {
        let started = Instant::now();
        let s = res(unsafe { pid_suspend(pid) });
        let took = started.elapsed();
        if s == "0" {
            held_rounds += 1;
            // pid_suspend can return before every thread is held (as xnu does for a thread in the kernel): wait until the counters stand still
            let mut a = slots_of(c);
            let settle = Instant::now();
            while settle.elapsed() < Duration::from_secs(1) {
                std::thread::sleep(Duration::from_millis(20));
                let n = slots_of(c);
                let same = n == a;
                a = n;
                if same { break; }
            }
            std::thread::sleep(Duration::from_millis(150));
            let b = slots_of(c);
            if a != b { log += &format!("round {round}: a thread ran while held ({a:?} to {b:?}) ; "); }
            let r = res(unsafe { pid_resume(pid) });
            if r != "0" { log += &format!("round {round}: resume {r} ; "); }
        } else if s != "-1/1" { log += &format!("round {round}: suspend {s} ; "); }
        if took > Duration::from_secs(2) { log += &format!("round {round}: suspend took {took:?} ; "); }
        // running again
        let a = total(c);
        let t = Instant::now();
        while t.elapsed() < Duration::from_secs(5) && total(c) == a { std::thread::sleep(Duration::from_millis(20)); }
        if total(c) == a { log += &format!("round {round}: no progress 5 s after pid_resume ; "); break; }
    }
    // the task port answers: task_info on the child's name port (a stopped process times out after 20 s)
    let mut name = 0u32;
    let tn = unsafe { task_name_for_pid(mach_task_self(), pid, &mut name) };
    let info = if tn == 0 { basic_info(name) } else { "-".into() };
    if tn == 0 { unsafe { mach_port_deallocate(mach_task_self(), name) }; }
    reap(pid);
    let _ = std::fs::remove_file(&mark);
    assert_eq!(log, "", "held rounds {held_rounds}");
    if tn == 0 { assert!(info.contains("suspend 0 "), "after the last pid_resume: {info}"); }
}

/// 14.INIX-914: pid_suspend of an idle process (its threads all wait in a system call) returns at once. xnu returns when no thread runs user code,
/// and a blocked thread does not. dxrun sent its signal to one thread, in mach_msg, which could not hold, so the call waited its 5 s limit. xnu's
/// call has no such wait and never gives EAGAIN: it returns 0, EPERM, ESRCH or EINVAL. So the call must give 0 (or EPERM for an ordinary Mac
/// user) well inside 2 s, twice.
#[test]
fn pid_suspend_of_an_idle_process_returns_at_once() {
    let mark = std::env::temp_dir().join(format!("inix914i-{}", std::process::id()));
    let _ = std::fs::remove_file(&mark);
    let pid = spawn(&mark, false);
    assert!(ran_within(&mark, 60_000), "the child never ran");
    std::thread::sleep(Duration::from_millis(300));
    let mut log = String::new();
    for round in 0..2 {
        let started = Instant::now();
        let s = res(unsafe { pid_suspend(pid) });
        let took = started.elapsed();
        if s != "0" && s != "-1/1" { log += &format!("round {round}: suspend {s} ; "); }
        if took > Duration::from_secs(2) { log += &format!("round {round}: suspend took {took:?} ; "); }
        if s == "0" {
            let r = res(unsafe { pid_resume(pid) });
            if r != "0" { log += &format!("round {round}: resume {r} ; "); }
        }
    }
    reap(pid);
    let _ = std::fs::remove_file(&mark);
    assert_eq!(log, "");
}
