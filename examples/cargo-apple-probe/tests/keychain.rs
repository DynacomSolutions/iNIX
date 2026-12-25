//! 10.INIX-753: the keychain of a CI job's macOS session, as a consumer's keyring (apple-native-keyring-store: the legacy SecKeychain calls) and
//! its `security` set-up use it. Under dxrun, darwin-run's session (scripts/darwinuser/session.sh) runs Apple's securityd; the outcomes are the
//! Mac runner's (Mac oracle scripts/darwinuser/oracle753.sh): its job session has no window server, so a locked keychain answers
//! "User interaction is not allowed" (-25308) instead of asking. macOS only: the iOS simulator has no securityd of this kind.
#![cfg(target_os = "macos")]
use std::ffi::{c_char, c_void};
use std::process::Command;

type OSStatus = i32;
type SecKeychainRef = *const c_void;
const NOT_FOUND: OSStatus = -25300; // errSecItemNotFound
const DUPLICATE: OSStatus = -25299; // errSecDuplicateItem
const BAD_PASSWORD: OSStatus = -25293; // errSecAuthFailed
const UNLOCKED: u32 = 1; // kSecUnlockStateStatus
const READABLE: u32 = 2; // kSecReadPermStatus
const USER: i32 = 0; // kSecPreferencesDomainUser

#[link(name = "Security", kind = "framework")]
extern "C" {
    fn SecKeychainCreate(path: *const c_char, len: u32, pw: *const c_void, prompt: u8, access: *const c_void, kc: *mut SecKeychainRef) -> OSStatus;
    fn SecKeychainDelete(kc: SecKeychainRef) -> OSStatus;
    fn SecKeychainLock(kc: SecKeychainRef) -> OSStatus;
    fn SecKeychainUnlock(kc: SecKeychainRef, len: u32, pw: *const c_void, use_pw: u8) -> OSStatus;
    fn SecKeychainGetStatus(kc: SecKeychainRef, status: *mut u32) -> OSStatus;
    fn SecKeychainGetPath(kc: SecKeychainRef, len: *mut u32, path: *mut c_char) -> OSStatus;
    fn SecKeychainCopyDomainDefault(domain: i32, kc: *mut SecKeychainRef) -> OSStatus;
    fn SecKeychainSetUserInteractionAllowed(allowed: u8) -> OSStatus;
    fn SecKeychainAddGenericPassword(kc: SecKeychainRef, sl: u32, s: *const c_char, al: u32, a: *const c_char, pl: u32, p: *const c_void, item: *mut *const c_void) -> OSStatus;
    fn SecKeychainFindGenericPassword(kc: SecKeychainRef, sl: u32, s: *const c_char, al: u32, a: *const c_char, pl: *mut u32, p: *mut *mut c_void, item: *mut *const c_void) -> OSStatus;
    fn SecKeychainItemFreeContent(attrs: *const c_void, data: *mut c_void) -> OSStatus;
}
#[link(name = "CoreFoundation", kind = "framework")]
extern "C" {
    fn CFRelease(cf: *const c_void);
}

fn status(kc: SecKeychainRef) -> u32 {
    let mut s = 0;
    assert_eq!(unsafe { SecKeychainGetStatus(kc, &mut s) }, 0);
    s
}

fn path(kc: SecKeychainRef) -> String {
    let mut buf = [0 as c_char; 1024];
    let mut n = buf.len() as u32;
    assert_eq!(unsafe { SecKeychainGetPath(kc, &mut n, buf.as_mut_ptr()) }, 0);
    String::from_utf8(buf[..n as usize].iter().map(|&c| c as u8).collect()).unwrap()
}

/// (status, password) of service inix753, account probe, in kc
fn find(kc: SecKeychainRef) -> (OSStatus, Option<String>) {
    let (mut n, mut p) = (0u32, std::ptr::null_mut());
    let s = unsafe { SecKeychainFindGenericPassword(kc, 7, c"inix753".as_ptr(), 5, c"probe".as_ptr(), &mut n, &mut p, std::ptr::null_mut()) };
    if s != 0 {
        return (s, None);
    }
    let v = unsafe { std::slice::from_raw_parts(p as *const u8, n as usize) }.to_vec();
    unsafe { SecKeychainItemFreeContent(std::ptr::null(), p) };
    (s, Some(String::from_utf8(v).unwrap()))
}

