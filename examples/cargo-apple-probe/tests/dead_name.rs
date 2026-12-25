//! 10.INIX-917: a dead name in a message arrives as MACH_PORT_DEAD (0xffffffff). xnu copies a send right (COPY_SEND, MOVE_SEND) out of a dead
//! name as the dead port (ipc_right_copyin, copy_dead and move_dead; MOVE_SEND_ONCE also goes to move_dead), and the receiver gets MACH_PORT_DEAD for it. The disposition
//! the receiver sees: MOVE_SEND (17) for COPY_SEND and MOVE_SEND, MOVE_SEND_ONCE (18) for MOVE_SEND_ONCE.
//! dxrun gave the receiver the sender's own dead name in a message to a port of the same process, and MACH_PORT_NULL in a message to another
//! process (R3 run 65: 15 per boot in ScreenProbe, 40004 messages). Two places carry a right: a port descriptor and an
//! out-of-line ports array. A reply port that is a dead name is no such place: the Mac refuses the message with MACH_SEND_INVALID_REPLY for
//! every disposition (Mac run 46033938621). Values: the Mac runner's (Mac oracle, mac-oracle.json).
//! - same process: the sender keeps its dead name for COPY_SEND, and loses one user reference for MOVE_SEND and MOVE_SEND_ONCE (the name is gone at one).
//! - other process (Darwin only): the receiver port is a registered port, and the maker is a spawned copy of this test. A cross-process
//!   Mach message under dxrun needs the job's machbroker, which darwin-run's session has (DXRUN_SESSION) and sim-run does not.
#![cfg(target_vendor = "apple")]

#[cfg(target_os = "macos")]
use std::io::Read;
#[cfg(target_os = "macos")]
use std::process::{Command, Stdio};

type Kr = i32;
type Port = u32;
const RIGHT_SEND: u32 = 0;
const RIGHT_RECEIVE: u32 = 1;
const MOVE_RECEIVE: u8 = 16;
const MOVE_SEND: u8 = 17;
const MOVE_SEND_ONCE: u8 = 18;
const COPY_SEND: u8 = 19;
const MAKE_SEND: u32 = 20;
const MAKE_SEND_ONCE: u8 = 21;
const TYPE_DEAD_NAME: u32 = 0x10_0000;
const KERN_INVALID_NAME: Kr = 15;
const MACH_SEND_INVALID_DEST: Kr = 0x1000_0003;
const MACH_SEND_INVALID_REPLY: Kr = 0x1000_0009;
const MACH_SEND_INVALID_RIGHT: Kr = 0x1000_000a;
const MACH_SEND_INVALID_HEADER: Kr = 0x1000_0010;

extern "C" {
    fn mach_task_self() -> Port;
    fn mach_port_allocate(t: Port, right: u32, name: *mut Port) -> Kr;
    fn mach_port_insert_right(t: Port, name: Port, poly: Port, poly_poly: u32) -> Kr;
    fn mach_port_get_refs(t: Port, name: Port, right: u32, refs: *mut u32) -> Kr;
    fn mach_port_mod_refs(t: Port, name: Port, right: u32, delta: i32) -> Kr;
    fn mach_port_type(t: Port, name: Port, ty: *mut u32) -> Kr;
    #[cfg(target_os = "macos")]
    fn mach_ports_register(t: Port, ports: *const Port, n: u32) -> Kr;
    #[cfg(target_os = "macos")]
    fn mach_ports_lookup(t: Port, ports: *mut *mut Port, n: *mut u32) -> Kr;
    fn mach_msg(msg: *mut u8, option: i32, send_size: u32, rcv_size: u32, rcv_name: Port, timeout: u32, notify: Port) -> Kr;
}

fn me() -> Port { unsafe { mach_task_self() } }
fn send_refs(name: Port) -> u32 { let mut r = 0; assert_eq!(unsafe { mach_port_get_refs(me(), name, RIGHT_SEND, &mut r) }, 0); r }

#[repr(C, packed(4))]
#[derive(Clone, Copy, Default)]
struct Desc { name: Port, pad1: u32, pad2: u16, disp: u8, ty: u8 }
#[repr(C, packed(4))]
#[derive(Clone, Copy, Default)]
struct Ool { addr: u64, dealloc: u8, copy: u8, disp: u8, ty: u8, count: u32 }
#[repr(C, packed(4))]
#[derive(Clone, Copy, Default)]
struct Msg { bits: u32, size: u32, remote: Port, local: Port, voucher: Port, id: i32, count: u32, d: [Desc; 3], o: Ool, trailer: [u32; 16] }
const SENT: u32 = 28 + 12 * 3 + 16;

