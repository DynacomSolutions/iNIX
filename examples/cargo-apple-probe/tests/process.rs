//! 10.INIX-777 and 10.INIX-775: child processes and terminals, as Rust test binaries use them (consumer apps). macOS only: an iOS
//! simulator process has no /bin/sh of its own. The same names and outcomes are expected under dxrun on Linux and on a Mac.
#![cfg(target_os = "macos")]
use std::io::{BufRead, BufReader, Read};
use std::os::unix::process::{CommandExt, ExitStatusExt};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

const CHILD: &str = env!("CARGO_BIN_EXE_probe-child");
const SZOMB: u32 = 5;

/// 10.INIX-792: a child that is killed and collected when it is dropped. A test that fails between spawning `probe-child sleep` and
/// ending it otherwise leaves the child running (600 s) with the test's stderr open, and a piped `cargo test` waits for it.
struct Kid(Child);
impl std::ops::Deref for Kid {
    type Target = Child;
    fn deref(&self) -> &Child { &self.0 }
}
impl std::ops::DerefMut for Kid {
    fn deref_mut(&mut self) -> &mut Child { &mut self.0 }
}
impl Drop for Kid {
    fn drop(&mut self) {
        if let Ok(None) = self.0.try_wait() {
            let _ = self.0.kill();
            let _ = self.0.wait();
        }
    }
}

/// A child that has printed "ready", so it runs its own code (signals now reach its handlers, not dyld's start-up).
fn ready(action: &str) -> Kid {
    let mut c = Kid(Command::new(CHILD).arg(action).stdout(Stdio::piped()).spawn().unwrap());
    let mut line = String::new();
    BufReader::new(c.stdout.as_mut().unwrap()).read_line(&mut line).unwrap();
    assert_eq!(line, "ready\n");
    c
}

fn bsdinfo(pid: u32) -> Option<libc::proc_bsdinfo> {
    let size = std::mem::size_of::<libc::proc_bsdinfo>() as i32;
    let mut b: libc::proc_bsdinfo = unsafe { std::mem::zeroed() };
    let got = unsafe { libc::proc_pidinfo(pid as i32, libc::PROC_PIDTBSDINFO, 0, std::ptr::addr_of_mut!(b).cast(), size) };
    (got == size).then_some(b)
}

fn comm(b: &libc::proc_bsdinfo) -> String {
    let c: Vec<u8> = b.pbi_comm.iter().take_while(|&&c| c != 0).map(|&c| c as u8).collect();
    String::from_utf8(c).unwrap()
}

#[test]
fn process_exit_status() {
    assert_eq!(Command::new(CHILD).args(["exit", "7"]).status().unwrap().code(), Some(7));
    assert_eq!(Command::new(CHILD).args(["exit", "0"]).status().unwrap().code(), Some(0));
}

/// sh is Darwin's /bin/sh: it runs the Mach-O child itself (a host shell answered "Exec format error"), hands back its exit status and
/// passes argv[0] as given (`exec -a`).
#[test]
fn process_sh_runs_a_darwin_child() {
    let out = Command::new("sh")
        .args(["-c", "\"$0\" exit 5; echo \"status $?\"; exec -a renamed \"$0\" argv0"])
        .arg(CHILD)
        .output()
        .unwrap();
    assert!(out.status.success(), "{out:?}");
    assert_eq!(String::from_utf8(out.stdout).unwrap(), "status 5\nrenamed\n");
    assert_eq!(Command::new("sh").args(["-c", "exit 9"]).status().unwrap().code(), Some(9));
}

