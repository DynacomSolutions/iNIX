//! 10.INIX-832: posix_spawn and execve of a program file by its mode. A Mac runs a 0755 copy of a program, refuses a 0644 copy with
//! EACCES (13) and a missing path with ENOENT (2). dxrun gave ENOENT for the 0644 copy through posix_spawn and ran it through execve.
use std::ffi::CString;
use std::os::unix::fs::PermissionsExt;
use std::path::PathBuf;
use std::sync::Mutex;

static SERIAL: Mutex<()> = Mutex::new(());

extern "C" {
    static environ: *const *const libc::c_char;
}

/// a copy of this test binary with MODE in a fresh directory; run with a filter that matches no test, it exits 0 at once
fn copy(name: &str, mode: u32) -> PathBuf {
    let d = std::env::temp_dir().join(format!("cap-exec-{}-{name}", std::process::id()));
    let _ = std::fs::remove_dir_all(&d);
    std::fs::create_dir_all(&d).unwrap();
    let p = d.join("prog");
    std::fs::copy(std::env::current_exe().unwrap(), &p).unwrap();
    std::fs::set_permissions(&p, std::fs::Permissions::from_mode(mode)).unwrap();
    p
}

fn argv(p: &CString) -> [*const libc::c_char; 4] {
    static A1: &[u8] = b"--exact\0";
    static A2: &[u8] = b"no_test_has_this_name_832\0";
    [p.as_ptr(), A1.as_ptr().cast(), A2.as_ptr().cast(), std::ptr::null()]
}

/// posix_spawn: Ok(exit status) or Err(errno)
fn spawn(path: &std::path::Path) -> Result<i32, i32> {
    let p = CString::new(path.to_str().unwrap()).unwrap();
    let av = argv(&p);
    let mut pid: libc::pid_t = 0;
    // the program's own output ("running 0 tests") must not split this test's result line, which ci.py and mac_oracle.sh read
    let null = CString::new("/dev/null").unwrap();
    let mut fa: libc::posix_spawn_file_actions_t = unsafe { std::mem::zeroed() };
    unsafe {
        assert_eq!(libc::posix_spawn_file_actions_init(&mut fa), 0);
        assert_eq!(libc::posix_spawn_file_actions_addopen(&mut fa, 1, null.as_ptr(), libc::O_WRONLY, 0), 0);
    }
    let r = unsafe { libc::posix_spawn(&mut pid, p.as_ptr(), &fa, std::ptr::null(), av.as_ptr() as _, environ as _) };
    unsafe { libc::posix_spawn_file_actions_destroy(&mut fa) };
    if r != 0 {
        return Err(r);
    }
    let mut st = 0;
    assert_eq!(unsafe { libc::waitpid(pid, &mut st, 0) }, pid);
    Ok(if libc::WIFEXITED(st) { libc::WEXITSTATUS(st) } else { 128 + libc::WTERMSIG(st) })
}

/// execve in a forked child: Ok(exit status of the program) or Err(errno of execve), sent back by the child's exit status 200 + errno
fn exec(path: &std::path::Path) -> Result<i32, i32> {
    let p = CString::new(path.to_str().unwrap()).unwrap();
    let av = argv(&p);
    let null = CString::new("/dev/null").unwrap();
    let pid = unsafe { libc::fork() };
    assert!(pid >= 0);
    if pid == 0 {
        unsafe {
            let fd = libc::open(null.as_ptr(), libc::O_WRONLY);
            libc::dup2(fd, 1);
            libc::execve(p.as_ptr(), av.as_ptr(), environ);
            libc::_exit(200 + *libc::__error());
        }
    }
    let mut st = 0;
    assert_eq!(unsafe { libc::waitpid(pid, &mut st, 0) }, pid);
    let c = if libc::WIFEXITED(st) { libc::WEXITSTATUS(st) } else { 128 + libc::WTERMSIG(st) };
    if c >= 200 { Err(c - 200) } else { Ok(c) }
}

#[test]
fn posix_spawn_by_mode() {
    let _g = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    let x = copy("spawn-755", 0o755);
    let r = copy("spawn-644", 0o644);
    let missing = r.with_file_name("missing");
    assert_eq!(
        (spawn(&x), spawn(&r), spawn(&missing)),
        (Ok(0), Err(libc::EACCES), Err(libc::ENOENT)),
        "posix_spawn of a 0755 copy, a 0644 copy, a missing path"
    );
}

#[test]
fn execve_by_mode() {
    let _g = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    let x = copy("exec-755", 0o755);
    let r = copy("exec-644", 0o644);
    let missing = r.with_file_name("missing");
    assert_eq!(
        (exec(&x), exec(&r), exec(&missing)),
        (Ok(0), Err(libc::EACCES), Err(libc::ENOENT)),
        "execve of a 0755 copy, a 0644 copy, a missing path"
    );
}