/// a dead name with one user reference: a port with a send right whose receive right is gone
fn dead() -> Port {
    let mut n = 0;
    assert_eq!(unsafe { mach_port_allocate(me(), RIGHT_RECEIVE, &mut n) }, 0);
    assert_eq!(unsafe { mach_port_insert_right(me(), n, n, MAKE_SEND) }, 0);
    assert_eq!(unsafe { mach_port_mod_refs(me(), n, RIGHT_RECEIVE, -1) }, 0);
    n
}

/// the type of NAME: Ok(type bits) or Err(kr)
fn ty(name: Port) -> Result<u32, Kr> {
    let mut t = 0;
    let k = unsafe { mach_port_type(me(), name, &mut t) };
    if k == 0 { Ok(t) } else { Err(k) }
}

/// A complex message to TO: the reply port REPLY (COPY_SEND, none when 0), port descriptors for COPY, MOV and ONCE (COPY_SEND, MOVE_SEND and MOVE_SEND_ONCE), and an array of
/// one out-of-line port ARR (COPY_SEND). The arrays stay in the sender (it frees nothing).
fn send(to: Port, reply: Port, copy: Port, mov: Port, once: Port, arr: &[Port; 1]) {
    let mut m = Msg { bits: 0x8000_0000 | COPY_SEND as u32 | if reply != 0 { (COPY_SEND as u32) << 8 } else { 0 }, size: SENT, remote: to, local: reply, id: 917, count: 4, ..Default::default() };
    m.d = [Desc { name: copy, disp: COPY_SEND, ..Default::default() }, Desc { name: mov, disp: MOVE_SEND, ..Default::default() }, Desc { name: once, disp: MOVE_SEND_ONCE, ..Default::default() }];
    m.o = Ool { addr: arr.as_ptr() as u64, dealloc: 0, copy: 1, disp: COPY_SEND, ty: 2, count: 1 };
    assert_eq!(unsafe { mach_msg(&mut m as *mut Msg as *mut u8, 1, SENT, 0, 0, 0, 0) }, 0, "mach_msg send");
}

/// receive one message on NAME; what arrived: the reply port, the three descriptors' names and dispositions, the array's name and disposition
fn receive(name: Port, ms: u32) -> String {
    let mut m = Msg::default();
    let kr = unsafe { mach_msg(&mut m as *mut Msg as *mut u8, 2 | 0x100, 0, std::mem::size_of::<Msg>() as u32, name, ms, 0) };
    if kr != 0 { return format!("receive {kr:#x}"); }
    let (reply, count, d0, d1, d2, o) = (m.remote, m.count, m.d[0], m.d[1], m.d[2], m.o);
    let (n0, n1, n2, p0, p1, p2) = (d0.name, d1.name, d2.name, d0.disp, d1.disp, d2.disp);
    let (addr, on, od) = (o.addr, o.count, o.disp);
    let elem = if addr != 0 && on == 1 { unsafe { *(addr as *const u32) } } else { 0 };
    format!("reply {reply:#x} count {count} port {n0:#x} disp {p0} port {n1:#x} disp {p1} port {n2:#x} disp {p2} ool {elem:#x} disp {od}")
}

const WANT: &str = "reply 0x0 count 4 port 0xffffffff disp 17 port 0xffffffff disp 17 port 0xffffffff disp 18 ool 0xffffffff disp 17";

#[test]
fn dead_name_sent_to_a_port_of_this_process_arrives_as_mach_port_dead() {
    let mut q = 0;
    assert_eq!(unsafe { mach_port_allocate(me(), RIGHT_RECEIVE, &mut q) }, 0);
    assert_eq!(unsafe { mach_port_insert_right(me(), q, q, MAKE_SEND) }, 0);
    let (c, v, w, a) = (dead(), dead(), dead(), dead());
    assert_eq!(ty(c), Ok(TYPE_DEAD_NAME), "the name to copy is a dead name");
    send(q, 0, c, v, w, &[a]);
    assert_eq!(receive(q, 5000), WANT);
    // the copies leave the sender's names alone; the move takes its one user reference
    assert_eq!((ty(c), ty(a)), (Ok(TYPE_DEAD_NAME), Ok(TYPE_DEAD_NAME)), "copied dead names stay");
    assert_eq!(ty(v), Err(KERN_INVALID_NAME), "the moved dead name (one user reference) is gone");
    assert_eq!(ty(w), Err(KERN_INVALID_NAME), "the dead name moved as a send-once right (one user reference) is gone");
}