/// The umask set by the shell reaches the program it execs.
#[test]
fn process_umask_reaches_an_exec_child() {
    let dir = std::env::temp_dir().join(format!("cargo-apple-probe-umask-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir(&dir).unwrap();
    let f = dir.join("f");
    let s = Command::new("sh").args(["-c", "umask 077; exec \"$0\" create \"$1\""]).arg(CHILD).arg(&f).status().unwrap();
    assert!(s.success());
    use std::os::unix::fs::PermissionsExt;
    let mode = std::fs::metadata(&f).unwrap().permissions().mode() & 0o777;
    std::fs::remove_dir_all(&dir).unwrap();
    assert_eq!(mode, 0o600, "{mode:o}");
}

#[test]
fn process_sigterm_ends_a_child() {
    let mut c = ready("sleep");
    assert_eq!(unsafe { libc::kill(c.id() as i32, libc::SIGTERM) }, 0);
    assert_eq!(c.wait().unwrap().signal(), Some(libc::SIGTERM));
}

#[test]
fn process_sigterm_runs_the_handler() {
    let mut c = ready("term-handler");
    assert_eq!(unsafe { libc::kill(c.id() as i32, libc::SIGTERM) }, 0);
    assert_eq!(c.wait().unwrap().code(), Some(42));
}

#[test]
fn process_kill_ends_a_child() {
    let mut c = ready("sleep");
    c.kill().unwrap();
    assert_eq!(c.wait().unwrap().signal(), Some(libc::SIGKILL));
}

/// proc_pidinfo(PROC_PIDTBSDINFO) of a child: its own pid, parent, owner and start time (a consumer's process-ident names a process
/// by them), and no answer (ESRCH) once it has ended, collected or not.
#[test]
fn process_bsdinfo_describes_a_child() {
    let me = bsdinfo(std::process::id()).unwrap();
    let mut c = ready("sleep");
    let pid = c.id();
    let a = bsdinfo(pid).unwrap();
    assert_eq!(a.pbi_pid, pid);
    assert_eq!(a.pbi_ppid, std::process::id());
    assert_eq!(a.pbi_uid, unsafe { libc::getuid() });
    assert_ne!(a.pbi_status, SZOMB);
    assert_eq!(comm(&a), "probe-child");
    assert!(a.pbi_start_tvsec > 0);
    assert!((me.pbi_start_tvsec, me.pbi_start_tvusec) <= (a.pbi_start_tvsec, a.pbi_start_tvusec));
    let b = bsdinfo(pid).unwrap();
    assert_eq!((a.pbi_start_tvsec, a.pbi_start_tvusec), (b.pbi_start_tvsec, b.pbi_start_tvusec));
    assert_eq!(unsafe { libc::kill(pid as i32, libc::SIGKILL) }, 0);
    // Ended but not yet collected: no answer either (xnu's proc_find skips a zombie)
    let end = Instant::now() + Duration::from_secs(60);
    while bsdinfo(pid).is_some() && Instant::now() < end {
        std::thread::sleep(Duration::from_millis(20));
    }
    assert!(bsdinfo(pid).is_none(), "still described after SIGKILL");
    assert_eq!(c.wait().unwrap().signal(), Some(libc::SIGKILL));
    assert!(bsdinfo(pid).is_none());
}

#[test]
fn process_bsdinfo_of_no_process() {
    assert!(bsdinfo(i32::MAX as u32).is_none());
    assert_eq!(std::io::Error::last_os_error().raw_os_error(), Some(libc::ESRCH));
}

/// openpty, then /bin/sh in a new session with the terminal as its controlling tty (setsid and TIOCSCTTY in the forked child, as
/// portable-pty does): the shell sees a terminal of the size given, and `stty -echo` there shows on the master's termios.
#[test]
fn pty_session_runs_sh_on_its_terminal() {
    let (mut m, mut s) = (0, 0);
    let mut ws = libc::winsize { ws_row: 24, ws_col: 80, ws_xpixel: 0, ws_ypixel: 0 };
    assert_eq!(unsafe { libc::openpty(&mut m, &mut s, std::ptr::null_mut(), std::ptr::null_mut(), &mut ws) }, 0);
    let mut t: libc::termios = unsafe { std::mem::zeroed() };
    assert_eq!(unsafe { libc::tcgetattr(m, &mut t) }, 0);
    assert_ne!(t.c_lflag & libc::ECHO, 0);
    assert_ne!(t.c_lflag & libc::ICANON, 0);
    let slave = unsafe { <std::fs::File as std::os::fd::FromRawFd>::from_raw_fd(s) };
    let mut cmd = Command::new("/bin/sh");
    cmd.args(["-c", "test -t 0 && echo tty; stty size; stty -echo; echo set; sleep 5"])
        .stdin(slave.try_clone().unwrap())
        .stdout(slave.try_clone().unwrap())
        .stderr(slave);
    unsafe {
        cmd.pre_exec(|| {
            if libc::setsid() < 0 || libc::ioctl(0, libc::TIOCSCTTY as _, 0) < 0 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(())
        });
    }
    let mut child = cmd.spawn().unwrap();
    drop(cmd);
    assert_eq!(unsafe { libc::getsid(child.id() as i32) }, child.id() as i32);
    let mut master = unsafe { <std::fs::File as std::os::fd::FromRawFd>::from_raw_fd(m) };
    let (tx, rx) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let mut seen = Vec::new();
        let mut b = [0u8; 256];
        while let Ok(n @ 1..) = master.read(&mut b) {
            seen.extend_from_slice(&b[..n]);
            if seen.windows(5).any(|w| w == b"set\r\n") {
                break;
            }
        }
        tx.send((seen, master)).unwrap();
    });
    let (seen, master) = rx.recv_timeout(Duration::from_secs(120)).expect("no output from the shell");
    let text = String::from_utf8_lossy(&seen).into_owned();
    assert!(text.contains("tty\r\n"), "{text:?}");
    assert!(text.contains("24 80\r\n"), "{text:?}");
    assert!(text.contains("set\r\n"), "{text:?}");
    assert_eq!(unsafe { libc::tcgetattr(std::os::fd::AsRawFd::as_raw_fd(&master), &mut t) }, 0);
    assert_eq!(t.c_lflag & libc::ECHO, 0);
    assert_ne!(t.c_lflag & libc::ICANON, 0);
    child.kill().unwrap();
    child.wait().unwrap();
}

