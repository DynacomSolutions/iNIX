//! 10.INIX-750: many psynch objects over a process's life. Node's libuv makes and destroys condition variables and errorcheck mutexes by the
//! thousand, and every timed wait goes to the kernel (psynch_cvwait). dxrun kept a slot for every object it had seen and stopped the process
//! (dx_fatal "more than 256 contended objects") at the 257th.
use std::mem::MaybeUninit;

extern "C" {
    fn pthread_cond_timedwait_relative_np(cond: *mut libc::pthread_cond_t, mutex: *mut libc::pthread_mutex_t, rel: *const libc::timespec) -> libc::c_int;
}

struct Pair {
    m: libc::pthread_mutex_t,
    c: libc::pthread_cond_t,
}

#[test]
fn ten_thousand_condition_variables_each_wait_once() {
    const N: usize = 10_000;
    let mut attr = MaybeUninit::<libc::pthread_mutexattr_t>::uninit();
    unsafe {
        assert_eq!(libc::pthread_mutexattr_init(attr.as_mut_ptr()), 0);
        assert_eq!(libc::pthread_mutexattr_settype(attr.as_mut_ptr(), libc::PTHREAD_MUTEX_ERRORCHECK), 0);
    }
    // all alive together, so every one has its own address
    let mut pairs: Vec<Box<MaybeUninit<Pair>>> = (0..N).map(|_| Box::new(MaybeUninit::uninit())).collect();
    let rel = libc::timespec { tv_sec: 0, tv_nsec: 1 };
    for (i, b) in pairs.iter_mut().enumerate() {
        let p = b.as_mut_ptr();
        unsafe {
            let (m, c) = (std::ptr::addr_of_mut!((*p).m), std::ptr::addr_of_mut!((*p).c));
            assert_eq!(libc::pthread_mutex_init(m, attr.as_ptr()), 0);
            assert_eq!(libc::pthread_cond_init(c, std::ptr::null()), 0);
            assert_eq!(libc::pthread_mutex_lock(m), 0);
            let r = pthread_cond_timedwait_relative_np(c, m, &rel);
            assert!(r == libc::ETIMEDOUT || r == 0, "timed wait {i}: {r}");
            assert_eq!(libc::pthread_mutex_unlock(m), 0);
        }
    }
    for b in pairs.iter_mut() {
        let p = b.as_mut_ptr();
        unsafe {
            assert_eq!(libc::pthread_cond_destroy(std::ptr::addr_of_mut!((*p).c)), 0);
            assert_eq!(libc::pthread_mutex_destroy(std::ptr::addr_of_mut!((*p).m)), 0);
        }
    }
    unsafe { libc::pthread_mutexattr_destroy(attr.as_mut_ptr()) };
}

/// 10.INIX-750: the mutex policy the kernel gives libpthread (bsdthread_register's mutex_default_policy, also sysctl
/// kern.pthread_mutex_default_policy). With 0 a default mutex is a first-fit psynch one; ULOCK (0x100) makes it a ulock one, and then libpthread
/// traps when a condition variable sees both kinds (Node's libuv: errorcheck mutexes, then uv_cond_destroy with a default one). The options
/// word of a pthread_mutex_t is at offset 12; bit 0x4000 marks a ulock mutex.
#[test]
fn default_mutex_policy_is_first_fit_psynch() {
    let mut pol: u32 = 0xdead;
    let mut len = std::mem::size_of::<u32>();
    let name = std::ffi::CString::new("kern.pthread_mutex_default_policy").unwrap();
    let r = unsafe { libc::sysctlbyname(name.as_ptr(), (&mut pol as *mut u32).cast(), &mut len, std::ptr::null_mut(), 0) };
    let errno = std::io::Error::last_os_error();
    let mut m = MaybeUninit::<libc::pthread_mutex_t>::uninit();
    assert_eq!(unsafe { libc::pthread_mutex_init(m.as_mut_ptr(), std::ptr::null()) }, 0);
    // contend it once from this thread's view: lock and unlock, so the options are final
    unsafe { libc::pthread_mutex_lock(m.as_mut_ptr()); libc::pthread_mutex_unlock(m.as_mut_ptr()); }
    let words = unsafe { std::slice::from_raw_parts(m.as_ptr().cast::<u32>(), 4) };
    let (sig, opts) = (words[0], words[3]);
    unsafe { libc::pthread_mutex_destroy(m.as_mut_ptr()) };
    let seen = format!("sysctl rc {r} ({errno}) policy {pol:#x}; default mutex sig {sig:#x} options {opts:#x}");
    assert_eq!((r, pol), (0, 0), "{seen}");
    assert_eq!(opts & 0x4000, 0, "default mutex is a ulock one: {seen}");
}

