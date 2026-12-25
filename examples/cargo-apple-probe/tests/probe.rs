//! 10.INIX-744: integration tests. The same names and outcomes are expected under dxrun on Linux and on a Mac.
use cargo_apple_probe::*;

#[test]
fn c_dependency_hash() {
    assert_eq!(fnv1a(""), 0xcbf29ce484222325);
    assert_eq!(fnv1a("iNIX"), {
        let mut h: u64 = 0xcbf29ce484222325;
        for b in "iNIX".bytes() {
            h ^= b as u64;
            h = h.wrapping_mul(0x100000001b3);
        }
        h
    });
}

#[test]
fn cxx_dependency_libcxx() {
    assert_eq!(cxx_words("the cat and the hat"), (5, 4));
    assert_eq!(cxx_words(""), (0, 0));
}

#[test]
fn c_and_rust_agree_on_platform() {
    assert_eq!(c_platform(), rust_platform());
    assert_eq!(c_platform() != 0, cfg!(target_vendor = "apple"));
}

#[test]
fn tokio_current_thread_channel() {
    let rt = tokio::runtime::Builder::new_current_thread().enable_time().build().unwrap();
    assert_eq!(rt.block_on(channel_sum(4, 1000)), 499500);
}

#[test]
fn tokio_multi_thread_channel() {
    let rt = tokio::runtime::Builder::new_multi_thread().worker_threads(4).enable_time().build().unwrap();
    assert_eq!(rt.block_on(channel_sum(16, 100_000)), 4_999_950_000);
}

