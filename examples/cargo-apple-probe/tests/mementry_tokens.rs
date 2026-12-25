//! 10.INIX-860: a memory entry another task made keeps its memory, with dxrun's task tokens on (DXRUN_TASKTOKENS=1, as R3 runs; the Mac
//! ignores the variable). A receiver task registers a port (mach_ports_register; a spawned child inherits the registered ports) and starts
//! the maker, which sends it memory entries and stays alive until the receiver is done; the receiver maps each entry and checks its bytes.
//! - share: two plain entries (VM_PROT_READ|WRITE) of a page the maker frees after each, the second at the same address with other bytes;
//!   the maker moves its rights to the receiver. R3 run 63: dxrun shared the maker's address at map time, by then unmapped
//!   (KERN_INVALID_ADDRESS, backboardd's IOSurfaceLookupFromMachPort NULL).
//! - copy: a MAP_MEM_VM_COPY entry; the maker then writes other bytes into the range and keeps its own right. R3 run 64: dxrun shared
//!   its 4 KiB-aligned private copy as 16 KiB pages ("cannot share ... -14") and the map failed; the snapshot's bytes must come back.
//! - many: 2000 plain entries, each of a page the maker frees at once; the receiver maps each, checks it and lets it go. The maker's open
//!   descriptors (/dev/fd) must stay bounded: dxrun's memfd for an entry goes when the entry has no senders left (machbroker NOSENDERS).
//!   The broker's record and copy of each entry's bytes go at the same time; machbroker's TestMemEntryGoneOnNoSenders checks that (the
//!   Mac has no broker).
//! Darwin (macOS) only: a cross-process Mach message under dxrun needs the job's machbroker, which darwin-run's session has (DXRUN_SESSION)
//! and sim-run does not.
#![cfg(target_os = "macos")]

use std::io::Read;
use std::process::{Command, Stdio};

type Kr = i32;
type Port = u32;
const PAGE: u64 = 16384;
const RIGHT_RECEIVE: u32 = 1;
const MOVE_SEND: u8 = 17;
const COPY_SEND: u8 = 19;
const MAKE_SEND: u32 = 20;
const MAP_MEM_VM_COPY: i32 = 0x200000;

extern "C" {
    fn mach_task_self() -> Port;
    fn mach_port_allocate(t: Port, right: u32, name: *mut Port) -> Kr;
    fn mach_port_insert_right(t: Port, name: Port, poly: Port, poly_poly: u32) -> Kr;
    fn mach_ports_register(t: Port, ports: *const Port, n: u32) -> Kr;
    fn mach_ports_lookup(t: Port, ports: *mut *mut Port, n: *mut u32) -> Kr;
    fn mach_vm_allocate(t: Port, addr: *mut u64, size: u64, flags: i32) -> Kr;
    fn mach_vm_deallocate(t: Port, addr: u64, size: u64) -> Kr;
    fn mach_make_memory_entry_64(t: Port, size: *mut u64, off: u64, perm: i32, handle: *mut Port, parent: Port) -> Kr;
    fn mach_vm_map(t: Port, addr: *mut u64, size: u64, mask: u64, flags: i32, obj: Port, off: u64, copy: i32, cur: i32, max: i32, inh: u32) -> Kr;
    fn mach_port_deallocate(t: Port, name: Port) -> Kr;
    fn mach_msg(msg: *mut u8, option: i32, send_size: u32, rcv_size: u32, rcv_name: Port, timeout: u32, notify: Port) -> Kr;
}

fn me() -> Port { unsafe { mach_task_self() } }

#[repr(C)]
#[derive(Clone, Copy, Default)]
struct Desc { name: Port, pad1: u32, pad2: u16, disp: u8, ty: u8 }
#[repr(C)]
#[derive(Default)]
struct Msg { bits: u32, size: u32, remote: Port, local: Port, voucher: Port, id: i32, count: u32, d: [Desc; 2], trailer: [u64; 8] }

/// a page filled with BYTE; its address
fn page(at: Option<u64>, byte: u8) -> u64 {
    let mut a = at.unwrap_or(0);
    assert_eq!(unsafe { mach_vm_allocate(me(), &mut a, PAGE, if at.is_some() { 0 } else { 1 }) }, 0, "mach_vm_allocate");
    unsafe { std::ptr::write_bytes(a as *mut u8, byte, PAGE as usize) };
    a
}