/// a reply port that is a dead name is refused whatever its disposition: MACH_SEND_INVALID_REPLY (or MACH_SEND_INVALID_HEADER for MOVE_RECEIVE), and the name stays
#[test]
fn dead_reply_port_is_refused() {
    for (disp, want) in [
        (MOVE_RECEIVE as u32, MACH_SEND_INVALID_HEADER),
        (COPY_SEND as u32, MACH_SEND_INVALID_REPLY),
        (MOVE_SEND as u32, MACH_SEND_INVALID_REPLY),
        (MOVE_SEND_ONCE as u32, MACH_SEND_INVALID_REPLY),
        (MAKE_SEND, MACH_SEND_INVALID_REPLY),
        (MAKE_SEND_ONCE as u32, MACH_SEND_INVALID_REPLY),
    ] {
        let mut q = 0;
        assert_eq!(unsafe { mach_port_allocate(me(), RIGHT_RECEIVE, &mut q) }, 0);
        assert_eq!(unsafe { mach_port_insert_right(me(), q, q, MAKE_SEND) }, 0);
        let r = dead();
        let mut m = Msg { bits: COPY_SEND as u32 | disp << 8, size: 24, remote: q, local: r, id: 917, ..Default::default() };
        assert_eq!(unsafe { mach_msg(&mut m as *mut Msg as *mut u8, 1, 24, 0, 0, 0, 0) }, want, "reply disposition {disp}");
        assert_eq!(ty(r), Ok(TYPE_DEAD_NAME), "the refused dead name stays (disposition {disp})");
    }
}

/// 10.INIX-955: MAKE_SEND, MAKE_SEND_ONCE and MOVE_RECEIVE on a dead name in a port descriptor or OOL ports array
/// fail with MACH_SEND_INVALID_RIGHT (0x1000000a) and consume nothing (neither dest nor earlier descriptors).
#[test]
fn dead_name_invalid_dispositions_are_refused() {
    let mut q = 0;
    assert_eq!(unsafe { mach_port_allocate(me(), RIGHT_RECEIVE, &mut q) }, 0);
    assert_eq!(unsafe { mach_port_insert_right(me(), q, q, MAKE_SEND) }, 0);
    for disp in [MOVE_RECEIVE, MAKE_SEND as u8, MAKE_SEND_ONCE] {
        // port descriptor: descriptor 0 is a valid MOVE_SEND dead name, descriptor 1 is the invalid dead name
        let (first, bad) = (dead(), dead());
        let mut m = Msg { bits: 0x8000_0000 | MOVE_SEND as u32, size: 28 + 12 * 2, remote: q, id: 955, count: 2, ..Default::default() };
        m.d[0] = Desc { name: first, disp: MOVE_SEND, ..Default::default() };
        m.d[1] = Desc { name: bad, disp, ..Default::default() };
        assert_eq!(unsafe { mach_msg(&mut m as *mut Msg as *mut u8, 1, 28 + 12 * 2, 0, 0, 0, 0) }, MACH_SEND_INVALID_RIGHT, "desc disp {disp}");
        assert_eq!(send_refs(q), 1, "dest MOVE_SEND uref stays on desc refusal (disp {disp})");
        assert_eq!(ty(first), Ok(TYPE_DEAD_NAME), "earlier MOVE_SEND dead name stays on desc refusal (disp {disp})");
        assert_eq!(ty(bad), Ok(TYPE_DEAD_NAME), "refused dead name stays on desc refusal (disp {disp})");

        // OOL ports array: array carries the invalid dead name after a valid MOVE_SEND descriptor
        let (first2, bad2) = (dead(), dead());
        let arr = [bad2];
        #[repr(C, packed(4))]
        #[derive(Clone, Copy, Default)]
        struct OolMsg { bits: u32, size: u32, remote: Port, local: Port, voucher: Port, id: i32, count: u32, d0: Desc, o: Ool }
        let mut om = OolMsg {
            bits: 0x8000_0000 | MOVE_SEND as u32,
            size: 28 + 12 + 16,
            remote: q,
            id: 955,
            count: 2,
            d0: Desc { name: first2, disp: MOVE_SEND, ..Default::default() },
            o: Ool { addr: arr.as_ptr() as u64, dealloc: 0, copy: 1, disp, ty: 2, count: 1 },
            ..Default::default()
        };
        assert_eq!(unsafe { mach_msg(&mut om as *mut OolMsg as *mut u8, 1, 28 + 12 + 16, 0, 0, 0, 0) }, MACH_SEND_INVALID_RIGHT, "ool disp {disp}");
        assert_eq!(send_refs(q), 1, "dest MOVE_SEND uref stays on ool refusal (disp {disp})");
        assert_eq!(ty(first2), Ok(TYPE_DEAD_NAME), "earlier MOVE_SEND dead name stays on ool refusal (disp {disp})");
        assert_eq!(ty(bad2), Ok(TYPE_DEAD_NAME), "refused dead name stays on ool refusal (disp {disp})");
    }
    let _ = MACH_SEND_INVALID_DEST;
}

