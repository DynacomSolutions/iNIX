//! 10.INIX-750: a tokio program reacts to SIGTERM. tokio's signal driver is woken through a socketpair: the handler sends one byte on
//! it and the driver receives it. Under dxrun without DXRUN_TASKPORTS those calls were ENOSYS (78), so a SIGTERM never reached the
//! program (a consumer's relay graceful shutdown and its cli `serve` did not stop).
use std::time::Duration;
use tokio::signal::unix::{signal, SignalKind};

#[tokio::test]
async fn tokio_sigterm_wakes_the_runtime() {
    let mut term = signal(SignalKind::terminate()).unwrap();
    assert_eq!(unsafe { libc::kill(libc::getpid(), libc::SIGTERM) }, 0);
    let got = tokio::time::timeout(Duration::from_secs(10), term.recv()).await;
    assert_eq!(got, Ok(Some(())), "no SIGTERM in 10 s");
}
