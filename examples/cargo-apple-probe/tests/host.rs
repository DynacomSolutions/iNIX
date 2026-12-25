//! 10.INIX-758: the host identity and process arguments that a consumer's platform-macos tests read: the IOPlatformExpertDevice entry
//! of the IOKit registry with its IOPlatformUUID (a consumer's licence hardware ID), gethostuuid, and sysctl KERN_PROCARGS2 of this
//! process and of a child. macOS only. The expected answers are those of the Mac (scripts/darwinuser/oracle758.sh, runs 43564273866 and
//! 43564515078). Under dxrun of main all but the EINVAL test failed: no platform expert, gethostuuid 0x5a bytes, argc 0 for
//! this process and EINVAL for any other.
#![cfg(target_os = "macos")]
use core_foundation::base::{CFAllocatorRef, CFType, CFTypeRef, TCFType};
use core_foundation::data::CFData;
use core_foundation::dictionary::{CFDictionary, CFDictionaryRef, CFMutableDictionaryRef};
use core_foundation::string::{CFString, CFStringRef};
use std::ffi::{c_char, CStr, CString};
use std::io::{BufRead, BufReader};
use std::os::unix::process::CommandExt;
use std::process::{Child, Command, Stdio};

const CHILD: &str = env!("CARGO_BIN_EXE_probe-child");

#[link(name = "IOKit", kind = "framework")]
extern "C" {
    fn IOServiceMatching(name: *const c_char) -> CFMutableDictionaryRef;
    fn IOServiceGetMatchingService(main: u32, matching: CFDictionaryRef) -> u32;
    fn IORegistryEntryCreateCFProperty(entry: u32, key: CFStringRef, alloc: CFAllocatorRef, options: u32) -> CFTypeRef;
    fn IORegistryEntryCreateCFProperties(entry: u32, props: *mut CFMutableDictionaryRef, alloc: CFAllocatorRef, options: u32) -> i32;
    fn IORegistryEntryGetParentEntry(entry: u32, plane: *const c_char, parent: *mut u32) -> i32;
    fn IORegistryEntryGetName(entry: u32, name: *mut c_char) -> i32;
    fn IOObjectConformsTo(object: u32, class: *const c_char) -> u32;
    fn IOObjectRelease(object: u32) -> i32;
}
extern "C" {
    fn gethostuuid(id: *mut u8, wait: *const libc::timespec) -> i32;
}

/// The IOPlatformExpertDevice service, as a consumer's hardware_id looks it up (kIOMainPortDefault is MACH_PORT_NULL).
fn platform_expert() -> u32 {
    let name = CString::new("IOPlatformExpertDevice").unwrap();
    let s = unsafe { IOServiceGetMatchingService(0, IOServiceMatching(name.as_ptr()) as CFDictionaryRef) };
    assert_ne!(s, 0, "no IOPlatformExpertDevice in the IOKit registry");
    s
}

fn property(entry: u32, key: &str) -> Option<CFType> {
    let k = CFString::new(key);
    let v = unsafe { IORegistryEntryCreateCFProperty(entry, k.as_concrete_TypeRef(), std::ptr::null(), 0) };
    (!v.is_null()).then(|| unsafe { CFType::wrap_under_create_rule(v) })
}

fn platform_uuid() -> String {
    let s = platform_expert();
    let v = property(s, "IOPlatformUUID").expect("IOPlatformUUID");
    unsafe { IOObjectRelease(s) };
    v.downcast::<CFString>().expect("IOPlatformUUID is a string").to_string()
}

#[test]
fn host_platform_uuid_from_iokit() {
    let u = platform_uuid();
    assert_eq!(u.len(), 36, "{u}");
    for (i, c) in u.chars().enumerate() {
        if [8, 13, 18, 23].contains(&i) {
            assert_eq!(c, '-', "{u}");
        } else {
            assert!(c.is_ascii_digit() || ('A'..='F').contains(&c), "upper-case hex expected: {u}");
        }
    }
    assert_eq!(u, platform_uuid(), "the same on every read");
}

#[test]
fn host_gethostuuid_is_the_platform_uuid() {
    let mut id = [0u8; 16];
    let wait = libc::timespec { tv_sec: 0, tv_nsec: 0 };
    assert_eq!(unsafe { gethostuuid(id.as_mut_ptr(), &wait) }, 0);
    let hex: String = id.iter().map(|b| format!("{b:02X}")).collect();
    assert_eq!(hex, platform_uuid().replace('-', ""));
}

