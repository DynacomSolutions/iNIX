//! 10.INIX-842: work_interval_ctl (BSD 499), the calls libsystem's work_interval_create, work_interval_copy_port, work_interval_join_port,
//! work_interval_notify and work_interval_destroy make. UIKitCore's _UIQOSProcessingBegin (SpringBoard's update cycle) aborts with
//! NSInternalInconsistencyException 'Failed to create work interval' when CREATE2 fails. Op numbers: XNU bsd/sys/work_interval.h; every
//! value here is the Mac runner's (Mac oracle, mac-oracle.json). Each test collects its outcomes in one list, so a mismatch shows all of them.
#![cfg(target_vendor = "apple")]
use std::ffi::c_void;

const CREATE: u32 = 1; // WORK_INTERVAL_OPERATION_CREATE, deprecated
const DESTROY: u32 = 2;
const NOTIFY: u32 = 3;
const CREATE2: u32 = 4;
const JOIN: u32 = 5; // arg: a port name; MACH_PORT_NULL leaves
const GET_FLAGS: u32 = 9; // arg: a port name

const JOINABLE: u32 = 0x1; // WORK_INTERVAL_FLAG_JOINABLE
const GROUP: u32 = 0x2; // WORK_INTERVAL_FLAG_GROUP
const UNRESTRICTED: u32 = 0x4; // no com.apple.private.kernel.work-interval entitlement needed (DEFAULT, COREAUDIO and CA_CLIENT types)
const CA_CLIENT: u32 = 0x3 << 28; // WORK_INTERVAL_TYPE_CA_CLIENT
const CA_RENDER_SERVER: u32 = 0x2 << 28;

#[repr(C)]
#[derive(Default, Debug, Clone, Copy)]
struct CreateParams { id: u64, port: u32, flags: u32 } // struct work_interval_create_params, 16 bytes
#[repr(C)]
#[derive(Default)]
struct Notification { start: u64, finish: u64, deadline: u64, next_start: u64, notify_flags: u32, create_flags: u32 } // 40 bytes

extern "C" {
    fn syscall(n: i32, ...) -> i32;
    fn mach_absolute_time() -> u64;
    fn mach_task_self() -> u32;
    fn mach_port_deallocate(task: u32, name: u32) -> i32;
}

/// __work_interval_ctl(op, id, arg, len): Ok(0) or Err(errno)
fn ctl(op: u32, id: u64, arg: *mut c_void, len: usize) -> Result<i32, i32> {
    let r = unsafe { syscall(499, op, id, arg, len) };
    if r < 0 { Err(std::io::Error::last_os_error().raw_os_error().unwrap()) } else { Ok(r) }
}

fn create(flags: u32) -> (Result<i32, i32>, CreateParams) {
    let mut p = CreateParams { id: 0, port: 0, flags };
    (ctl(CREATE2, 0, &mut p as *mut _ as *mut c_void, std::mem::size_of::<CreateParams>()), p)
}

fn notify(id: u64) -> Result<i32, i32> {
    let now = unsafe { mach_absolute_time() };
    let mut n = Notification { start: now, finish: now + 1000, deadline: now + 16_000_000, next_start: now + 16_000_000, ..Default::default() };
    ctl(NOTIFY, id, &mut n as *mut _ as *mut c_void, std::mem::size_of::<Notification>())
}

fn destroy(id: u64) -> Result<i32, i32> { ctl(DESTROY, id, std::ptr::null_mut(), 0) }
fn join(port: u32) -> Result<i32, i32> { ctl(JOIN, port as u64, std::ptr::null_mut(), 0) }
fn get_flags(port: u32) -> (Result<i32, i32>, u32) { let mut f: u32 = 0xeeee; (ctl(GET_FLAGS, port as u64, &mut f as *mut u32 as *mut c_void, 4), f) }
fn dealloc(port: u32) { if port != 0 { unsafe { mach_port_deallocate(mach_task_self(), port) }; } }

#[test]
fn work_interval_needs_the_entitlement_or_unrestricted() {
    // this test binary has no com.apple.private.kernel.work-interval entitlement (Mac run 43686088283: EPERM)
    std::thread::spawn(|| {
        let mut got = vec![];
        for (name, f) in [("default", 0), ("joinable", JOINABLE), ("joinable group", JOINABLE | GROUP), ("unknown flag", 0x0080_0000),
            ("render server, unrestricted", CA_RENDER_SERVER | UNRESTRICTED)] {
            let (r, p) = create(f);
            got.push((name, r, p.id != 0, p.port != 0));
            if r.is_ok() { destroy(p.id).ok(); dealloc(p.port); }
        }
        assert_eq!(got, vec![("default", Err(libc::EPERM), false, false), ("joinable", Err(libc::EPERM), false, false),
            ("joinable group", Err(libc::EPERM), false, false), ("unknown flag", Err(libc::EPERM), false, false),
            ("render server, unrestricted", Err(libc::EINVAL), false, false)]);
    }).join().unwrap();
}