struct Obj {
    m: libc::pthread_mutex_t,
    c: libc::pthread_cond_t,
    flag: bool,
}
struct P(*mut Obj);
unsafe impl Send for P {}

/// one real contention of OBJ: a thread waits on its condition variable under its mutex until the flag is set; this thread sets the flag and
/// signals. The waiter must wake exactly for that (it sees the flag, clears it) within 20 s: no lost wake-up, no hang.
fn contend(o: *mut Obj, i: usize, round: u32) {
    let (tx, rx) = std::sync::mpsc::channel();
    let p = P(o);
    let (rtx, rrx) = std::sync::mpsc::channel();
    let t = std::thread::spawn(move || {
        let p = p;
        unsafe {
            let o = p.0;
            libc::pthread_mutex_lock(std::ptr::addr_of_mut!((*o).m));
            rtx.send(()).unwrap();
            let mut waits = 0;
            while !(*o).flag {
                libc::pthread_cond_wait(std::ptr::addr_of_mut!((*o).c), std::ptr::addr_of_mut!((*o).m));
                waits += 1;
            }
            (*o).flag = false;
            libc::pthread_mutex_unlock(std::ptr::addr_of_mut!((*o).m));
            tx.send(waits).unwrap();
        }
    });
    rrx.recv().unwrap();
    unsafe {
        // the waiter holds the mutex until it sleeps in pthread_cond_wait: this lock contends with it
        libc::pthread_mutex_lock(std::ptr::addr_of_mut!((*o).m));
        (*o).flag = true;
        libc::pthread_cond_signal(std::ptr::addr_of_mut!((*o).c));
        libc::pthread_mutex_unlock(std::ptr::addr_of_mut!((*o).m));
    }
    let waits = rx.recv_timeout(std::time::Duration::from_secs(20)).unwrap_or_else(|_| panic!("object {i} round {round}: the waiter was not woken"));
    t.join().unwrap();
    assert!(waits >= 1, "object {i} round {round}: the waiter never waited");
    assert!(unsafe { !(*o).flag }, "object {i} round {round}");
}

/// 10.INIX-750: dxrun's psynch table reuses slots. 320 long-lived mutex and condition-variable pairs (errorcheck mutexes: always psynch) are each
/// contended once, more than the table's 256 slots, so the first ones' slots are taken over; then every one is contended again and must still wake
/// correctly.
#[test]
fn long_lived_objects_contended_again_after_their_slots_are_reused() {
    const N: usize = 320;
    let mut attr = MaybeUninit::<libc::pthread_mutexattr_t>::uninit();
    unsafe {
        assert_eq!(libc::pthread_mutexattr_init(attr.as_mut_ptr()), 0);
        assert_eq!(libc::pthread_mutexattr_settype(attr.as_mut_ptr(), libc::PTHREAD_MUTEX_ERRORCHECK), 0);
    }
    let objs: Vec<*mut Obj> = (0..N)
        .map(|_| {
            let o = Box::into_raw(Box::new(MaybeUninit::<Obj>::uninit())).cast::<Obj>();
            unsafe {
                assert_eq!(libc::pthread_mutex_init(std::ptr::addr_of_mut!((*o).m), attr.as_ptr()), 0);
                assert_eq!(libc::pthread_cond_init(std::ptr::addr_of_mut!((*o).c), std::ptr::null()), 0);
                std::ptr::addr_of_mut!((*o).flag).write(false);
            }
            o
        })
        .collect();
    for round in 0..2 {
        for (i, &o) in objs.iter().enumerate() {
            contend(o, i, round);
        }
    }
    for o in objs {
        unsafe {
            assert_eq!(libc::pthread_cond_destroy(std::ptr::addr_of_mut!((*o).c)), 0);
            assert_eq!(libc::pthread_mutex_destroy(std::ptr::addr_of_mut!((*o).m)), 0);
            drop(Box::from_raw(o.cast::<MaybeUninit<Obj>>()));
        }
    }
}
