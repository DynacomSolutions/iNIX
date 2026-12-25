//! 10.INIX-786: renamex_np flags. RENAME_SWAP exchanges two names (consumer secure-fs publishes a cloned tree so), RENAME_EXCL never replaces
//! an existing target. dxrun dropped both flags: a swap replaced the target (ENOTEMPTY for a directory) and an exclusive rename replaced it.
use std::ffi::CString;
use std::path::{Path, PathBuf};

fn dir(name: &str) -> PathBuf {
    let d = std::env::temp_dir().join(format!("cap-rename-{name}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&d);
    std::fs::create_dir_all(&d).unwrap();
    d
}

/// renamex_np(from, to, flags): 0, or the errno
fn renamex(from: &Path, to: &Path, flags: libc::c_uint) -> i32 {
    let (f, t) = (CString::new(from.to_str().unwrap()).unwrap(), CString::new(to.to_str().unwrap()).unwrap());
    if unsafe { libc::renamex_np(f.as_ptr(), t.as_ptr(), flags) } == 0 { 0 } else { std::io::Error::last_os_error().raw_os_error().unwrap() }
}

fn read(p: &Path) -> String {
    std::fs::read_to_string(p).unwrap()
}

#[test]
fn rename_excl_never_replaces() {
    let d = dir("excl");
    let (a, b, c) = (d.join("a"), d.join("b"), d.join("c"));
    std::fs::write(&a, "a").unwrap();
    std::fs::write(&b, "b").unwrap();
    assert_eq!(renamex(&a, &b, libc::RENAME_EXCL), libc::EEXIST);
    assert_eq!((read(&a), read(&b)), ("a".into(), "b".into()));
    assert_eq!(renamex(&a, &c, libc::RENAME_EXCL), 0);
    assert!(!a.exists());
    assert_eq!(read(&c), "a");
    std::fs::remove_dir_all(&d).unwrap();
}

#[test]
fn rename_swap_exchanges_files_and_full_directories() {
    let d = dir("swap");
    let (a, b) = (d.join("a"), d.join("b"));
    std::fs::write(&a, "a").unwrap();
    std::fs::write(&b, "b").unwrap();
    assert_eq!(renamex(&a, &b, libc::RENAME_SWAP), 0);
    assert_eq!((read(&a), read(&b)), ("b".into(), "a".into()));
    let (x, y) = (d.join("x"), d.join("y"));
    std::fs::create_dir(&x).unwrap();
    std::fs::create_dir(&y).unwrap();
    std::fs::write(x.join("in-x"), "x").unwrap();
    std::fs::write(y.join("in-y"), "y").unwrap();
    assert_eq!(renamex(&x, &y, libc::RENAME_SWAP), 0);
    assert_eq!((read(&x.join("in-y")), read(&y.join("in-x"))), ("y".into(), "x".into()));
    std::fs::remove_dir_all(&d).unwrap();
}

#[test]
fn rename_errors_as_xnu() {
    let d = dir("errors");
    let (a, b, missing) = (d.join("a"), d.join("b"), d.join("missing"));
    std::fs::write(&a, "a").unwrap();
    std::fs::write(&b, "b").unwrap();
    assert_eq!(renamex(&a, &missing, libc::RENAME_SWAP), libc::ENOENT, "swap with a missing target");
    assert_eq!(renamex(&a, &b, libc::RENAME_SWAP | libc::RENAME_EXCL), libc::EINVAL, "swap and excl");
    assert_eq!(renamex(&a, &b, 0x8), libc::EINVAL, "a flag xnu does not know");
    let (x, y) = (d.join("x"), d.join("y"));
    std::fs::create_dir(&x).unwrap();
    std::fs::create_dir(&y).unwrap();
    std::fs::write(y.join("f"), "f").unwrap();
    assert_eq!(renamex(&x, &y, 0), libc::ENOTEMPTY, "a plain rename onto a directory that is not empty");
    assert_eq!(renamex(&a, Path::new("/dev/cap-rename-xdev"), libc::RENAME_EXCL), libc::EXDEV, "to another file system");
    assert_eq!((read(&a), read(&b)), ("a".into(), "b".into()));
    std::fs::remove_dir_all(&d).unwrap();
}

/// 10.INIX-786: symlinkat (BSD 474) was ENOSYS (78) under dxrun; consumer secure-fs copies a symbolic link with it.
#[test]
fn symlinkat_relative_to_a_directory_fd() {
    use std::os::fd::AsRawFd;
    let d = dir("symlinkat");
    let fd = std::fs::File::open(&d).unwrap();
    let (t, l) = (CString::new("../target-as-given").unwrap(), CString::new("link").unwrap());
    assert_eq!(unsafe { libc::symlinkat(t.as_ptr(), fd.as_raw_fd(), l.as_ptr()) }, 0, "symlinkat: {}", std::io::Error::last_os_error());
    assert_eq!(std::fs::read_link(d.join("link")).unwrap(), Path::new("../target-as-given"));
    assert_eq!(unsafe { libc::symlinkat(t.as_ptr(), fd.as_raw_fd(), l.as_ptr()) }, -1);
    assert_eq!(std::io::Error::last_os_error().raw_os_error(), Some(libc::EEXIST));
    std::fs::remove_dir_all(&d).unwrap();
}
