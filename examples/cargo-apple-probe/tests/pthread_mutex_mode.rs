//! 10.INIX-750: which pthread mutexes are ulock mutexes, and what a condition variable does with them. libpthread takes its default
//! (ulock or psynch for a plain mutex) from bsdthread_register's registration data, which the kernel (here dxrun) writes. A condition
//! variable takes the mode of the first mutex it is waited with ('CONE' psynch, 'CONF' ulock); waited with a mutex of the other mode, it
//! aborts: "BUG IN LIBPTHREAD: Mixed ulock and psych condvar use" (brk 0xb001). Node 22's `node -e 0` died that way under dxrun.
//! Values: the Mac runner's (Mac oracle run 43694464573, mac-oracle.json); 10.INIX-847 was a duplicate of this fix (10.INIX-750).
#![cfg(target_vendor = "apple")]
use std::mem::MaybeUninit;

type M = libc::pthread_mutex_t;
type C = libc::pthread_cond_t;

fn words(p: *const u8) -> (u32, u32) { unsafe { (*(p as *const u32), *(p.add(12) as *const u32)) } }
fn tag(v: u32) -> String { let b = v.to_le_bytes(); if b.iter().all(|c| c.is_ascii_uppercase()) { String::from_utf8(b.iter().rev().copied().collect()).unwrap() } else { format!("{v:#x}") } }

/// a mutex made with ATTR (type, policy) or the static initialiser; after one lock and unlock: its signature and whether it is ulock
fn mutex(kind: &str) -> Box<M> {
    let mut m: Box<M> = Box::new(unsafe { MaybeUninit::zeroed().assume_init() });
    unsafe {
        if kind == "static" { *m = libc::PTHREAD_MUTEX_INITIALIZER; }
        else {
            let mut a = MaybeUninit::<libc::pthread_mutexattr_t>::uninit();
            libc::pthread_mutexattr_init(a.as_mut_ptr());
            match kind {
                "errorcheck" => { libc::pthread_mutexattr_settype(a.as_mut_ptr(), libc::PTHREAD_MUTEX_ERRORCHECK); }
                "recursive" => { libc::pthread_mutexattr_settype(a.as_mut_ptr(), libc::PTHREAD_MUTEX_RECURSIVE); }
                "fairshare" => { pthread_mutexattr_setpolicy_np(a.as_mut_ptr(), 1); }
                "firstfit" => { pthread_mutexattr_setpolicy_np(a.as_mut_ptr(), 3); }
                _ => {}
            }
            assert_eq!(libc::pthread_mutex_init(&mut *m, a.as_ptr()), 0);
        }
        libc::pthread_mutex_lock(&mut *m); libc::pthread_mutex_unlock(&mut *m);
    }
    m
}
extern "C" { fn pthread_mutexattr_setpolicy_np(a: *mut libc::pthread_mutexattr_t, p: libc::c_int) -> libc::c_int; }

const KINDS: [&str; 6] = ["default", "static", "errorcheck", "recursive", "fairshare", "firstfit"];

fn wait_once(c: *mut C, m: *mut M) -> i32 {
    let ts = libc::timespec { tv_sec: 0, tv_nsec: 1_000_000 };
    unsafe { libc::pthread_mutex_lock(m); let r = libc::pthread_cond_timedwait_relative_np(c, m, &ts); libc::pthread_mutex_unlock(m); r }
}

#[test]
fn pthread_mutex_modes() {
    let l: Vec<String> = KINDS.iter().map(|k| {
        let m = mutex(k);
        let (sig, opts) = words(&*m as *const M as *const u8);
        let mut c: C = libc::PTHREAD_COND_INITIALIZER;
        let r = wait_once(&mut c, &*m as *const M as *mut M);
        format!("{k}: {} ulock {} cond {} r {r}", tag(sig), (opts >> 14) & 1, tag(words(&c as *const C as *const u8).0))
    }).collect();
    // Mac run 43694464573: every kind is a psynch mutex (mutex_default_policy 0, first fit), so every condition variable is 'CONE'
    assert_eq!(l.join(" ; "), "default: MUTZ ulock 0 cond CONE r 60 ; static: MUTZ ulock 0 cond CONE r 60 ; errorcheck: MUTX ulock 0 cond CONE r 60 ; \
        recursive: MUTX ulock 0 cond CONE r 60 ; fairshare: MUTZ ulock 0 cond CONE r 60 ; firstfit: MUTZ ulock 0 cond CONE r 60");
}

#[test]
fn pthread_cond_with_two_mutex_kinds() {
    // in a child (it may abort): one condition variable waited with a default mutex, then with each other kind
    if let Ok(k) = std::env::var("INIX847_MIXED") {
        let a = mutex("default"); let b = mutex(&k);
        let mut c: C = libc::PTHREAD_COND_INITIALIZER;
        wait_once(&mut c, &*a as *const M as *mut M);
        wait_once(&mut c, &*b as *const M as *mut M);
        std::process::exit(0);
    }
    let exe = std::env::current_exe().unwrap();
    let l: Vec<String> = KINDS[1..].iter().map(|k| {
        let st = std::process::Command::new(&exe).args(["--exact", "pthread_cond_with_two_mutex_kinds", "--nocapture", "-q"])
            .env("INIX847_MIXED", k).stdout(std::process::Stdio::null()).stderr(std::process::Stdio::null()).status().unwrap();
        use std::os::unix::process::ExitStatusExt;
        format!("{k}: {}", st.code().map(|c| format!("exit {c}")).unwrap_or_else(|| format!("signal {}", st.signal().unwrap_or(0))))
    }).collect();
    // Mac run 43694464573: no mix, no abort
    assert_eq!(l.join(" ; "), "static: exit 0 ; errorcheck: exit 0 ; recursive: exit 0 ; fairshare: exit 0 ; firstfit: exit 0");
}