#[test]
fn host_platform_expert_entry() {
    let s = platform_expert();
    let ioservice = CString::new("IOService").unwrap();
    let class = CString::new("IOPlatformExpertDevice").unwrap();
    assert_eq!(unsafe { IOObjectConformsTo(s, class.as_ptr()) }, 1);
    assert_eq!(unsafe { IOObjectConformsTo(s, ioservice.as_ptr()) }, 1);
    let mut parent = 0u32;
    assert_eq!(unsafe { IORegistryEntryGetParentEntry(s, ioservice.as_ptr(), &mut parent) }, 0);
    let mut name = [0 as c_char; 128];
    assert_eq!(unsafe { IORegistryEntryGetName(parent, name.as_mut_ptr()) }, 0);
    assert_eq!(unsafe { CStr::from_ptr(name.as_ptr()) }.to_str().unwrap(), "Root");
    // a property the entry does not have: NULL, not an error value
    assert!(property(s, "NoSuchProperty758").is_none());
    // the whole table: the same keys and types as the Mac's (the model is device-tree data with its NUL)
    let mut props: CFMutableDictionaryRef = std::ptr::null_mut();
    assert_eq!(unsafe { IORegistryEntryCreateCFProperties(s, &mut props, std::ptr::null(), 0) }, 0);
    let d: CFDictionary<CFString, CFType> = unsafe { CFDictionary::wrap_under_create_rule(props as CFDictionaryRef) };
    for k in ["IOPlatformUUID", "IOPlatformSerialNumber"] {
        assert!(d.find(CFString::new(k)).and_then(|v| v.downcast::<CFString>()).is_some(), "{k} is a string");
    }
    for k in ["model", "manufacturer", "compatible", "serial-number", "target-type"] {
        assert!(d.find(CFString::new(k)).and_then(|v| v.downcast::<CFData>()).is_some(), "{k} is data");
    }
    let model = d.find(CFString::new("model")).unwrap().downcast::<CFData>().unwrap();
    assert_eq!(model.bytes().last(), Some(&0u8));
    unsafe { IOObjectRelease(parent) };
    unsafe { IOObjectRelease(s) };
}

/// sysctl(CTL_KERN, KERN_PROCARGS2, pid): Err(errno), or the argc and the strings after the executable path, with the padding checked.
fn procargs2(pid: i32) -> Result<(i32, String, Vec<String>), i32> {
    let mib = [libc::CTL_KERN, libc::KERN_PROCARGS2, pid];
    let mut size: libc::size_t = 0;
    let call = |buf: *mut libc::c_void, size: &mut libc::size_t| unsafe { libc::sysctl(mib.as_ptr() as *mut _, 3, buf, size, std::ptr::null_mut(), 0) };
    if call(std::ptr::null_mut(), &mut size) != 0 {
        return Err(std::io::Error::last_os_error().raw_os_error().unwrap());
    }
    let mut b = vec![0u8; size];
    if call(b.as_mut_ptr().cast(), &mut size) != 0 {
        return Err(std::io::Error::last_os_error().raw_os_error().unwrap());
    }
    b.truncate(size);
    let argc = i32::from_ne_bytes(b[0..4].try_into().unwrap());
    let end = 4 + b[4..].iter().position(|&c| c == 0).unwrap();
    let exe = String::from_utf8(b[4..end].to_vec()).unwrap();
    // the path with its NUL is padded to a multiple of 8 bytes, the argc word not counted (the Mac's layout)
    let mut o = end + 1;
    while o < b.len() && b[o] == 0 {
        o += 1;
    }
    assert_eq!((o - 4) % 8, 0, "padding after the executable path {exe:?}");
    let strings = b[o..].split(|&c| c == 0).filter(|s| !s.is_empty()).map(|s| String::from_utf8_lossy(s).into_owned()).collect();
    Ok((argc, exe, strings))
}

fn ready_child(argv0: &str, extra: &str) -> Child {
    let mut c = Command::new(CHILD).arg0(argv0).args(["sleep", extra]).stdout(Stdio::piped()).spawn().unwrap();
    let mut line = String::new();
    BufReader::new(c.stdout.as_mut().unwrap()).read_line(&mut line).unwrap();
    assert_eq!(line, "ready\n");
    c
}

#[test]
fn procargs2_of_this_process() {
    let (argc, exe, strings) = procargs2(std::process::id() as i32).unwrap();
    let args: Vec<String> = std::env::args().collect();
    assert_eq!(argc as usize, args.len());
    assert_eq!(strings[..args.len()], args[..]);
    assert!(exe.starts_with('/'), "{exe}");
    // then the environment the process started with: here, as on the Mac, its own environment is shown
    if let Ok(path) = std::env::var("PATH") {
        assert!(strings[args.len()..].contains(&format!("PATH={path}")), "PATH among the environment strings");
    }
}

#[test]
fn procargs2_of_a_child() {
    let mut c = ready_child("nap", "a b");
    let (argc, exe, strings) = procargs2(c.id() as i32).unwrap();
    c.kill().unwrap();
    c.wait().unwrap();
    assert_eq!(argc, 3);
    assert_eq!(exe, CHILD);
    assert_eq!(strings[..3], ["nap", "sleep", "a b"]);
    // then its environment, inherited from this process (Mac run 43565172672)
    if let Ok(path) = std::env::var("PATH") {
        assert!(strings[3..].contains(&format!("PATH={path}")), "PATH among the child's environment strings: {strings:?}");
    }
}