fn entry(a: u64, perm: i32) -> Port {
    let (mut sz, mut h) = (PAGE, 0);
    assert_eq!(unsafe { mach_make_memory_entry_64(me(), &mut sz, a, perm, &mut h, 0) }, 0, "mach_make_memory_entry_64");
    h
}

const MANY: usize = 2000;

fn fds() -> usize { std::fs::read_dir("/dev/fd").map(|d| d.count()).unwrap_or(0) }

fn send(m: &mut Msg) {
    m.size = (28 + 12 * m.count) as u32;
    assert_eq!(unsafe { mach_msg(m as *mut Msg as *mut u8, 1, m.size, 0, 0, 0, 0) }, 0, "mach_msg send");
}

/// the maker: entries to the registered port, then wait for the receiver to close stdin
#[test]
#[ignore]
fn mementry860_maker() {
    let (mut ports, mut n) = (std::ptr::null_mut(), 0u32);
    assert_eq!(unsafe { mach_ports_lookup(me(), &mut ports, &mut n) }, 0);
    let to = unsafe { *ports };
    assert!(n >= 1 && to != 0, "no registered port");
    let mut m = Msg { bits: 0x8000_0000 | COPY_SEND as u32, remote: to, id: 860, ..Default::default() };
    let mode = std::env::var("INIX860_MODE").unwrap();
    if mode == "many" {
        let before = fds();
        for i in 0..MANY {
            let a = page(None, (i % 200 + 1) as u8);
            let e = entry(a, 3);
            assert_eq!(unsafe { mach_vm_deallocate(me(), a, PAGE) }, 0);
            let mut m = Msg { bits: 0x8000_0000 | COPY_SEND as u32, remote: to, id: 860, count: 1, ..Default::default() };
            m.d[0] = Desc { name: e, disp: MOVE_SEND, ..Default::default() };
            send(&mut m);
        }
        let mut b = Vec::new();
        let _ = std::io::stdin().read_to_end(&mut b);
        let mut after = fds();
        for _ in 0..100 {
            if after < before + 16 { break; }
            std::thread::sleep(std::time::Duration::from_millis(100));
            after = fds();
        }
        println!("INIX860FDS {before} {after}");
        return;
    }
    if mode == "share" {
        let a = page(None, 0xa1);
        let e1 = entry(a, 3);
        assert_eq!(unsafe { mach_vm_deallocate(me(), a, PAGE) }, 0);
        let b = page(Some(a), 0xb2);
        let e2 = entry(b, 3);
        assert_eq!(unsafe { mach_vm_deallocate(me(), b, PAGE) }, 0);
        m.count = 2;
        m.d = [Desc { name: e1, disp: MOVE_SEND, ..Default::default() }, Desc { name: e2, disp: MOVE_SEND, ..Default::default() }];
    } else {
        let a = page(None, 0xc3);
        let e = entry(a, 1 | MAP_MEM_VM_COPY);
        unsafe { std::ptr::write_bytes(a as *mut u8, 0xd4, PAGE as usize) };
        m.count = 1;
        m.d[0] = Desc { name: e, disp: COPY_SEND, ..Default::default() };
    }
    send(&mut m);
    let mut b = Vec::new();
    let _ = std::io::stdin().read_to_end(&mut b);
}

