//! 10.INIX-863: fsgetpath(2) gives the path of a file from its volume and inode. dxrun kept one path per slot of a 4096-slot table, so a
//! file opened later whose inode fell in the same slot made fsgetpath of the first file fail with ENOENT. The host dyld looks up the
//! simulator's shared cache that way at exit and crashed in strlen(NULL) (main consumer setup run 44160162862).
#![cfg(target_vendor = "apple")]
use std::collections::HashMap;
use std::ffi::{CStr, CString};
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};

extern "C" {
    fn fsgetpath(buf: *mut libc::c_char, size: libc::size_t, fsid: *const libc::fsid_t, objid: u64) -> libc::ssize_t;
}

fn fsid_of(path: &Path) -> libc::fsid_t {
    let p = CString::new(path.as_os_str().as_encoded_bytes()).unwrap();
    let mut sf: libc::statfs = unsafe { std::mem::zeroed() };
    assert_eq!(unsafe { libc::statfs(p.as_ptr(), &mut sf) }, 0, "statfs: {}", std::io::Error::last_os_error());
    sf.f_fsid
}

fn path_from_id(fsid: &libc::fsid_t, ino: u64) -> Result<PathBuf, std::io::Error> {
    let mut buf = [0 as libc::c_char; 1024];
    let n = unsafe { fsgetpath(buf.as_mut_ptr(), buf.len(), fsid, ino) };
    if n < 0 { return Err(std::io::Error::last_os_error()); }
    Ok(PathBuf::from(unsafe { CStr::from_ptr(buf.as_ptr()) }.to_str().unwrap()))
}

/// Opens new files until two inodes are equal modulo 4096 (at most 4097 files), then both must still give their paths.
#[test]
fn fsgetpath_of_two_files_whose_inodes_are_equal_modulo_4096() {
    let dir = std::env::temp_dir().join(format!("fsgetpath-863-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let dir = dir.canonicalize().unwrap();
    let fsid = fsid_of(&dir);
    let mut seen: HashMap<u64, (u64, PathBuf)> = HashMap::new();
    let mut made = Vec::new();
    let mut pair = None;
    for i in 0..=4096 {
        let p = dir.join(format!("f{i}"));
        made.push(p.clone());
        let f = std::fs::File::create(&p).unwrap();
        let ino = f.metadata().unwrap().ino();
        drop(f);
        let _reopen = std::fs::File::open(&p).unwrap();
        if let Some((first, fp)) = seen.get(&(ino & 4095)) { pair = Some(((*first, fp.clone()), (ino, p))); break; }
        seen.insert(ino & 4095, (ino, p));
    }
    let ((ino1, p1), (ino2, p2)) = pair.expect("two inodes equal modulo 4096 in 4097 files");
    let r1 = path_from_id(&fsid, ino1);
    let r2 = path_from_id(&fsid, ino2);
    for p in &made { let _ = std::fs::remove_file(p); }
    let _ = std::fs::remove_dir(&dir);
    assert_eq!(r1.as_ref().map_err(|e| e.raw_os_error()), Ok(&p1), "fsgetpath of the first file (inode {ino1})");
    assert_eq!(r2.as_ref().map_err(|e| e.raw_os_error()), Ok(&p2), "fsgetpath of the second file (inode {ino2})");
}