/// the maker: a message with dead names to the registered port, then wait for the receiver to close stdin
#[test]
#[ignore]
#[cfg(target_os = "macos")]
fn dead_name_maker917() {
    let (mut ports, mut n) = (std::ptr::null_mut(), 0u32);
    assert_eq!(unsafe { mach_ports_lookup(me(), &mut ports, &mut n) }, 0);
    let to = unsafe { *ports };
    assert!(n >= 1 && to != 0, "no registered port");
    send(to, 0, dead(), dead(), dead(), &[dead()]);
    let mut b = Vec::new();
    let _ = std::io::stdin().read_to_end(&mut b);
}

/// the receiver: register a port, start the maker, print what arrived
#[test]
#[ignore]
#[cfg(target_os = "macos")]
fn dead_name_receiver917() {
    let mut r = 0;
    assert_eq!(unsafe { mach_port_allocate(me(), RIGHT_RECEIVE, &mut r) }, 0);
    assert_eq!(unsafe { mach_port_insert_right(me(), r, r, MAKE_SEND) }, 0);
    assert_eq!(unsafe { mach_ports_register(me(), &r, 1) }, 0);
    let mut maker = Command::new(std::env::current_exe().unwrap()).args(["--exact", "dead_name_maker917", "--ignored", "--nocapture", "-q"])
        .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    let got = receive(r, 120_000);
    drop(maker.stdin.take());
    let st = maker.wait().unwrap();
    println!("INIX917 {got} maker {}", st.code().unwrap_or(-1));
}

#[test]
#[cfg(target_os = "macos")]
fn dead_name_sent_to_another_process_arrives_as_mach_port_dead() {
    let o = Command::new(std::env::current_exe().unwrap()).args(["--exact", "dead_name_receiver917", "--ignored", "--nocapture", "-q"]).output().unwrap();
    let s = String::from_utf8_lossy(&o.stdout);
    let got = s.lines().find_map(|l| l.strip_prefix("INIX917 ")).map(str::to_string)
        .unwrap_or_else(|| format!("no result (exit {:?}): {} {}", o.status.code(), s, String::from_utf8_lossy(&o.stderr)));
    assert_eq!(got, format!("{WANT} maker 0"));
}

