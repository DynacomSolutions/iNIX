// 10.INIX-745 probe: one window and one command, enough to need WebKit, AppKit and the Tauri runtime.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

#[tauri::command]
fn probe() -> String {
    format!("tauri-apple-probe {} on {}", env!("CARGO_PKG_VERSION"), std::env::consts::OS)
}

fn main() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![probe])
        .run(tauri::generate_context!())
        .expect("error while running tauri-apple-probe");
}