fn code(r: Result<i32, i32>) -> String { match r { Ok(v) => v.to_string(), Err(e) => format!("E{e}") } }

#[test]
fn work_interval_unrestricted_needs_more() {
    // Mac run 43686615791: UNRESTRICTED alone, or with JOINABLE only, or for CA_RENDER_SERVER, is EINVAL
    std::thread::spawn(|| {
        let got: Vec<_> = [UNRESTRICTED, JOINABLE | UNRESTRICTED, CA_RENDER_SERVER | UNRESTRICTED].iter().map(|&f| create(f).0).collect();
        assert_eq!(got, vec![Err(libc::EINVAL); 3]);
    }).join().unwrap();
}

/// One short line per case, so the Mac oracle's log tail keeps all of it. Each case in a fresh thread: create, then for a joinable one
/// get flags, join, notify, a second create while joined, destroy by id while joined, leave, notify; for one that is not joinable
/// notify, a second create while joined, destroy while joined, notify after
#[test]
fn work_interval_record() {
    const GU: u32 = GROUP | UNRESTRICTED;
    let cases = [("CA|J|G|U", CA_CLIENT | JOINABLE | GU), ("CA|G|U", CA_CLIENT | GU), ("CA|J|U", CA_CLIENT | JOINABLE | UNRESTRICTED),
        ("J|G|U", JOINABLE | GU), ("G|U", GU), ("AU|J|G|U", (1 << 28) | JOINABLE | GU)];
    let mut out = vec![];
    for (n, f) in cases {
        out.push(std::thread::spawn(move || {
            let (r, p) = create(f);
            let mut l = format!("{n}:{}", code(r));
            if r.is_ok() {
                l += &format!(" id {} port {} out {:#x}", (p.id != 0) as i32, (p.port != 0) as i32, p.flags);
                if p.port != 0 {
                    let (gr, gf) = get_flags(p.port);
                    let j = code(join(p.port));
                    let nj = code(notify(p.id));
                    let (r2, p2) = create(JOINABLE | GU);
                    let dj = code(destroy(p.id));
                    let lv = code(join(0));
                    l += &format!(" gf {} {:#x} j {j} n {nj} c2 {} dj {dj} l {lv} nl {}", code(gr), gf, code(r2), code(notify(p.id)));
                    if r2.is_ok() { dealloc(p2.port); }
                    dealloc(p.port);
                } else {
                    let nj = code(notify(p.id));
                    let (r2, p2) = create(JOINABLE | GU);
                    let dj = code(destroy(p.id));
                    l += &format!(" n {nj} c2 {} dj {dj} na {}", code(r2), code(notify(p.id)));
                    if r2.is_ok() { dealloc(p2.port); }
                }
            }
            l
        }).join().unwrap());
    }
    // Mac run 43687502699 (xcode27). gf: a 4-byte block, not the form libsystem uses (EINVAL). CA_CLIENT with GROUP: EALREADY.
    // COREAUDIO: join refused (XNU takes realtime threads only into it)
    assert_eq!(out.join(" | "), "CA|J|G|U:E37 | CA|G|U:E37 | CA|J|U:E22 | J|G|U:0 id 1 port 1 out 0x7 gf E22 0xeeee j 0 n 0 c2 0 dj 0 l 0 nl E22 \
| G|U:0 id 1 port 0 out 0x6 n 0 c2 0 dj 0 na E22 | AU|J|G|U:0 id 1 port 1 out 0x10000007 gf E22 0xeeee j E22 n E22 c2 0 dj E22 l 0 nl E22");
}

