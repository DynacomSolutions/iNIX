// 10.INIX-795 probe (Tauri 3: the runtime is chosen explicitly, as a Tauri 3 consumer does): one window and one command.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

#[tauri::command]
fn probe() -> String {
    format!("tauri-apple-probe {} on {}", env!("CARGO_PKG_VERSION"), std::env::consts::OS)
}

fn main() {
    tauri::Builder::default()
        .runtime(tauri_runtime_wry::Wry::default())
        .invoke_handler(tauri::generate_handler![probe])
        .run(tauri::generate_context!())
        .expect("error while running tauri-apple-probe");
}
