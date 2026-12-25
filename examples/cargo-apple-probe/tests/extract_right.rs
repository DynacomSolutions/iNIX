//! 10.INIX-844: mach_port_extract_right (MIG 3215) on this task's own port, for each disposition callers use. R3 run 41: 33 calls in 5
//! processes, all unimplemented under dxrun; SpringBoard's BaseBoard -[_BSActionResponder action_encode:] trapped, and InputUI's
//! CoreAnimation commit asserted, right after one (MACH_MSG_TYPE_MAKE_SEND_ONCE). Values: the Mac runner's (Mac oracle, mac-oracle.json).
//! Only the cases that differ are printed, so the oracle's log tail keeps all of them.
#![cfg(target_vendor = "apple")]

type Kr = i32;
type Port = u32;
const RIGHT_SEND: u32 = 0;
const RIGHT_RECEIVE: u32 = 1;
const RIGHT_SEND_ONCE: u32 = 2;
const RIGHT_DEAD_NAME: u32 = 4;
const MOVE_RECEIVE: u32 = 16;
const MOVE_SEND: u32 = 17;
const MOVE_SEND_ONCE: u32 = 18;
const COPY_SEND: u32 = 19;
const MAKE_SEND: u32 = 20;
const MAKE_SEND_ONCE: u32 = 21;
const DISPS: [(&str, u32); 5] = [("mso", MAKE_SEND_ONCE), ("ms", MAKE_SEND), ("cs", COPY_SEND), ("mvs", MOVE_SEND), ("mvr", MOVE_RECEIVE)];

extern "C" {
    fn mach_task_self() -> Port;
    fn mach_host_self() -> Port;
    fn mach_port_allocate(t: Port, right: u32, name: *mut Port) -> Kr;
    fn mach_port_insert_right(t: Port, name: Port, poly: Port, poly_poly: u32) -> Kr;
    fn mach_port_extract_right(t: Port, name: Port, msgt: u32, poly: *mut Port, poly_poly: *mut u32) -> Kr;
    fn mach_port_get_refs(t: Port, name: Port, right: u32, refs: *mut u32) -> Kr;
    fn mach_port_mod_refs(t: Port, name: Port, right: u32, delta: i32) -> Kr;
    fn mach_port_type(t: Port, name: Port, ty: *mut u32) -> Kr;
}

fn me() -> Port { unsafe { mach_task_self() } }
fn refs(name: Port, right: u32) -> String { let mut r = 0; let k = unsafe { mach_port_get_refs(me(), name, right, &mut r) }; if k == 0 { r.to_string() } else { format!("k{k}") } }
fn ty(name: Port) -> String { let mut t = 0; let k = unsafe { mach_port_type(me(), name, &mut t) }; if k == 0 { format!("{t:#x}") } else { format!("k{k}") } }

/// extract D from NAME; kr, whether the name back is NAME, its type, NAME's type after, and the send, receive, send-once and dead-name refs
/// of NAME and of the name back
fn one(name: Port, d: u32) -> String {
    let (mut poly, mut pp) = (0u32, 0u32);
    let kr = unsafe { mach_port_extract_right(me(), name, d, &mut poly, &mut pp) };
    let mut s = format!("kr {kr}");
    if kr == 0 {
        s += &format!(" same {} t {pp:#x} type {} S {} R {} SO {} D {}", (poly == name) as i32, ty(name), refs(name, RIGHT_SEND), refs(name, RIGHT_RECEIVE),
            refs(name, RIGHT_SEND_ONCE), refs(name, RIGHT_DEAD_NAME));
        if poly != name { s += &format!(" | back type {} S {} R {} SO {}", ty(poly), refs(poly, RIGHT_SEND), refs(poly, RIGHT_RECEIVE), refs(poly, RIGHT_SEND_ONCE)); }
    }
    s
}

fn port(send: bool) -> Port {
    let mut n = 0;
    assert_eq!(unsafe { mach_port_allocate(me(), RIGHT_RECEIVE, &mut n) }, 0);
    if send { assert_eq!(unsafe { mach_port_insert_right(me(), n, n, MAKE_SEND) }, 0); }
    n
}

fn send_refs(name: Port) -> u32 { let mut r = 0; unsafe { mach_port_get_refs(me(), name, RIGHT_SEND, &mut r) }; r }

/// Each case on a fresh name from MAKE. WANT: per disposition, the Mac's line; ALT: where dxrun differs by design (doc), its line.
/// dxrun keeps send-once rights under the port's name, and a receive right moved back keeps its name: ALT
fn check(what: &str, make: impl Fn() -> Port, want: [&str; 5], alt: [Option<&str>; 5]) {
    let mut bad = Vec::new();
    for (i, &(n, d)) in DISPS.iter().enumerate() {
        let got = one(make(), d);
        if got != want[i] && Some(got.as_str()) != alt[i] { bad.push(format!("{n}: {got}")); }
    }
    assert!(bad.is_empty(), "{what}: {}", bad.join(" ; "));
}

