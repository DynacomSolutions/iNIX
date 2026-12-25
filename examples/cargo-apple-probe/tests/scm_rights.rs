//! 10.INIX-833: sendmsg and recvmsg with SCM_RIGHTS on a socketpair, as Node's IPC channel (child_process.fork, libuv ipc pipes) uses
//! them: every message is read with recvmsg, and handles travel as SCM_RIGHTS. dxrun answered both calls with ENOSYS (78) on a socketpair
//! without DXRUN_NET, so a forked Node child never got a message.
use std::os::fd::AsRawFd;
use std::os::unix::net::UnixStream;
use std::sync::Mutex;

// the tests share descriptor numbers and the process's descriptor table, so they run one at a time
static SERIAL: Mutex<()> = Mutex::new(());

fn pipe() -> (i32, i32) {
    let mut f = [0; 2];
    assert_eq!(unsafe { libc::pipe(f.as_mut_ptr()) }, 0);
    (f[0], f[1])
}

fn errno() -> i32 {
    std::io::Error::last_os_error().raw_os_error().unwrap()
}

/// sendmsg one data byte with FDS as SCM_RIGHTS
fn send_fds(sock: i32, byte: u8, fds: &[i32]) -> isize {
    let mut data = [byte];
    let mut iov = libc::iovec { iov_base: data.as_mut_ptr().cast(), iov_len: 1 };
    let space = unsafe { libc::CMSG_SPACE((fds.len() * 4) as u32) } as usize;
    let mut ctl = vec![0u8; space.max(1)];
    let mut m: libc::msghdr = unsafe { std::mem::zeroed() };
    m.msg_iov = &mut iov;
    m.msg_iovlen = 1;
    if !fds.is_empty() {
        m.msg_control = ctl.as_mut_ptr().cast();
        m.msg_controllen = space as _;
        unsafe {
            let c = libc::CMSG_FIRSTHDR(&m);
            (*c).cmsg_level = libc::SOL_SOCKET;
            (*c).cmsg_type = libc::SCM_RIGHTS;
            (*c).cmsg_len = libc::CMSG_LEN((fds.len() * 4) as u32) as _;
            std::ptr::copy_nonoverlapping(fds.as_ptr(), libc::CMSG_DATA(c).cast::<i32>(), fds.len());
        }
    }
    unsafe { libc::sendmsg(sock, &m, 0) }
}

/// recvmsg into a control buffer of CTL bytes: (result, data byte, received fds, msg_flags)
fn recv_fds(sock: i32, ctl_len: usize, flags: i32) -> (isize, u8, Vec<i32>, i32) {
    let mut data = [0u8];
    let mut iov = libc::iovec { iov_base: data.as_mut_ptr().cast(), iov_len: 1 };
    let mut ctl = vec![0u8; ctl_len.max(1)];
    let mut m: libc::msghdr = unsafe { std::mem::zeroed() };
    m.msg_iov = &mut iov;
    m.msg_iovlen = 1;
    if ctl_len > 0 {
        m.msg_control = ctl.as_mut_ptr().cast();
        m.msg_controllen = ctl_len as _;
    }
    let n = unsafe { libc::recvmsg(sock, &mut m, flags) };
    let mut fds = Vec::new();
    if n >= 0 && ctl_len > 0 {
        // only the bytes the kernel returned, and never past the buffer: XNU keeps the full cmsg_len in a truncated message
        let end = (m.msg_controllen as usize).min(ctl_len);
        let base = ctl.as_ptr() as usize;
        unsafe {
            let mut c = libc::CMSG_FIRSTHDR(&m);
            while !c.is_null() && (c as usize) + 12 <= base + end {
                if (*c).cmsg_level == libc::SOL_SOCKET && (*c).cmsg_type == libc::SCM_RIGHTS {
                    let data = libc::CMSG_DATA(c) as usize;
                    let stop = ((c as usize) + (*c).cmsg_len as usize).min(base + end);
                    let mut p = data;
                    while p + 4 <= stop {
                        fds.push(*(p as *const i32));
                        p += 4;
                    }
                }
                if (c as usize) + ((*c).cmsg_len as usize) >= base + end {
                    break;
                }
                c = libc::CMSG_NXTHDR(&m, c);
            }
        }
    }
    (n, data[0], fds, m.msg_flags)
}

#[test]
fn scm_rights_passes_a_working_descriptor_over_a_socketpair() {
    let _g = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    let (a, b) = UnixStream::pair().unwrap();
    let (rd, wr) = pipe();
    assert_eq!(send_fds(a.as_raw_fd(), b'h', &[rd]), 1, "sendmsg: {}", std::io::Error::last_os_error());
    let (n, byte, fds, flags) = recv_fds(b.as_raw_fd(), 64, 0);
    assert_eq!((n, byte, fds.len(), flags & libc::MSG_CTRUNC), (1, b'h', 1, 0), "recvmsg: {}", std::io::Error::last_os_error());
    let got = fds[0];
    assert_ne!(got, rd, "a new descriptor number");
    // XNU: a descriptor received with SCM_RIGHTS has no close-on-exec flag
    assert_eq!(unsafe { libc::fcntl(got, libc::F_GETFD) } & libc::FD_CLOEXEC, 0, "FD_CLOEXEC on the received descriptor");
    assert_eq!(unsafe { libc::write(wr, b"pipe".as_ptr().cast(), 4) }, 4);
    let mut buf = [0u8; 8];
    assert_eq!(unsafe { libc::read(got, buf.as_mut_ptr().cast(), 8) }, 4, "read through the received descriptor");
    assert_eq!(&buf[..4], b"pipe");
    unsafe {
        libc::close(rd);
        libc::close(wr);
        libc::close(got);
    }
}