/// 10.INIX-955: cross-process failed send (copyin refusal in bk_send and dead remote destination) restores MOVE_SEND urefs.
#[test]
#[ignore]
#[cfg(target_os = "macos")]
fn failed_send_maker955() {
    let (mut ports, mut n) = (std::ptr::null_mut(), 0u32);
    assert_eq!(unsafe { mach_ports_lookup(me(), &mut ports, &mut n) }, 0);
    let to = unsafe { *ports };
    assert!(n >= 1 && to != 0, "no registered port");

    let mut live = 0;
    assert_eq!(unsafe { mach_port_allocate(me(), RIGHT_RECEIVE, &mut live) }, 0);
    assert_eq!(unsafe { mach_port_insert_right(me(), live, live, MAKE_SEND) }, 0);
    let d1 = dead();
    let bad = dead();

    // Case 1: bk_send copyin failure after earlier MOVE_SEND on live port and dead name (descriptor 2 tries MOVE_RECEIVE on send-only remote port)
    let mut m = Msg { bits: 0x8000_0000 | COPY_SEND as u32, size: 28 + 12 * 3, remote: to, id: 955, count: 3, ..Default::default() };
    m.d = [
        Desc { name: live, disp: MOVE_SEND, ..Default::default() },
        Desc { name: d1, disp: MOVE_SEND, ..Default::default() },
        Desc { name: to, disp: MOVE_RECEIVE, ..Default::default() },
    ];
    let kr1 = unsafe { mach_msg(&mut m as *mut Msg as *mut u8, 1, 28 + 12 * 3, 0, 0, 0, 0) };
    assert_eq!(kr1, MACH_SEND_INVALID_RIGHT, "remote copyin MOVE_RECEIVE on send-only port");
    assert_eq!(send_refs(live), 1, "live MOVE_SEND uref restored after remote copyin failure");
    assert_eq!(ty(d1), Ok(TYPE_DEAD_NAME), "dead MOVE_SEND uref restored after remote copyin failure");

    // Case 2: invalid dead-name disposition sent to a remote port
    m.d = [
        Desc { name: live, disp: MOVE_SEND, ..Default::default() },
        Desc { name: d1, disp: MOVE_SEND, ..Default::default() },
        Desc { name: bad, disp: MAKE_SEND as u8, ..Default::default() },
    ];
    let kr2 = unsafe { mach_msg(&mut m as *mut Msg as *mut u8, 1, 28 + 12 * 3, 0, 0, 0, 0) };
    assert_eq!(kr2, MACH_SEND_INVALID_RIGHT, "remote dead-name MAKE_SEND refused");
    assert_eq!(send_refs(live), 1, "live MOVE_SEND uref preserved on remote dead-name refusal");
    assert_eq!(ty(d1), Ok(TYPE_DEAD_NAME), "dead MOVE_SEND uref preserved on remote dead-name refusal");

    // Signal receiver to destroy `to` by sending a simple ping, then wait for stdin EOF (receiver destroyed `to`).
    let mut ping = Msg { bits: COPY_SEND as u32, size: 24, remote: to, id: 955, ..Default::default() };
    assert_eq!(unsafe { mach_msg(&mut ping as *mut Msg as *mut u8, 1, 24, 0, 0, 0, 0) }, 0, "ping receiver");
    let mut b = Vec::new();
    let _ = std::io::stdin().read_to_end(&mut b);

    // Case 3: remote destination is now dead; sending MOVE_SEND rights must fail with MACH_SEND_INVALID_DEST and restore urefs
    let mut m3 = Msg { bits: 0x8000_0000 | COPY_SEND as u32, size: 28 + 12 * 2, remote: to, id: 955, count: 2, ..Default::default() };
    m3.d[0] = Desc { name: live, disp: MOVE_SEND, ..Default::default() };
    m3.d[1] = Desc { name: d1, disp: MOVE_SEND, ..Default::default() };
    let kr3 = unsafe { mach_msg(&mut m3 as *mut Msg as *mut u8, 1, 28 + 12 * 2, 0, 0, 0, 0) };
    assert_eq!(kr3, MACH_SEND_INVALID_DEST, "send to destroyed remote port");
    assert_eq!(send_refs(live), 1, "live MOVE_SEND uref restored after dead remote dest");
    assert_eq!(ty(d1), Ok(TYPE_DEAD_NAME), "dead MOVE_SEND uref restored after dead remote dest");
}

#[test]
#[ignore]
#[cfg(target_os = "macos")]
fn failed_send_receiver955() {
    let mut r = 0;
    assert_eq!(unsafe { mach_port_allocate(me(), RIGHT_RECEIVE, &mut r) }, 0);
    assert_eq!(unsafe { mach_port_insert_right(me(), r, r, MAKE_SEND) }, 0);
    assert_eq!(unsafe { mach_ports_register(me(), &r, 1) }, 0);
    let mut maker = Command::new(std::env::current_exe().unwrap()).args(["--exact", "failed_send_maker955", "--ignored", "--nocapture", "-q"])
        .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().unwrap();
    let mut ping = Msg::default();
    let kr = unsafe { mach_msg(&mut ping as *mut Msg as *mut u8, 2 | 0x100, 0, std::mem::size_of::<Msg>() as u32, r, 120_000, 0) };
    assert_eq!(kr, 0, "receive ping");
    assert_eq!(unsafe { mach_port_mod_refs(me(), r, RIGHT_RECEIVE, -1) }, 0, "destroy receive right");
    drop(maker.stdin.take());
    let out = maker.wait_with_output().unwrap();
    println!("INIX955 maker {} {}", out.status.code().unwrap_or(-1), String::from_utf8_lossy(&out.stderr).trim());
}

#[test]
#[cfg(target_os = "macos")]
fn failed_remote_send_restores_moved_send_uref() {
    let o = Command::new(std::env::current_exe().unwrap()).args(["--exact", "failed_send_receiver955", "--ignored", "--nocapture", "-q"]).output().unwrap();
    let s = String::from_utf8_lossy(&o.stdout);
    let got = s.lines().find_map(|l| l.strip_prefix("INIX955 ")).map(|x| x.trim().to_string())
        .unwrap_or_else(|| format!("no result (exit {:?}): {} {}", o.status.code(), s, String::from_utf8_lossy(&o.stderr)));
    assert_eq!(got, "maker 0");
}
