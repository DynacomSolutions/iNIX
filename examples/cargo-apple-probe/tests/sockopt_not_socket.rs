//! 10.INIX-750: socket calls on a descriptor that is not a socket. libuv sets SO_OOBINLINE on node's stdout; when stdout is a pipe it
//! accepts only ENOTSOCK or EINVAL, and node's console.log failed with "open ENOSYS" under dxrun. Values: the Mac runner's (Mac oracle,
//! mac-oracle.json); one line per descriptor kind.
#![cfg(target_vendor = "apple")]
use std::os::fd::AsRawFd;

fn calls(fd: i32) -> String {
    let e = |r: i32| if r == 0 { "0".to_string() } else { std::io::Error::last_os_error().raw_os_error().unwrap().to_string() };
    let on: libc::c_int = 1;
    let set = e(unsafe { libc::setsockopt(fd, libc::SOL_SOCKET, libc::SO_OOBINLINE, &on as *const _ as *const _, 4) });
    let (mut v, mut l): (libc::c_int, libc::socklen_t) = (0, 4);
    let get = e(unsafe { libc::getsockopt(fd, libc::SOL_SOCKET, libc::SO_TYPE, &mut v as *mut _ as *mut _, &mut l) });
    let mut sa: libc::sockaddr_storage = unsafe { std::mem::zeroed() };
    let mut sl = std::mem::size_of_val(&sa) as libc::socklen_t;
    let name = e(unsafe { libc::getsockname(fd, &mut sa as *mut _ as *mut _, &mut sl) });
    let peer = e(unsafe { libc::getpeername(fd, &mut sa as *mut _ as *mut _, &mut sl) });
    format!("set {set} get {get} name {name} peer {peer}")
}

#[test]
fn socket_calls_on_descriptors_that_are_not_sockets() {
    let mut p = [0; 2];
    assert_eq!(unsafe { libc::pipe(p.as_mut_ptr()) }, 0);
    let path = std::env::temp_dir().join(format!("sockopt750-{}", std::process::id()));
    let f = std::fs::File::create(&path).unwrap();
    let null = std::fs::File::open("/dev/null").unwrap();
    let closed = { let g = std::fs::File::open("/dev/null").unwrap(); g.as_raw_fd() };
    let got = format!("pipe read: {} ; pipe write: {} ; file: {} ; /dev/null: {} ; closed: {}", calls(p[0]), calls(p[1]), calls(f.as_raw_fd()),
        calls(null.as_raw_fd()), calls(closed));
    let _ = std::fs::remove_file(&path);
    let want = "pipe read: set 38 get 38 name 38 peer 38 ; pipe write: set 38 get 38 name 38 peer 38 ; file: set 38 get 38 name 38 peer 38 ; \
                /dev/null: set 38 get 38 name 38 peer 38 ; closed: set 9 get 9 name 9 peer 9";
    assert_eq!(got, want);
}