/// a platform binary (Apple's /bin/sleep) shows its argv only: the Mac hides its environment (Mac run 43564515078)
#[test]
fn procargs2_of_a_platform_binary() {
    let mut c = Command::new("/bin/sleep").arg("5").env("PROBE758", "hidden").spawn().unwrap();
    std::thread::sleep(std::time::Duration::from_millis(500));
    let r = procargs2(c.id() as i32);
    c.kill().unwrap();
    c.wait().unwrap();
    let (argc, exe, strings) = r.unwrap();
    assert_eq!(argc, 2);
    assert_eq!(exe, "/bin/sleep");
    assert_eq!(strings, ["/bin/sleep", "5"]);
}

/// a consumer's enumerate test: `sleep 5` by name, found on PATH
#[test]
fn procargs2_of_sleep_by_name() {
    let mut c = Command::new("sleep").arg("5").spawn().unwrap();
    std::thread::sleep(std::time::Duration::from_millis(300));
    let r = procargs2(c.id() as i32);
    c.kill().unwrap();
    c.wait().unwrap();
    let (argc, _, strings) = r.unwrap();
    assert_eq!(argc, 2);
    assert!(strings[0].ends_with("sleep"), "{strings:?}");
    assert_eq!(strings[1..], ["5"], "no environment: a system tool (the Mac's /bin/sleep)");
}

#[test]
fn procargs2_of_no_process_or_an_ended_one() {
    let mut c = ready_child("nap", "x");
    let pid = c.id() as i32;
    c.kill().unwrap();
    std::thread::sleep(std::time::Duration::from_millis(300));
    assert_eq!(procargs2(pid).err(), Some(libc::EINVAL), "a zombie");
    c.wait().unwrap();
    assert_eq!(procargs2(pid).err(), Some(libc::EINVAL), "reaped");
    assert_eq!(procargs2(999_999).err(), Some(libc::EINVAL), "no such pid");
    assert_eq!(procargs2(1).err(), Some(libc::EINVAL), "another user's process (launchd)");
}

/// a process with a FIFO among its arguments (`cat FIFO` blocks in open): reading its arguments never opens that file, so it neither
/// hangs nor starts a read. The Mac answers the argv of a platform binary at once.
#[test]
fn procargs2_of_a_process_with_a_fifo_argument() {
    let dir = std::env::temp_dir().join(format!("probe758-fifo-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let fifo = dir.join("pipe");
    let cpath = std::ffi::CString::new(fifo.to_str().unwrap()).unwrap();
    assert_eq!(unsafe { libc::mkfifo(cpath.as_ptr(), 0o600) }, 0);
    // a relative path in the child's own directory: the temp directory of a dxrun process (/var/folders/..) is not the same path for its child
    let mut c = Command::new("cat").arg("pipe").current_dir(&dir).spawn().unwrap();
    let pid = c.id() as i32;
    // cat starts at its own pace (a loaded host: seconds): ask until its arguments are there. An ended cat or a hang fails the test.
    let want = "pipe".to_string();
    let (tx, rx) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let end = std::time::Instant::now() + std::time::Duration::from_secs(20);
        loop {
            let r = procargs2(pid);
            let ready = matches!(&r, Ok((2, _, s)) if s.get(1).map(String::as_str) == Some(want.as_str()));
            if ready || std::time::Instant::now() > end { let _ = tx.send(r); return; }
            std::thread::sleep(std::time::Duration::from_millis(100));
        }
    });
    let r = rx.recv_timeout(std::time::Duration::from_secs(60));
    let exited = c.try_wait().unwrap();
    c.kill().ok();
    c.wait().unwrap();
    std::fs::remove_dir_all(&dir).unwrap();
    let r = r.expect("KERN_PROCARGS2 of the cat process returned within 60 s (a call that blocks)");
    let (argc, _, strings) = r.unwrap_or_else(|e| panic!("KERN_PROCARGS2 of the cat process: errno {e}, cat exited: {exited:?}"));
    assert_eq!(argc, 2, "{strings:?}");
    assert_eq!(strings[1], "pipe", "{strings:?}");
}

/// 10.INIX-922: a system tool run by name opens a file in the per-user temp directory (confstr's, /var/folders/../T/), as on the Mac (run
/// 45620912480: exit 0). dxrun once ran the host's Linux `cat`, which cannot open a Darwin path.
#[test]
fn system_tool_by_name_opens_a_file_in_the_user_temp_dir() {
    let mut buf = [0 as libc::c_char; 1024];
    let n = unsafe { libc::confstr(libc::_CS_DARWIN_USER_TEMP_DIR, buf.as_mut_ptr(), buf.len()) };
    assert!(n > 0, "confstr(_CS_DARWIN_USER_TEMP_DIR)");
    let dir = unsafe { std::ffi::CStr::from_ptr(buf.as_ptr()) }.to_str().unwrap().to_string();
    assert!(dir.starts_with("/var/folders/") && dir.ends_with("/T/"), "{dir}");
    let file = std::path::Path::new(&dir).join(format!("probe922-{}", std::process::id()));
    std::fs::write(&file, b"x").unwrap();
    let st = Command::new("cat").arg(&file).stdout(std::process::Stdio::null()).status().unwrap();
    std::fs::remove_file(&file).unwrap();
    assert_eq!(st.code(), Some(0), "cat {file:?} by name");
}