/// A child in a process group of its own (posix_spawn POSIX_SPAWN_SETPGROUP, as a consumer's hil starts a step) runs, says so and ends
/// with its group (killpg).
#[test]
fn process_group_of_its_own() {
    let out = Command::new(CHILD).args(["exit", "4"]).process_group(0).status().unwrap();
    assert_eq!(out.code(), Some(4));
    let mut c = Kid(Command::new(CHILD).arg("sleep").stdout(Stdio::piped()).process_group(0).spawn().unwrap());
    let mut line = String::new();
    BufReader::new(c.stdout.as_mut().unwrap()).read_line(&mut line).unwrap();
    assert_eq!(line, "ready\n");
    let pid = c.id() as i32;
    assert_eq!(unsafe { libc::getpgid(pid) }, pid);
    assert_ne!(unsafe { libc::getpgid(0) }, pid);
    assert_eq!(unsafe { libc::killpg(pid, libc::SIGKILL) }, 0);
    assert_eq!(c.wait().unwrap().signal(), Some(libc::SIGKILL));
}

/// st_birthtime stays when the file is written and its mode changed (it was ctime under dxrun, which both move: a consumer's database
/// quarantine names a file by device, inode and birth time).
#[test]
fn file_birth_time_survives_writes() {
    use std::io::Write;
    let p = std::env::temp_dir().join(format!("cargo-apple-probe-btime-{}", std::process::id()));
    let mut f = std::fs::File::create(&p).unwrap();
    let born = f.metadata().unwrap().created().unwrap();
    std::thread::sleep(Duration::from_millis(50));
    f.write_all(b"more").unwrap();
    f.sync_all().unwrap();
    use std::os::unix::fs::PermissionsExt;
    std::fs::set_permissions(&p, std::fs::Permissions::from_mode(0o600)).unwrap();
    let m = std::fs::metadata(&p).unwrap();
    std::fs::remove_file(&p).unwrap();
    assert_eq!(m.created().unwrap(), born);
    assert!(m.modified().unwrap() > born);
}

/// waitid(P_PID, WEXITED|WNOHANG|WNOWAIT) sees a running child as running and an ended one as ended, without collecting it (a consumer's
/// hil polls a step so); the signal that ended it is Darwin's number (SIGUSR1 is 30 here, 10 on Linux).
#[test]
fn process_waitid_peeks_without_collecting() {
    let peek = |pid: u32| {
        let mut si: libc::siginfo_t = unsafe { std::mem::zeroed() };
        let r = unsafe { libc::waitid(libc::P_PID, pid as libc::id_t, &mut si, libc::WEXITED | libc::WNOHANG | libc::WNOWAIT) };
        assert_eq!(r, 0, "{}", std::io::Error::last_os_error());
        (si.si_signo, unsafe { si.si_pid() }, si.si_code, unsafe { si.si_status() })
    };
    let mut c = ready("sleep");
    let pid = c.id();
    assert_eq!(peek(pid).1, 0, "running");
    assert_eq!(unsafe { libc::kill(pid as i32, libc::SIGUSR1) }, 0);
    let end = Instant::now() + Duration::from_secs(60);
    let got = loop {
        let p = peek(pid);
        if p.1 != 0 || Instant::now() > end {
            break p;
        }
        std::thread::sleep(Duration::from_millis(20));
    };
    assert_eq!(got, (libc::SIGCHLD, pid as i32, libc::CLD_KILLED, libc::SIGUSR1));
    assert_eq!(peek(pid).1, pid as i32, "still there: WNOWAIT");
    assert_eq!(c.wait().unwrap().signal(), Some(libc::SIGUSR1));
}

/// 10.INIX-792: a test that fails while its `probe-child sleep` runs leaves no child behind (one would hold the test's output pipe).
#[test]
fn process_failed_test_leaves_no_child() {
    let (tx, rx) = std::sync::mpsc::channel();
    let r = std::thread::spawn(move || {
        let c = ready("sleep");
        tx.send(c.id()).unwrap();
        panic!("a failed assertion while the child runs");
    })
    .join();
    assert!(r.is_err());
    let pid = rx.recv().unwrap();
    let left = bsdinfo(pid).is_some();
    if left {
        unsafe { libc::kill(pid as i32, libc::SIGKILL) };
        unsafe { libc::waitpid(pid as i32, std::ptr::null_mut(), 0) };
    }
    assert!(!left, "probe-child sleep {pid} still runs after its test failed");
}