#[test]
fn scm_rights_two_descriptors_and_plain_messages() {
    let _g = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    let (a, b) = UnixStream::pair().unwrap();
    let (r1, w1) = pipe();
    let (r2, w2) = pipe();
    assert_eq!(send_fds(a.as_raw_fd(), b'2', &[r1, w2]), 1);
    assert_eq!(send_fds(a.as_raw_fd(), b'p', &[]), 1, "sendmsg without control");
    let (n, byte, fds, _) = recv_fds(b.as_raw_fd(), 64, 0);
    assert_eq!((n, byte, fds.len()), (1, b'2', 2));
    assert_eq!(unsafe { libc::write(w1, b"x".as_ptr().cast(), 1) }, 1);
    let mut c = [0u8];
    assert_eq!(unsafe { libc::read(fds[0], c.as_mut_ptr().cast(), 1) }, 1, "first received descriptor reads pipe 1");
    assert_eq!(unsafe { libc::write(fds[1], b"y".as_ptr().cast(), 1) }, 1);
    assert_eq!(unsafe { libc::read(r2, c.as_mut_ptr().cast(), 1) }, 1, "second received descriptor writes pipe 2");
    assert_eq!(c[0], b'y');
    // a plain message read with recvmsg and no control buffer, as libuv reads every IPC message
    let (n, byte, fds2, flags) = recv_fds(b.as_raw_fd(), 0, 0);
    assert_eq!((n, byte, fds2.len(), flags), (1, b'p', 0, 0));
    // nothing left: EAGAIN with MSG_DONTWAIT
    let (n, _, _, _) = recv_fds(b.as_raw_fd(), 64, libc::MSG_DONTWAIT);
    assert_eq!((n, errno()), (-1, libc::EAGAIN));
    for f in [r1, w1, r2, w2, fds[0], fds[1]] {
        unsafe { libc::close(f) };
    }
}

/// the descriptors open in this process that refer to one of `ends` (same device and inode; the two ends of a pipe may or may not share
/// an inode). Other threads of the test harness may open and close descriptors at any time, so a count of every open descriptor is not exact.
fn fds_on(ends: &[i32]) -> usize {
    let id = |f: i32| -> Option<(u64, u64)> {
        let mut st: libc::stat = unsafe { std::mem::zeroed() };
        (unsafe { libc::fstat(f, &mut st) } == 0).then(|| (st.st_dev as u64, st.st_ino as u64))
    };
    let want: Vec<(u64, u64)> = ends.iter().map(|&f| id(f).expect("fstat of the pipe")).collect();
    (0..1024).filter(|&x| id(x).is_some_and(|i| want.contains(&i))).count()
}

#[test]
fn scm_rights_into_a_control_buffer_too_small_keeps_what_does_not_fit_open() {
    let _g = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    let (a, b) = UnixStream::pair().unwrap();
    let (rd, wr) = pipe();
    let before = fds_on(&[rd, wr]);
    assert_eq!(send_fds(a.as_raw_fd(), b's', &[rd, wr]), 1);
    // room for the header and one descriptor only
    let small = unsafe { libc::CMSG_LEN(4) } as usize;
    let mut data = [0u8];
    let mut iov = libc::iovec { iov_base: data.as_mut_ptr().cast(), iov_len: 1 };
    let mut ctl = vec![0u8; small];
    let mut m: libc::msghdr = unsafe { std::mem::zeroed() };
    m.msg_iov = &mut iov;
    m.msg_iovlen = 1;
    m.msg_control = ctl.as_mut_ptr().cast();
    m.msg_controllen = small as _;
    let n = unsafe { libc::recvmsg(b.as_raw_fd(), &mut m, 0) };
    assert_eq!((n, data[0]), (1, b's'), "recvmsg: {}", std::io::Error::last_os_error());
    assert_ne!(m.msg_flags & libc::MSG_CTRUNC, 0, "MSG_CTRUNC (flags {:#x})", m.msg_flags);
    let got = m.msg_controllen as usize;
    assert!(got >= 12 && got <= small, "msg_controllen {got} (buffer {small})");
    let (len, lvl, ty) = (u32::from_ne_bytes(ctl[0..4].try_into().unwrap()), i32::from_ne_bytes(ctl[4..8].try_into().unwrap()), i32::from_ne_bytes(ctl[8..12].try_into().unwrap()));
    // XNU keeps the full length of the message that was cut
    assert_eq!((len, lvl, ty), (unsafe { libc::CMSG_LEN(8) }, libc::SOL_SOCKET, libc::SCM_RIGHTS), "(cmsg_len, cmsg_level, cmsg_type)");
    let delivered: Vec<i32> = ctl[12..got].chunks_exact(4).map(|c| i32::from_ne_bytes(c.try_into().unwrap())).collect();
    assert!(delivered.len() <= 1, "{} descriptors in a buffer with room for one", delivered.len());
    for &f in &delivered {
        assert!(unsafe { libc::fcntl(f, libc::F_GETFD) } >= 0, "delivered descriptor {f} is not open");
        unsafe { libc::close(f) };
    }
    // XNU: the descriptor that did not fit stays open in the process
    assert_eq!(fds_on(&[rd, wr]), before + 1, "descriptors on the pipe after a truncated SCM_RIGHTS ({} delivered, then closed)", delivered.len());
    unsafe {
        libc::close(rd);
        libc::close(wr);
    }
}