fn add(kc: SecKeychainRef, pw: &str) -> OSStatus {
    unsafe { SecKeychainAddGenericPassword(kc, 7, c"inix753".as_ptr(), 5, c"probe".as_ptr(), pw.len() as u32, pw.as_ptr().cast(), std::ptr::null_mut()) }
}

/// The job's user has a default keychain, ~/Library/Keychains/login.keychain-db, as the Mac runner's has (dxrun before 10.INIX-753: -25307,
/// no default keychain).
#[test]
fn keychain_user_has_a_login_keychain() {
    let mut kc = std::ptr::null();
    assert_eq!(unsafe { SecKeychainCopyDomainDefault(USER, &mut kc) }, 0, "no default keychain");
    let p = path(kc);
    assert!(p.ends_with("/Library/Keychains/login.keychain-db"), "default keychain {p}");
    assert_ne!(status(kc) & READABLE, 0);
    unsafe { CFRelease(kc) };
}

/// A keychain of its own through its life: create, add, find, lock, refused while locked, wrong and right unlock,
/// delete (dxrun before 10.INIX-753: create -50).
#[test]
fn keychain_lifecycle_of_a_new_keychain() {
    let d = std::env::temp_dir().join(format!("cargo-apple-probe-keychain-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&d);
    std::fs::create_dir_all(&d).unwrap();
    let f = d.join("probe.keychain-db");
    let c = std::ffi::CString::new(f.to_str().unwrap()).unwrap();
    unsafe { SecKeychainSetUserInteractionAllowed(0) };
    let mut kc = std::ptr::null();
    eprintln!("keychain: create");
    assert_eq!(unsafe { SecKeychainCreate(c.as_ptr(), 4, c"pw53".as_ptr().cast(), 0, std::ptr::null(), &mut kc) }, 0, "create");
    assert!(f.is_file(), "no keychain file at {f:?}");
    assert_ne!(status(kc) & UNLOCKED, 0, "a new keychain is unlocked");
    assert_eq!(find(kc).0, NOT_FOUND);
    assert_eq!(add(kc, "secret"), 0);
    assert_eq!(add(kc, "secret"), DUPLICATE);
    assert_eq!(find(kc), (0, Some("secret".into())));
    eprintln!("keychain: lock");
    assert_eq!(unsafe { SecKeychainLock(kc) }, 0);
    assert_eq!(status(kc) & UNLOCKED, 0);
    eprintln!("keychain: find while locked");
    // a find on a locked keychain made with user interaction already off: -25293 on the Mac (oracle runs 43574161254, 43574544433), after the
    // first lock and after a later one; a process that turns interaction off only later gets -25308 (oracle753.sh's C probe, kc753 life)
    assert_eq!(find(kc).0, BAD_PASSWORD, "locked since its creation");
    assert_eq!(unsafe { SecKeychainUnlock(kc, 3, c"bad".as_ptr().cast(), 1) }, BAD_PASSWORD);
    assert_eq!(status(kc) & UNLOCKED, 0);
    assert_eq!(unsafe { SecKeychainUnlock(kc, 4, c"pw53".as_ptr().cast(), 1) }, 0);
    assert_eq!(find(kc), (0, Some("secret".into())));
    assert_eq!(unsafe { SecKeychainLock(kc) }, 0);
    assert_eq!(find(kc).0, BAD_PASSWORD, "locked again after an unlock");
    assert_eq!(unsafe { SecKeychainUnlock(kc, 4, c"pw53".as_ptr().cast(), 1) }, 0);
    eprintln!("keychain: delete");
    assert_eq!(unsafe { SecKeychainDelete(kc) }, 0);
    assert!(!f.exists(), "keychain file left after delete");
    unsafe { CFRelease(kc) };
    let _ = std::fs::remove_dir_all(&d);
}

/// /usr/bin/security, as consumer CI scripts call it: the user's default keychain, and an absent item (exit 44, as on the Mac).
#[test]
fn keychain_security_tool() {
    let o = Command::new("/usr/bin/security").args(["default-keychain", "-d", "user"]).output().unwrap();
    assert_eq!(o.status.code(), Some(0), "{}", String::from_utf8_lossy(&o.stderr));
    assert!(String::from_utf8_lossy(&o.stdout).contains("login.keychain-db"), "{}", String::from_utf8_lossy(&o.stdout));
    let o = Command::new("/usr/bin/security").args(["find-generic-password", "-s", "inix753-absent"]).output().unwrap();
    assert_eq!(o.status.code(), Some(44), "{}", String::from_utf8_lossy(&o.stderr));
}