/// the receiver: register a port, start the maker, map what it sends; prints one "kr K byte B" per entry
#[test]
#[ignore]
fn mementry860_receiver() {
    let mut r = 0;
    assert_eq!(unsafe { mach_port_allocate(me(), RIGHT_RECEIVE, &mut r) }, 0);
    assert_eq!(unsafe { mach_port_insert_right(me(), r, r, MAKE_SEND) }, 0);
    assert_eq!(unsafe { mach_ports_register(me(), &r, 1) }, 0);
    let mut maker = Command::new(std::env::current_exe().unwrap()).args(["--exact", "mementry860_maker", "--ignored", "--nocapture", "-q"])
        .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    if std::env::var("INIX860_MODE").unwrap() == "many" {
        let (mut ok, mut first) = (0, String::new());
        for i in 0..MANY {
            let mut m = Msg::default();
            let kr = unsafe { mach_msg(&mut m as *mut Msg as *mut u8, 2 | 0x100, 0, std::mem::size_of::<Msg>() as u32, r, 30_000, 0) };
            if kr != 0 { first = format!("entry {i}: receive {kr:#x}"); break; }
            let mut a = 0u64;
            let k = unsafe { mach_vm_map(me(), &mut a, PAGE, 0, 1, m.d[0].name, 0, 0, 1, 1, 1) };
            let want = (i % 200 + 1) as u8;
            if k == 0 {
                let s = unsafe { std::slice::from_raw_parts(a as *const u8, PAGE as usize) };
                if s.iter().all(|&x| x == want) { ok += 1; } else if first.is_empty() { first = format!("entry {i}: byte {:#x} want {want:#x}", s[0]); }
                unsafe { mach_vm_deallocate(me(), a, PAGE) };
            } else if first.is_empty() { first = format!("entry {i}: kr {k}"); }
            unsafe { mach_port_deallocate(me(), m.d[0].name) };
        }
        drop(maker.stdin.take());
        let mut so = String::new();
        let _ = maker.stdout.take().unwrap().read_to_string(&mut so);
        let st = maker.wait().unwrap();
        let f = so.lines().find_map(|l| l.strip_prefix("INIX860FDS ")).unwrap_or("? ?");
        println!("INIX860 many {ok} ok{} fds {f} maker {}", if first.is_empty() { String::new() } else { format!(" ({first})") }, st.code().unwrap_or(-1));
        return;
    }
    let mut m = Msg::default();
    let kr = unsafe { mach_msg(&mut m as *mut Msg as *mut u8, 2 | 0x100, 0, std::mem::size_of::<Msg>() as u32, r, 120_000, 0) };
    let mut out = Vec::new();
    if kr != 0 { out.push(format!("receive {kr:#x}")); }
    for d in m.d.iter().take(if kr == 0 { m.count as usize } else { 0 }) {
        let mut a = 0u64;
        let k = unsafe { mach_vm_map(me(), &mut a, PAGE, 0, 1, d.name, 0, 0, 1, 1, 1) };
        if k != 0 { out.push(format!("kr {k}")); continue; }
        let s = unsafe { std::slice::from_raw_parts(a as *const u8, PAGE as usize) };
        let odd = s.iter().position(|&x| x != s[0]);
        out.push(format!("kr 0 byte {:#x}{}", s[0], odd.map(|i| format!(" differs at {i}")).unwrap_or_default()));
    }
    drop(maker.stdin.take());
    let st = maker.wait().unwrap();
    println!("INIX860 {} maker {}", out.join("; "), st.code().unwrap_or(-1));
}

fn run(mode: &str) -> String {
    let o = Command::new(std::env::current_exe().unwrap()).args(["--exact", "mementry860_receiver", "--ignored", "--nocapture", "-q"])
        .env("DXRUN_TASKTOKENS", "1").env("INIX860_MODE", mode).output().unwrap();
    let s = String::from_utf8_lossy(&o.stdout);
    s.lines().find_map(|l| l.strip_prefix("INIX860 ")).map(str::to_string)
        .unwrap_or_else(|| format!("no result (exit {:?}): {} {}", o.status.code(), s, String::from_utf8_lossy(&o.stderr)))
}

#[test]
fn memory_entry_share_outlives_its_range_in_another_task() {
    assert_eq!(run("share"), "kr 0 byte 0xa1; kr 0 byte 0xb2 maker 0");
}

/// "many N ok fds B A maker 0": every entry mapped with its bytes, and the maker's descriptors after (A) within 16 of before (B)
#[test]
fn memory_entry_descriptors_stay_bounded_over_2000_entries() {
    let r = run("many");
    println!("{r}");
    let w: Vec<&str> = r.split(' ').collect();
    let ok = w.len() == 8 && w[1] == "2000" && w[2] == "ok" && w[7] == "0"
        && matches!((w[4].parse::<usize>(), w[5].parse::<usize>()), (Ok(b), Ok(a)) if a < b + 16);
    assert!(ok, "{r}");
}

#[test]
fn memory_entry_snapshot_while_its_maker_holds_it() {
    assert_eq!(run("copy"), "kr 0 byte 0xc3 maker 0");
}