/// GET_FLAGS with the 16-byte create block (port in wicp_port, or in the id argument), a second create that is not
/// joinable while in one, SET_NAME (0xa)
#[test]
fn work_interval_record2() {
    std::thread::spawn(|| {
        let (r, p) = create(JOINABLE | GROUP | UNRESTRICTED);
        assert_eq!(r, Ok(0));
        let mut a = CreateParams { port: p.port, ..Default::default() };
        let ga = code(ctl(GET_FLAGS, 0, &mut a as *mut _ as *mut c_void, 16));
        let mut b = CreateParams::default();
        let gb = code(ctl(GET_FLAGS, p.port as u64, &mut b as *mut _ as *mut c_void, 16));
        let mut c = CreateParams { port: 0x1234_5678, ..Default::default() };
        let gc = code(ctl(GET_FLAGS, 0, &mut c as *mut _ as *mut c_void, 16));
        let (rg, pg) = create(GROUP | UNRESTRICTED); // not joinable: this thread is in it
        let (rg2, pg2) = create(GROUP | UNRESTRICTED); // again, while in the first
        let mut name = [0u8; 64]; name[..5].copy_from_slice(b"probe");
        let sn = code(ctl(0xa, pg.id, name.as_mut_ptr() as *mut c_void, 64));
        let sn_other = code(ctl(0xa, p.id, name.as_mut_ptr() as *mut c_void, 64));
        let line = format!("ga {ga} {:#x} {:#x} | gb {gb} {:#x} {:#x} | gc {gc} | ng {} | ng2 {} {} | sn {sn} | sn-other {sn_other}",
            a.flags, a.id, b.flags, b.id, code(rg), code(rg2), (pg2.id != 0) as i32);
        destroy(pg.id).ok(); dealloc(p.port);
        // Mac run 43688403294: GET_FLAGS takes the port in the id argument and writes wicp_create_flags; a second interval that is not
        // joinable is EALREADY while the thread is in one; SET_NAME with a 64-byte name is EINVAL
        assert_eq!(line, "ga E22 0x0 0x0 | gb 0 0x7 0x0 | gc E22 | ng 0 | ng2 E37 0 | sn E22 | sn-other E22", "work_interval record 2");
    }).join().unwrap();
}

/// 10.INIX-842: what SpringBoard's UIKit sends (R3 run 40's trace: CREATE2 flags 0x30000000, CA_CLIENT with no other flag), from this
/// unentitled test binary; then CA_CLIENT joinable, and a second CA_CLIENT in the same process. Each in a fresh thread, one line.
#[test]
fn work_interval_ca_client_record() {
    let mut out = vec![];
    for (n, f) in [("CA", CA_CLIENT), ("CA again", CA_CLIENT), ("CA|J", CA_CLIENT | JOINABLE)] {
        out.push(std::thread::spawn(move || {
            let (r, p) = create(f);
            let mut l = format!("{n}:{}", code(r));
            if r.is_ok() {
                let (gr, gf) = if p.port != 0 { let mut b = CreateParams::default(); (code(ctl(GET_FLAGS, p.port as u64, &mut b as *mut _ as *mut c_void, 16)), b.flags) } else { ("-".into(), 0) };
                l += &format!(" id {} port {} out {:#x} n {} gf {gr} {gf:#x}", (p.id != 0) as i32, (p.port != 0) as i32, p.flags, code(notify(p.id)));
            }
            l
        }).join().unwrap());
    }
    // Mac run 43689624930: no entitlement needed; one CA_CLIENT interval per process; the creating thread is in it
    assert_eq!(out.join(" | "), "CA:0 id 1 port 0 out 0x30000000 n 0 gf - 0x0 | CA again:E37 | CA|J:E37", "CA_CLIENT record");
}

#[test]
fn work_interval_bad_input() {
    // Mac run 43686088283 for all but the unrestricted ones
    std::thread::spawn(|| {
        let mut p = CreateParams { flags: UNRESTRICTED, ..Default::default() };
        let got = vec![
            ("create2, 8-byte block", ctl(CREATE2, 0, &mut p as *mut _ as *mut c_void, 8)),
            ("create2, no block", ctl(CREATE2, 0, std::ptr::null_mut(), 16)),
            ("create2, unrestricted, unknown flag", { let mut q = CreateParams { flags: UNRESTRICTED | 0x0080_0000, ..Default::default() }; ctl(CREATE2, 0, &mut q as *mut _ as *mut c_void, 16) }),
            ("old create", { let mut id: u64 = 0; ctl(CREATE, 0, &mut id as *mut u64 as *mut c_void, 8) }),
            ("unknown op", ctl(0x99, 0, std::ptr::null_mut(), 0)),
            ("notify, short block", { let mut n = Notification::default(); ctl(NOTIFY, 1, &mut n as *mut _ as *mut c_void, 8) }),
            ("destroy of id 0", destroy(0)),
            ("get flags, short block", { let mut f: u16 = 0; ctl(GET_FLAGS, 0, &mut f as *mut u16 as *mut c_void, 2) }),
        ];
        assert_eq!(got, vec![("create2, 8-byte block", Err(libc::EINVAL)), ("create2, no block", Err(libc::EINVAL)),
            ("create2, unrestricted, unknown flag", Err(libc::EINVAL)), ("old create", Err(libc::ENOTSUP)), ("unknown op", Err(libc::ENOTSUP)),
            ("notify, short block", Err(libc::EINVAL)), ("destroy of id 0", Err(libc::EINVAL)), ("get flags, short block", Err(libc::EINVAL))]);
    }).join().unwrap();
}
