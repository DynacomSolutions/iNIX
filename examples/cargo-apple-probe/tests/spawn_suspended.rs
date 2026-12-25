//! 10.INIX-750: POSIX_SPAWN_START_SUSPENDED and proc_pidinfo(PROC_PIDREGIONPATHINFO), as a consumer's darwin-component-launcher uses them: the
//! child is mapped and stopped when posix_spawn returns, its executable region names the same file (device and inode), and SIGCONT starts it.
//! dxrun ran such a child at once and answered PROC_PIDREGIONPATHINFO with EINVAL.
use std::ffi::CString;
use std::os::unix::fs::MetadataExt;

const POSIX_SPAWN_START_SUSPENDED: libc::c_short = 0x0080;
const PROC_PIDREGIONPATHINFO: libc::c_int = 8;
const REGION_SIZE: usize = 1272; // struct proc_regionwithpathinfo
const VM_PROT_EXECUTE: u32 = 4;

extern "C" {
    static environ: *const *const libc::c_char; // as the launcher: the child gets this environment
    fn proc_pidinfo(pid: libc::c_int, flavor: libc::c_int, arg: u64, buffer: *mut libc::c_void, size: libc::c_int) -> libc::c_int;
}

fn u32_at(b: &[u8], o: usize) -> u32 {
    u32::from_ne_bytes(b[o..o + 4].try_into().unwrap())
}
fn u64_at(b: &[u8], o: usize) -> u64 {
    u64::from_ne_bytes(b[o..o + 8].try_into().unwrap())
}

/// (address, size, protection, vst_dev, vst_ino, path) of the region at or above ADDR
fn region(pid: libc::pid_t, addr: u64) -> Option<(u64, u64, u32, u32, u64, String)> {
    let mut b = vec![0u8; REGION_SIZE];
    let n = unsafe { proc_pidinfo(pid, PROC_PIDREGIONPATHINFO, addr, b.as_mut_ptr().cast(), REGION_SIZE as libc::c_int) };
    if n != REGION_SIZE as libc::c_int {
        return None;
    }
    let path = &b[96 + 152..];
    let path = String::from_utf8_lossy(&path[..path.iter().position(|&c| c == 0).unwrap_or(path.len())]).into_owned();
    Some((u64_at(&b, 80), u64_at(&b, 88), u32_at(&b, 0), u32_at(&b, 96), u64_at(&b, 96 + 8), path))
}

#[test]
fn start_suspended_child_maps_its_image_and_waits_for_sigcont() {
    let exe = std::env::current_exe().unwrap();
    let meta = std::fs::metadata(&exe).unwrap();
    let path = CString::new(exe.to_str().unwrap()).unwrap();
    let list = CString::new("--list").unwrap();
    let argv = [path.as_ptr(), list.as_ptr(), std::ptr::null()];
    let mut fds = [0; 2];
    assert_eq!(unsafe { libc::pipe(fds.as_mut_ptr()) }, 0);
    let mut pid: libc::pid_t = 0;
    unsafe {
        let mut fa: libc::posix_spawn_file_actions_t = std::mem::zeroed();
        let mut at: libc::posix_spawnattr_t = std::mem::zeroed();
        assert_eq!(libc::posix_spawn_file_actions_init(&mut fa), 0);
        assert_eq!(libc::posix_spawn_file_actions_adddup2(&mut fa, fds[1], 1), 0);
        assert_eq!(libc::posix_spawn_file_actions_addclose(&mut fa, fds[0]), 0);
        assert_eq!(libc::posix_spawnattr_init(&mut at), 0);
        assert_eq!(libc::posix_spawnattr_setflags(&mut at, POSIX_SPAWN_START_SUSPENDED), 0);
        let r = libc::posix_spawn(&mut pid, path.as_ptr(), &fa, &at, argv.as_ptr() as _, environ as _);
        libc::posix_spawn_file_actions_destroy(&mut fa);
        libc::posix_spawnattr_destroy(&mut at);
        assert_eq!(r, 0, "posix_spawn");
        libc::close(fds[1]);
    }

    // walk the regions as the launcher does: one is executable and maps this file
    let mut found = None;
    let mut addr = 0u64;
    for _ in 0..100_000 {
        let Some(r) = region(pid, addr) else { break };
        if r.2 & VM_PROT_EXECUTE != 0 && r.4 == meta.ino() {
            found = Some(r);
            break;
        }
        if r.1 == 0 || r.0 + r.1 <= addr {
            break;
        }
        addr = r.0 + r.1;
    }
    let found = found.unwrap_or_else(|| {
        unsafe { libc::kill(pid, libc::SIGKILL) };
        panic!("no executable region of {} (inode {}) in the suspended child", exe.display(), meta.ino())
    });
    assert_eq!(found.3, meta.dev() as u32, "vst_dev");
    assert_eq!(std::fs::canonicalize(&found.5).unwrap(), std::fs::canonicalize(&exe).unwrap(), "region path {}", found.5);

    // still suspended: no output, not exited
    std::thread::sleep(std::time::Duration::from_millis(500));
    let mut st = 0;
    assert_eq!(unsafe { libc::waitpid(pid, &mut st, libc::WNOHANG) }, 0, "the child ran before SIGCONT");
    let mut pfd = libc::pollfd { fd: fds[0], events: libc::POLLIN, revents: 0 };
    assert_eq!(unsafe { libc::poll(&mut pfd, 1, 0) }, 0, "the child wrote before SIGCONT");

    assert_eq!(unsafe { libc::kill(pid, libc::SIGCONT) }, 0);
    let mut out = Vec::new();
    let mut buf = [0u8; 4096];
    loop {
        let n = unsafe { libc::read(fds[0], buf.as_mut_ptr().cast(), buf.len()) };
        if n <= 0 {
            break;
        }
        out.extend_from_slice(&buf[..n as usize]);
    }
    unsafe { libc::close(fds[0]) };
    assert_eq!(unsafe { libc::waitpid(pid, &mut st, 0) }, pid);
    assert!(libc::WIFEXITED(st) && libc::WEXITSTATUS(st) == 0, "wait status {st:#x}");
    let out = String::from_utf8_lossy(&out);
    assert!(out.contains("start_suspended_child_maps_its_image_and_waits_for_sigcont: test"), "child output: {out}");
}

/// 10.INIX-750: the sealed system volume is root:wheel, as on a Mac; a consumer's launcher runs a script only through an interpreter root owns.
#[test]
fn system_shell_is_root_owned() {
    let m = std::fs::metadata("/bin/sh").unwrap();
    assert_eq!((m.uid(), m.gid()), (0, 0), "/bin/sh owner");
    assert_eq!(m.mode() & 0o022, 0, "/bin/sh is not writable by group or others");
    // stat, lstat and fstat of the same file agree (a program may compare them)
    let l = std::fs::symlink_metadata("/bin/sh").unwrap();
    let f = std::fs::File::open("/bin/sh").unwrap().metadata().unwrap();
    for (what, x) in [("lstat", &l), ("fstat", &f)] {
        assert_eq!((x.uid(), x.gid(), x.ino(), x.dev(), x.mode()), (m.uid(), m.gid(), m.ino(), m.dev(), m.mode()), "{what} of /bin/sh");
    }
}
