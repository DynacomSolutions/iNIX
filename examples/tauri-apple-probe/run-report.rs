// 10.INIX-924: the run variant of the probe's src/main.rs. `scripts/tauri-apple/ci.py install` builds a copy of the probe with this file as
// src/main.rs, so the installed app can report what its WebView does. The shipped probe (src-tauri/src/main.rs) stays as it is: its build must
// equal the Mac build (mac-oracle.json). With the argument --inix-report the app prints, one line each and in this order:
//   wk: created          the process runs main
//   wk: setup            Tauri built the window and its WebView
//   wk: start URL        the WebView began to load the page
//   wk: finish URL       the page loaded (as wkprobe.m prints it)
//   wk: js TITLE WIDTH   the page's own script ran and called the app (title and body width, as wkprobe.m prints them)
// and then exits with status 0. After 170 seconds without the last line (--inix-report=SECONDS sets another limit) it prints `wk: timeout` and exits with status 4.
// 10.INIX-928: with --inix-update=ENDPOINT the app does what tauri-plugin-updater does and exits (run-update.rs, src/update.rs of the copy): it checks the endpoint,
// downloads the archive, verifies it against plugins.updater.pubkey of its own config, replaces its bundle and starts the new version with --inix-updated.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod update;

use std::io::Write;
use tauri::webview::PageLoadEvent;

#[tauri::command]
fn probe() -> String {
    format!("tauri-apple-probe {} on {}", env!("CARGO_PKG_VERSION"), std::env::consts::OS)
}

#[tauri::command]
fn inix_report(title: String, width: f64) {
    say(&format!("wk: js {} {}", title, width as i64));
    std::process::exit(0);
}

fn say(line: &str) {
    let mut out = std::io::stdout();
    let _ = writeln!(out, "{}", line);
    let _ = out.flush();
}

fn main() {
    let context = tauri::generate_context!();
    let version = context.package_info().version.to_string();
    let endpoint = std::env::args().find_map(|a| a.strip_prefix("--inix-update=").map(|e| e.to_string()));
    if let Some(endpoint) = endpoint {
        let pubkey = context.config().plugins.0.get("updater").and_then(|u| u.get("pubkey")).and_then(|k| k.as_str()).unwrap_or("").to_string();
        std::process::exit(update::run(&endpoint, &pubkey, &version));
    }
    if std::env::args().any(|a| a == "--inix-updated") {
        std::process::exit(update::updated(&version));
    }
    let flag = std::env::args().find(|a| a == "--inix-report" || a.starts_with("--inix-report="));
    let reporting = flag.is_some();
    if reporting {
        let limit = flag.as_deref().and_then(|a| a.strip_prefix("--inix-report=")).and_then(|n| n.parse::<u64>().ok()).unwrap_or(170);
        say("wk: created");
        std::thread::spawn(move || {
            std::thread::sleep(std::time::Duration::from_secs(limit));
            say("wk: timeout");
            std::process::exit(4);
        });
    }
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![probe, inix_report])
        .setup(move |_app| {
            if reporting {
                say("wk: setup");
            }
            Ok(())
        })
        .on_page_load(move |webview, payload| {
            if !reporting {
                return;
            }
            match payload.event() {
                PageLoadEvent::Started => say(&format!("wk: start {}", payload.url())),
                PageLoadEvent::Finished => {
                    say(&format!("wk: finish {}", payload.url()));
                    let _ = webview.eval(
                        "window.__TAURI_INTERNALS__.invoke('inix_report', { title: document.title, width: document.body.scrollWidth })",
                    );
                }
            }
        })
        .run(context)
        .expect("error while running tauri-apple-probe");
}