#[test]
fn extract_right_from_a_receive_right() {
    check("a receive right", || port(false), [
        "kr 0 same 0 t 0x12 type 0x20000 S 0 R 1 SO 0 D 0 | back type 0x40000 S 0 R 0 SO 1",
        "kr 0 same 1 t 0x11 type 0x30000 S 1 R 1 SO 0 D 0",
        "kr 17",
        "kr 17",
        "kr 0 same 0 t 0x10 type k15 S k15 R k15 SO k15 D k15 | back type 0x20000 S 0 R 1 SO 0",
    ], [Some("kr 0 same 1 t 0x12 type 0x60000 S 0 R 1 SO 1 D 0"), None, None, None, Some("kr 0 same 1 t 0x10 type 0x20000 S 0 R 1 SO 0 D 0")]);
}

#[test]
fn extract_right_from_a_receive_and_send_right() {
    check("a receive and a send right", || port(true), [
        "kr 0 same 0 t 0x12 type 0x30000 S 1 R 1 SO 0 D 0 | back type 0x40000 S 0 R 0 SO 1",
        "kr 0 same 1 t 0x11 type 0x30000 S 2 R 1 SO 0 D 0",
        "kr 0 same 1 t 0x11 type 0x30000 S 2 R 1 SO 0 D 0",
        "kr 0 same 1 t 0x11 type 0x30000 S 1 R 1 SO 0 D 0",
        "kr 0 same 1 t 0x10 type 0x30000 S 1 R 1 SO 0 D 0",
    ], [Some("kr 0 same 1 t 0x12 type 0x70000 S 1 R 1 SO 1 D 0"), None, None, None, None]);
}

#[test]
fn extract_right_from_a_send_right() {
    // the host port, a send right only; mach_host_self adds a reference, so the count is taken as a change
    let mut bad = Vec::new();
    for (n, d, want) in [("mso", MAKE_SEND_ONCE, "kr 17"), ("ms", MAKE_SEND, "kr 17"), ("cs", COPY_SEND, "kr 0 same 1 t 0x11 type 0x10000 +2"),
                         ("mvs", MOVE_SEND, "kr 0 same 1 t 0x11 type 0x10000 +1"), ("mvr", MOVE_RECEIVE, "kr 17")] {
        let h = unsafe { mach_host_self() };
        let before = send_refs(h) - 1;
        let h = unsafe { mach_host_self() };
        let (mut poly, mut pp) = (0u32, 0u32);
        let kr = unsafe { mach_port_extract_right(me(), h, d, &mut poly, &mut pp) };
        let got = if kr == 0 { format!("kr 0 same {} t {pp:#x} type {} +{}", (poly == h) as i32, ty(h), send_refs(h) as i64 - before as i64 - 1) } else { format!("kr {kr}") };
        if got != want { bad.push(format!("{n}: {got}")); }
    }
    assert!(bad.is_empty(), "a send right: {}", bad.join(" ; "));
}

#[test]
fn extract_right_from_a_dead_name() {
    let dead = || { let n = port(true); assert_eq!(unsafe { mach_port_mod_refs(me(), n, RIGHT_RECEIVE, -1) }, 0); n };
    // a moved dead name is freed. dxrun reuses a freed name at once (no generation number), so it may already hold another right
    let mut bad = Vec::new();
    for (i, &(n, d)) in DISPS.iter().enumerate() {
        let got = one(dead(), d);
        let ok = match i {
            0 | 1 | 4 => got == "kr 17",
            2 => got == "kr 0 same 0 t 0x11 type 0x100000 S 0 R 0 SO 0 D 1 | back type 0x100000 S 1 R k15 SO 1",
            _ => got.starts_with("kr 0 same 0 t 0x11 type ") && got.ends_with(" | back type 0x100000 S 1 R k15 SO 1") && !got.contains("D 1"),
        };
        if !ok { bad.push(format!("{n}: {got}")); }
    }
    // 10.INIX-955: MOVE_SEND_ONCE on a dead name returns MACH_PORT_DEAD (polyPoly MOVE_SEND_ONCE, 0x12) and consumes one uref
    let got_mvso = one(dead(), MOVE_SEND_ONCE);
    if !(got_mvso.starts_with("kr 0 same 0 t 0x12 type ") && got_mvso.ends_with(" | back type 0x100000 S 1 R k15 SO 1") && !got_mvso.contains("D 1")) {
        bad.push(format!("mvso: {got_mvso}"));
    }
    assert!(bad.is_empty(), "a dead name: {}", bad.join(" ; "));
}

#[test]
fn extract_right_from_no_name() {
    check("no name", || 0x1234_5678, ["kr 15"; 5], [None; 5]);
}
