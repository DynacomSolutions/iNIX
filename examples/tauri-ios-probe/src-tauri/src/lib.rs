// 10.INIX-781 probe: one window, one command and one plugin with iOS Swift code (Tauri 3: the runtime is chosen explicitly, as a Tauri 3 consumer does).
#[tauri::command]
fn probe() -> String {
    format!("tauri-ios-probe {} on {}", env!("CARGO_PKG_VERSION"), std::env::consts::OS)
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .runtime(tauri_runtime_wry::Wry::default())
        .plugin(tauri_plugin_opener::init())
        .invoke_handler(tauri::generate_handler![probe])
        .run(tauri::generate_context!())
        .expect("error while running tauri-ios-probe");
}
