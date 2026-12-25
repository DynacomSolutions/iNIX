//! 10.INIX-777: the child program of tests/process.rs. One action per run, named by the first argument.
use std::io::Write;

fn main() {
    let args: Vec<String> = std::env::args().collect();
    match args.get(1).map(String::as_str) {
        // exit with the status given
        Some("exit") => std::process::exit(args[2].parse().unwrap()),
        // print argv[0] as the program received it
        Some("argv0") => println!("{}", args[0]),
        // create a file with mode 0666, so the umask the child inherited decides its mode
        Some("create") => {
            use std::os::unix::fs::OpenOptionsExt;
            std::fs::OpenOptions::new().write(true).create_new(true).mode(0o666).open(&args[2]).unwrap();
        }
        // say "ready", then wait for a signal; with "term-handler" a SIGTERM handler exits 42
        Some(a @ ("sleep" | "term-handler")) => {
            if a == "term-handler" {
                extern "C" fn on_term(_: libc::c_int) {
                    unsafe { libc::_exit(42) }
                }
                unsafe { libc::signal(libc::SIGTERM, on_term as extern "C" fn(libc::c_int) as libc::sighandler_t) };
            }
            let mut out = std::io::stdout();
            writeln!(out, "ready").unwrap();
            out.flush().unwrap();
            std::thread::sleep(std::time::Duration::from_secs(600));
            std::process::exit(3);
        }
        other => panic!("probe-child: unknown action {other:?}"),
    }
}
