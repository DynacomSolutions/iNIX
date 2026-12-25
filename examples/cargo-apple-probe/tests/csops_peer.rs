//! 10.INIX-823: csops and proc_pidpath on another process. An XPC daemon (containermanagerd, trustd's helpers) checks its client with
//! csops_audittoken; the answer must describe the peer's own program. dxrun found a peer's program only through an argv word ending in
//! "dxrun", so under a dxrun build with another name (dxrun-diag, a copy) every peer had no code signature (ESRCH) and the daemons
//! refused their clients. ci.py also runs this binary under a renamed copy of dxrun, and with the child on a second copy. 10.INIX-851:
//! kern.proc.all of a child, the same way.
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

const CS_OPS_STATUS: u32 = 0;
const CS_VALID: u32 = 0x1;
const CS_OPS_CDHASH: u32 = 5;

extern "C" {
    fn csops(pid: libc::pid_t, ops: u32, useraddr: *mut libc::c_void, usersize: libc::size_t) -> libc::c_int;
    fn proc_pidpath(pid: libc::c_int, buffer: *mut libc::c_void, size: u32) -> libc::c_int;
}

fn status(pid: libc::pid_t) -> Result<u32, i32> {
    let mut f = 0u32;
    if unsafe { csops(pid, CS_OPS_STATUS, (&mut f as *mut u32).cast(), 4) } == 0 {
        Ok(f)
    } else {
        Err(std::io::Error::last_os_error().raw_os_error().unwrap_or(0))
    }
}

/// CS_OPS_CDHASH: the hash of the code directory of the program PID runs (it reads that program's signature)
fn cdhash(pid: libc::pid_t) -> Result<[u8; 20], i32> {
    let mut h = [0u8; 20];
    if unsafe { csops(pid, CS_OPS_CDHASH, h.as_mut_ptr().cast(), 20) } == 0 {
        Ok(h)
    } else {
        Err(std::io::Error::last_os_error().raw_os_error().unwrap_or(0))
    }
}

fn path(pid: libc::pid_t) -> Result<String, i32> {
    let mut b = vec![0u8; 4096];
    let n = unsafe { proc_pidpath(pid, b.as_mut_ptr().cast(), b.len() as u32) };
    if n <= 0 {
        return Err(std::io::Error::last_os_error().raw_os_error().unwrap_or(0));
    }
    b.truncate(n as usize);
    Ok(String::from_utf8_lossy(&b).into_owned())
}

/// a child of this test binary that waits (the harness runs no test with this filter and an argument of its own)
fn child() -> Child {
    let c = Command::new(std::env::current_exe().unwrap())
        .args(["--exact", "csops_peer_child_waits", "--ignored", "--nocapture"])
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .spawn()
        .unwrap();
    // the child has its Darwin program loaded once csops answers for it
    let end = Instant::now() + Duration::from_secs(60);
    while status(c.id() as i32).is_err() && Instant::now() < end {
        std::thread::sleep(Duration::from_millis(50));
    }
    c
}

#[test]
#[ignore]
fn csops_peer_child_waits() {
    let mut s = String::new();
    let _ = std::io::stdin().read_line(&mut s); // until the parent closes stdin
}

#[test]
fn csops_status_of_a_child_is_its_programs() {
    let me = status(unsafe { libc::getpid() }).expect("csops of this process");
    assert_ne!(me & CS_VALID, 0, "this process: status {me:#x}");
    let mut c = child();
    let pid = c.id() as i32;
    let r = status(pid);
    drop(c.stdin.take());
    c.wait().unwrap();
    assert_eq!(r, Ok(me), "csops(CS_OPS_STATUS) of a child running the same program (errno 3 is ESRCH: not known as a process)");
}

#[test]
fn csops_cdhash_of_a_child_is_its_programs() {
    let me = cdhash(unsafe { libc::getpid() }).expect("CS_OPS_CDHASH of this process");
    let mut c = child();
    let r = cdhash(c.id() as i32);
    drop(c.stdin.take());
    c.wait().unwrap();
    assert_eq!(r, Ok(me), "CS_OPS_CDHASH of a child running the same program (errno 3 is ESRCH: dxrun did not know the child's program)");
}

#[test]
fn proc_pidpath_of_a_child_is_its_program() {
    let me = std::fs::canonicalize(std::env::current_exe().unwrap()).unwrap();
    let mut c = child();
    let r = path(c.id() as i32);
    drop(c.stdin.take());
    c.wait().unwrap();
    let got = r.expect("proc_pidpath of a child");
    assert_eq!(std::fs::canonicalize(&got).unwrap(), me, "proc_pidpath {got}");
}

/// the pids sysctl kern.proc.all lists (struct kinfo_proc, 648 bytes on arm64; kp_proc.p_pid at 0x28)
fn proc_all() -> Vec<i32> {
    let mut mib = [libc::CTL_KERN, libc::KERN_PROC, libc::KERN_PROC_ALL, 0];
    let mut n: libc::size_t = 0;
    assert_eq!(unsafe { libc::sysctl(mib.as_mut_ptr(), 4, std::ptr::null_mut(), &mut n, std::ptr::null_mut(), 0) }, 0, "kern.proc.all size");
    let mut b = vec![0u8; n + 64 * 648];
    let mut n = b.len();
    assert_eq!(unsafe { libc::sysctl(mib.as_mut_ptr(), 4, b.as_mut_ptr().cast(), &mut n, std::ptr::null_mut(), 0) }, 0, "kern.proc.all");
    b[..n].chunks_exact(648).map(|k| i32::from_ne_bytes(k[0x28..0x2c].try_into().unwrap())).collect()
}

/// 10.INIX-851: kern.proc.all lists a child (debugserver lists the processes after a refused task_for_pid). dxrun listed another
/// process only when an argv word ended in "dxrun", so under a renamed dxrun (ci.py) the child was missing
#[test]
fn kern_proc_all_lists_a_child() {
    let mut c = child();
    let pid = c.id() as i32;
    let all = proc_all();
    drop(c.stdin.take());
    c.wait().unwrap();
    assert!(all.contains(&unsafe { libc::getpid() }), "kern.proc.all lists this process ({} entries)", all.len());
    assert!(all.contains(&pid), "kern.proc.all lists the child {pid} ({} entries)", all.len());
}
