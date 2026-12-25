//! 10.INIX-855: file IDs. The root volume's format capabilities carry VOL_CAP_FMT_PATH_FROM_ID (a path can be found from a file ID), and
//! Foundation's NSURL gives _NSURLFileIDKey (the inode) for a file. dxrun left the bit out, so CoreFoundation gave no file ID for any file,
//! -[FSNode initWithURL:flags:error:] failed with -10813, LaunchServices recorded no SDK version for any app and SpringBoard ran every app
//! in classic mode (375x667 on a 402x874 iPhone, 14.INIX-809 run 58).
#![cfg(target_vendor = "apple")]
use objc2::rc::Retained;
use objc2::runtime::{AnyClass, AnyObject};
use objc2::msg_send;
use objc2_foundation::NSString;
use std::ffi::CString;
use std::os::unix::fs::MetadataExt;

#[repr(C)]
struct AttrList {
    bitmapcount: u16,
    reserved: u16,
    commonattr: u32,
    volattr: u32,
    dirattr: u32,
    fileattr: u32,
    forkattr: u32,
}
extern "C" {
    fn getattrlist(path: *const libc::c_char, al: *mut AttrList, buf: *mut libc::c_void, size: libc::size_t, options: u32) -> libc::c_int;
}
const ATTR_BIT_MAP_COUNT: u16 = 5;
const ATTR_VOL_INFO: u32 = 0x8000_0000;
const ATTR_VOL_CAPABILITIES: u32 = 0x0002_0000;
const VOL_CAP_FMT_PATH_FROM_ID: u32 = 0x0000_4000;

/// (capabilities, valid) words of the format group of the volume that holds `path`
fn format_capabilities(path: &str) -> (u32, u32) {
    let mut al = AttrList { bitmapcount: ATTR_BIT_MAP_COUNT, reserved: 0, commonattr: 0, volattr: ATTR_VOL_INFO | ATTR_VOL_CAPABILITIES, dirattr: 0, fileattr: 0, forkattr: 0 };
    let mut buf = [0u32; 16];
    let p = CString::new(path).unwrap();
    let r = unsafe { getattrlist(p.as_ptr(), &mut al, buf.as_mut_ptr().cast(), std::mem::size_of_val(&buf), 0) };
    assert_eq!(r, 0, "getattrlist({path}): {}", std::io::Error::last_os_error());
    assert_eq!(buf[0] as usize, 4 + 32, "attribute buffer length"); // u32 length, then vol_capabilities_attr_t (4 + 4 words)
    (buf[1], buf[5])
}

#[test]
fn volume_reports_path_from_id() {
    let (caps, valid) = format_capabilities("/");
    assert_ne!(valid & VOL_CAP_FMT_PATH_FROM_ID, 0, "valid 0x{valid:x}");
    assert_ne!(caps & VOL_CAP_FMT_PATH_FROM_ID, 0, "capabilities 0x{caps:x}");
}

#[test]
fn nsurl_file_id_is_the_inode() {
    let exe = std::env::current_exe().unwrap();
    let ino = std::fs::metadata(&exe).unwrap().ino();
    let cls = AnyClass::get(c"NSURL").expect("NSURL");
    let path = NSString::from_str(exe.to_str().unwrap());
    let key = NSString::from_str("_NSURLFileIDKey");
    let id: Option<i64> = unsafe {
        let url: Option<Retained<AnyObject>> = msg_send![cls, fileURLWithPath: &*path];
        let url = url.expect("fileURLWithPath");
        let mut v: *mut AnyObject = std::ptr::null_mut();
        let ok: bool = msg_send![&*url, getResourceValue: &mut v, forKey: &*key, error: std::ptr::null_mut::<*mut AnyObject>()];
        assert!(ok, "getResourceValue failed");
        if v.is_null() { None } else { Some(msg_send![&*v, longLongValue]) }
    };
    assert_eq!(id, Some(ino as i64), "_NSURLFileIDKey of {}", exe.display());
}

// 10.INIX-856: the parent ID of a file is its directory's file ID, and fsgetpath finds the directory from it. dxrun reported 2 for the
// parent of every file (ATTR_CMN_PARENTID and ATTR_CMN_PAROBJID), and with VOL_CAP_FMT_PATH_FROM_ID set (10.INIX-855) lsd asked fsgetpath
// for object 2 thousands of times, ENOENT each time (14.INIX-809 run 58).
extern "C" {
    fn fsgetpath(buf: *mut libc::c_char, size: libc::size_t, fsid: *mut libc::fsid_t, obj_id: u64) -> libc::ssize_t;
}
const ATTR_CMN_PAROBJID: u32 = 0x0000_0080;
const ATTR_CMN_PARENTID: u32 = 0x0400_0000;

/// (ATTR_CMN_PAROBJID as a u64, ATTR_CMN_PARENTID) of `path`
fn parent_ids(path: &str) -> (u64, u64) {
    let mut al = AttrList { bitmapcount: ATTR_BIT_MAP_COUNT, reserved: 0, commonattr: ATTR_CMN_PAROBJID | ATTR_CMN_PARENTID, volattr: 0, dirattr: 0, fileattr: 0, forkattr: 0 };
    let mut buf = [0u32; 16];
    let p = CString::new(path).unwrap();
    let r = unsafe { getattrlist(p.as_ptr(), &mut al, buf.as_mut_ptr().cast(), std::mem::size_of_val(&buf), 0) };
    assert_eq!(r, 0, "getattrlist({path}): {}", std::io::Error::last_os_error());
    assert_eq!(buf[0], 4 + 8 + 8, "attribute buffer length"); // u32 length, fsobj_id_t (objno, generation), u64 parent ID
    (buf[1] as u64, buf[3] as u64 | (buf[4] as u64) << 32)
}

#[test]
fn parent_id_is_the_directory_and_resolves() {
    let exe = std::env::current_exe().unwrap().canonicalize().unwrap();
    let dir = exe.parent().unwrap();
    let dir_ino = std::fs::metadata(dir).unwrap().ino();
    let (parobj, parent) = parent_ids(exe.to_str().unwrap());
    assert_eq!(parent, dir_ino, "ATTR_CMN_PARENTID of {}", exe.display());
    assert_eq!(parobj, dir_ino & 0xffff_ffff, "ATTR_CMN_PAROBJID of {}", exe.display());
    let mut sfs: libc::statfs = unsafe { std::mem::zeroed() };
    let d = CString::new(dir.to_str().unwrap()).unwrap();
    assert_eq!(unsafe { libc::statfs(d.as_ptr(), &mut sfs) }, 0, "statfs: {}", std::io::Error::last_os_error());
    let mut buf = [0 as libc::c_char; 1024];
    let n = unsafe { fsgetpath(buf.as_mut_ptr(), buf.len(), &mut sfs.f_fsid, parent) };
    assert!(n > 0, "fsgetpath of parent ID {parent}: {}", std::io::Error::last_os_error());
    let got = unsafe { std::ffi::CStr::from_ptr(buf.as_ptr()) }.to_str().unwrap().to_owned();
    assert_eq!(got, dir.to_str().unwrap(), "fsgetpath of parent ID {parent}");
}