#[tokio::test]
async fn tokio_timer_and_join() {
    let start = std::time::Instant::now();
    let a = tokio::spawn(async { tokio::time::sleep(std::time::Duration::from_millis(50)).await; 1 });
    let b = tokio::task::spawn_blocking(|| 2);
    assert_eq!(a.await.unwrap() + b.await.unwrap(), 3);
    assert!(start.elapsed() >= std::time::Duration::from_millis(50));
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn tokio_timeout_fires() {
    let r = tokio::time::timeout(std::time::Duration::from_millis(20), std::future::pending::<()>()).await;
    assert!(r.is_err());
}

#[test]
fn std_threads_and_files() {
    let dir = std::env::temp_dir().join(format!("cargo-apple-probe-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let hs: Vec<_> = (0..8)
        .map(|i| {
            let p = dir.join(format!("{i}.txt"));
            std::thread::spawn(move || {
                std::fs::write(&p, i.to_string()).unwrap();
                std::fs::read_to_string(&p).unwrap().parse::<u32>().unwrap()
            })
        })
        .collect();
    assert_eq!(hs.into_iter().map(|h| h.join().unwrap()).sum::<u32>(), 28);
    std::fs::remove_dir_all(&dir).unwrap();
}

fn scratch(name: &str) -> std::path::PathBuf {
    let d = std::env::temp_dir().join(format!("cargo-apple-probe-{name}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&d);
    std::fs::create_dir_all(&d).unwrap();
    d
}

// 10.INIX-774: std::fs::copy (fclonefileat, then fcopyfile on Darwin) creates the copy, and replaces an existing file.
#[test]
fn std_fs_copy() {
    let d = scratch("copy");
    let (a, b) = (d.join("a"), d.join("b"));
    std::fs::write(&a, b"backup me").unwrap();
    assert_eq!(std::fs::copy(&a, &b).unwrap(), 9);
    assert_eq!(std::fs::read(&b).unwrap(), b"backup me");
    std::fs::write(&a, b"new").unwrap();
    assert_eq!(std::fs::copy(&a, &b).unwrap(), 3);
    assert_eq!(std::fs::read(&b).unwrap(), b"new");
    assert_eq!(std::fs::read_dir(&d).unwrap().count(), 2);
    std::fs::remove_dir_all(&d).unwrap();
}

// 10.INIX-776: publishing a file: create_new with O_NOFOLLOW, write, sync_all (F_FULLFSYNC), sync_data, hard_link (linkat), directory sync.
#[test]
fn std_fs_publish() {
    use std::io::Write;
    use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
    let d = scratch("publish");
    let (tmp, key) = (d.join("key.tmp"), d.join("key"));
    let mut f = std::fs::OpenOptions::new().write(true).create_new(true).custom_flags(0x100).mode(0o600).open(&tmp).unwrap();
    f.write_all(b"integrity key").unwrap();
    f.sync_all().unwrap();
    f.sync_data().unwrap();
    drop(f);
    std::fs::hard_link(&tmp, &key).unwrap();
    assert_eq!(std::fs::metadata(&key).unwrap().nlink(), 2);
    assert_eq!(std::fs::hard_link(&tmp, &key).unwrap_err().kind(), std::io::ErrorKind::AlreadyExists);
    std::fs::remove_file(&tmp).unwrap();
    assert_eq!(std::fs::read(&key).unwrap(), b"integrity key");
    assert_eq!(std::fs::metadata(&key).unwrap().mode() & 0o777, 0o600);
    std::fs::File::open(&d).unwrap().sync_all().unwrap();
    std::fs::remove_dir_all(&d).unwrap();
}

#[cfg(target_vendor = "apple")]
mod apple {
    use cargo_apple_probe::apple::*;

    #[test]
    fn core_foundation_string() {
        assert_eq!(cf_roundtrip("héllo 🦀"), ("héllo 🦀".to_string(), 8));
    }

    #[test]
    fn core_foundation_array() {
        assert_eq!(cf_array_sum(&[1, 2, 3, 40]), 46);
    }

    #[test]
    fn objc2_nsstring() {
        assert_eq!(ns_upper("straße"), "STRASSE");
    }

    #[test]
    fn objc2_nsarray() {
        assert_eq!(ns_array(&[5, 6, 7]), (3, 18));
    }

    #[test]
    fn objc2_process_info() {
        let (pid, major) = process_info();
        assert_eq!(pid as u32, std::process::id());
        assert!(major >= 11, "major {major}");
    }
}

/// 10.INIX-757: loopback sockets and the kqueue waker as tokio's mio uses them (bind, listen, accept, non-blocking connect, EV_CLEAR
/// READ/WRITE, EVFILT_USER woken through a dup of the kqueue descriptor). Under dxrun these hold with and without DXRUN_NET.
mod net {
    use std::io::{Read, Write};
    use tokio::io::{AsyncReadExt, AsyncWriteExt};

    #[test]
    fn std_loopback_echo() {
        let l = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let a = l.local_addr().unwrap();
        let t = std::thread::spawn(move || {
            let (mut s, _) = l.accept().unwrap();
            let mut b = [0u8; 5];
            s.read_exact(&mut b).unwrap();
            s.write_all(&b).unwrap();
        });
        let mut c = std::net::TcpStream::connect(a).unwrap();
        c.write_all(b"hello").unwrap();
        let mut b = [0u8; 5];
        c.read_exact(&mut b).unwrap();
        assert_eq!(&b, b"hello");
        t.join().unwrap();
    }

    #[tokio::test]
    async fn tokio_tcp_echo_100k() {
        let l = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let a = l.local_addr().unwrap();
        let srv = tokio::spawn(async move {
            let (mut s, _) = l.accept().await.unwrap();
            let mut b = vec![0u8; 100_000];
            s.read_exact(&mut b).await.unwrap();
            s.write_all(&b).await.unwrap();
        });
        let mut c = tokio::net::TcpStream::connect(a).await.unwrap();
        let data: Vec<u8> = (0..100_000u32).map(|i| i as u8).collect();
        let (mut r, mut w) = c.split();
        let wr = async { w.write_all(&data).await.unwrap() };
        let rd = async {
            let mut b = vec![0u8; 100_000];
            r.read_exact(&mut b).await.unwrap();
            b
        };
        let (_, got) = tokio::join!(wr, rd);
        assert_eq!(got, data);
        srv.await.unwrap();
    }

    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    async fn tokio_tcp_twenty_clients_multi_thread() {
        let l = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let a = l.local_addr().unwrap();
        tokio::spawn(async move {
            loop {
                let (mut s, _) = l.accept().await.unwrap();
                tokio::spawn(async move {
                    let mut b = [0u8; 4];
                    s.read_exact(&mut b).await.unwrap();
                    s.write_all(&b).await.unwrap();
                });
            }
        });
        let hs: Vec<_> = (0..20u32)
            .map(|i| {
                tokio::spawn(async move {
                    let mut c = tokio::net::TcpStream::connect(a).await.unwrap();
                    c.write_all(&i.to_le_bytes()).await.unwrap();
                    let mut b = [0u8; 4];
                    c.read_exact(&mut b).await.unwrap();
                    u32::from_le_bytes(b)
                })
            })
            .collect();
        let mut sum = 0;
        for h in hs {
            sum += h.await.unwrap();
        }
        assert_eq!(sum, 190);
    }

    #[test]
    fn tokio_io_driver_woken_from_a_thread() {
        let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        let (tx, rx) = tokio::sync::oneshot::channel::<u32>();
        std::thread::spawn(move || {
            std::thread::sleep(std::time::Duration::from_millis(200));
            tx.send(7).unwrap();
        });
        let v = rt.block_on(async {
            let l = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
            let v = rx.await.unwrap();
            drop(l);
            v
        });
        assert_eq!(v, 7);
    }

    #[tokio::test]
    async fn tokio_tcp_peer_close_and_refused() {
        let l = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let a = l.local_addr().unwrap();
        let srv = tokio::spawn(async move { drop(l.accept().await.unwrap()) });
        let mut c = tokio::net::TcpStream::connect(a).await.unwrap();
        srv.await.unwrap();
        let mut b = [0u8; 8];
        assert_eq!(c.read(&mut b).await.unwrap(), 0);
        let free = std::net::TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap();
        let e = tokio::net::TcpStream::connect(free).await.unwrap_err();
        assert_eq!(e.kind(), std::io::ErrorKind::ConnectionRefused);
    }

    #[tokio::test]
    async fn tokio_udp_loopback() {
        let a = tokio::net::UdpSocket::bind("127.0.0.1:0").await.unwrap();
        let b = tokio::net::UdpSocket::bind("127.0.0.1:0").await.unwrap();
        a.send_to(b"ping", b.local_addr().unwrap()).await.unwrap();
        let mut buf = [0u8; 8];
        let (n, from) = b.recv_from(&mut buf).await.unwrap();
        assert_eq!(&buf[..n], b"ping");
        assert_eq!(from, a.local_addr().unwrap());
    }
}

/// 10.INIX-784: local (AF_UNIX) sockets as test programs and local IPC servers use them: a listener bound in the temp dir, accept and
/// connect (std and tokio), the peer's credentials, the not-found and refused answers, an address in use, and datagrams between two
/// bound paths. Under dxrun these hold with and without DXRUN_NET.
mod local {
    use std::io::{Read, Write};
    use std::os::unix::fs::{FileTypeExt, MetadataExt};
    use std::os::unix::net::{UnixDatagram, UnixListener, UnixStream};
    use tokio::io::{AsyncReadExt, AsyncWriteExt};

    /// The temp dir when a socket path in it fits Darwin's 104-byte sun_path (macOS: /var/folders/.../T, whose host path under dxrun
    /// is longer than Linux's 108 bytes), else /tmp (an iOS simulator's temp dir on a Mac is too long for a socket path).
    fn dir(name: &str) -> std::path::PathBuf {
        let d = super::scratch(&format!("unix-{name}"));
        if d.as_os_str().len() + 12 < 104 {
            return d;
        }
        std::fs::remove_dir_all(&d).unwrap();
        let d = std::path::PathBuf::from(format!("/tmp/cap-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn std_unix_listener_echo() {
        let d = dir("echo");
        let p = d.join("s.sock");
        let l = UnixListener::bind(&p).unwrap();
        assert_eq!(l.local_addr().unwrap().as_pathname(), Some(p.as_path()));
        assert!(std::fs::symlink_metadata(&p).unwrap().file_type().is_socket());
        let t = std::thread::spawn(move || {
            let (mut s, _) = l.accept().unwrap();
            let mut b = [0u8; 5];
            s.read_exact(&mut b).unwrap();
            s.write_all(&b).unwrap();
        });
        let mut c = UnixStream::connect(&p).unwrap();
        assert_eq!(c.peer_addr().unwrap().as_pathname(), Some(p.as_path()));
        c.write_all(b"hello").unwrap();
        let mut b = [0u8; 5];
        c.read_exact(&mut b).unwrap();
        assert_eq!(&b, b"hello");
        t.join().unwrap();
        std::fs::remove_dir_all(&d).unwrap();
    }

    #[tokio::test]
    async fn tokio_unix_echo_and_peer_cred() {
        let d = dir("tokio");
        let p = d.join("agent.sock");
        let me = std::fs::metadata(&d).unwrap().uid();
        let l = tokio::net::UnixListener::bind(&p).unwrap();
        let srv = tokio::spawn(async move {
            let (mut s, _) = l.accept().await.unwrap();
            let cred = s.peer_cred().unwrap();
            let mut b = vec![0u8; 50_000];
            s.read_exact(&mut b).await.unwrap();
            s.write_all(&b).await.unwrap();
            cred
        });
        let mut c = tokio::net::UnixStream::connect(&p).await.unwrap();
        let cred = c.peer_cred().unwrap();
        assert_eq!(cred.uid(), me);
        assert_eq!(cred.pid(), Some(std::process::id() as i32));
        let data: Vec<u8> = (0..50_000u32).map(|i| i as u8).collect();
        let (mut r, mut w) = c.split();
        let wr = async { w.write_all(&data).await.unwrap() };
        let rd = async {
            let mut b = vec![0u8; 50_000];
            r.read_exact(&mut b).await.unwrap();
            b
        };
        let (_, got) = tokio::join!(wr, rd);
        assert_eq!(got, data);
        let scred = srv.await.unwrap();
        assert_eq!(scred.uid(), me);
        assert_eq!(scred.pid(), Some(std::process::id() as i32));
        std::fs::remove_dir_all(&d).unwrap();
    }

    #[test]
    fn unix_not_found_refused_and_in_use() {
        let d = dir("errors");
        let p = d.join("gone.sock");
        assert_eq!(UnixStream::connect(&p).unwrap_err().kind(), std::io::ErrorKind::NotFound);
        let l = UnixListener::bind(&p).unwrap();
        assert_eq!(UnixListener::bind(&p).unwrap_err().kind(), std::io::ErrorKind::AddrInUse);
        drop(l);
        assert_eq!(UnixStream::connect(&p).unwrap_err().kind(), std::io::ErrorKind::ConnectionRefused);
        std::fs::remove_dir_all(&d).unwrap();
    }

    #[test]
    fn unix_datagram_between_bound_paths() {
        let d = dir("dgram");
        let (pa, pb) = (d.join("a"), d.join("b"));
        let a = UnixDatagram::bind(&pa).unwrap();
        let b = UnixDatagram::bind(&pb).unwrap();
        a.send_to(b"ping", &pb).unwrap();
        let mut buf = [0u8; 8];
        let (n, from) = b.recv_from(&mut buf).unwrap();
        assert_eq!(&buf[..n], b"ping");
        assert_eq!(from.as_pathname(), Some(pa.as_path()));
        std::fs::remove_dir_all(&d).unwrap();
    }

    /// 10.INIX-750: send and recv (sendto/recvfrom) on a connected socketpair, as Bun writes process.stdout and process.stderr
    /// when its stdio is one (libuv's spawn in node). Without DXRUN_NET they were ENOSYS (78) and the output was lost.
    #[test]
    fn socketpair_send_recv() {
        use std::os::fd::AsRawFd;
        let (a, b) = UnixStream::pair().unwrap();
        let (fa, fb) = (a.as_raw_fd(), b.as_raw_fd());
        let n = unsafe { libc::send(fa, b"stderr line\n".as_ptr().cast(), 12, libc::MSG_DONTWAIT) };
        assert_eq!(n, 12, "send: {}", std::io::Error::last_os_error());
        let mut buf = [0u8; 32];
        let n = unsafe { libc::recv(fb, buf.as_mut_ptr().cast(), buf.len(), 0) };
        assert_eq!(n, 12, "recv: {}", std::io::Error::last_os_error());
        assert_eq!(&buf[..12], b"stderr line\n");
        let n = unsafe { libc::recv(fb, buf.as_mut_ptr().cast(), buf.len(), libc::MSG_DONTWAIT) };
        assert_eq!((n, std::io::Error::last_os_error().raw_os_error()), (-1, Some(libc::EAGAIN)));
        drop(b);
        let n = unsafe { libc::send(fa, b"x".as_ptr().cast(), 1, 0) }; // SIGPIPE is ignored in a Rust test binary
        assert_eq!((n, std::io::Error::last_os_error().raw_os_error()), (-1, Some(libc::EPIPE)));
    }
}
