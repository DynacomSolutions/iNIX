// 10.INIX-928: the update driver of the run variant of the probe. `scripts/tauri-apple/ci.py update` copies this file to src/update.rs of a
// copy of the probe (the shipped probe is unchanged: its build must equal the Mac build, mac-oracle.json). It does what tauri-plugin-updater
// 2.14 does on macOS, with the standard library, minisign-verify (the crate the plugin uses) and flate2, so a Darwin program under dxrun runs it:
//   1. GET the endpoint ({{target}}, {{arch}} and {{current_version}} filled in); 204 or a version that is not newer: nothing to do
//   2. pick platforms.darwin-aarch64-app or platforms.darwin-aarch64 of the JSON and GET its url
//   3. verify the archive with the signature of the JSON and the plugins.updater.pubkey of the app's own config (verify_signature of the
//      plugin, allow_legacy true); the version in the signature's trusted comment, when there is one, must be the announced version
//   4. only then unpack the archive (the top folder is dropped, as the plugin's `skip(1)`) into a staging folder next to the app, and
//      replace the bundle by two renames, undoing the first when the second fails (replace_bundle of the plugin)
//   5. start the installed app (`--inix-updated`), as tauri-plugin-process `restart` does, and return its exit status
// Every step prints one line that starts with `update: `. Exit codes: 0 updated (or nothing to do), 5 the update was refused (signature,
// version or archive), 6 any other failure. A refused update leaves the installed bundle as it was.
use std::fs;
use std::io::{Read, Write};
use std::net::TcpStream;
use std::os::unix::fs::{symlink, PermissionsExt};
use std::path::{Component, Path, PathBuf};
use std::time::Duration;

pub const EXIT_REFUSED: i32 = 5;
pub const EXIT_FAILED: i32 = 6;

pub fn say(line: &str) {
    let mut out = std::io::stdout();
    let _ = writeln!(out, "update: {}", line);
    let _ = out.flush();
}

/// Standard base64 (what Tauri's .sig files and plugins.updater.pubkey hold); None for anything else.
pub fn b64_decode(s: &str) -> Option<Vec<u8>> {
    let mut out = Vec::new();
    let (mut acc, mut bits) = (0u32, 0);
    let mut pad = 0;
    for c in s.bytes().filter(|c| !c.is_ascii_whitespace()) {
        let v = match c {
            b'A'..=b'Z' => c - b'A',
            b'a'..=b'z' => c - b'a' + 26,
            b'0'..=b'9' => c - b'0' + 52,
            b'+' => 62,
            b'/' => 63,
            b'=' => {
                pad += 1;
                continue;
            }
            _ => return None,
        };
        if pad > 0 {
            return None;
        }
        acc = (acc << 6) | v as u32;
        bits += 6;
        if bits >= 8 {
            bits -= 8;
            out.push((acc >> bits) as u8);
            acc &= (1 << bits) - 1;
        }
    }
    Some(out)
}

/// "major.minor.patch" (a leading v and a build part are ignored); a pre-release counts as lower than the release.
fn version_key(v: &str) -> Option<(u64, u64, u64, bool)> {
    let v = v.trim().trim_start_matches('v');
    let v = v.split('+').next()?;
    let (core, pre) = match v.split_once('-') {
        Some((c, _)) => (c, true),
        None => (v, false),
    };
    let mut it = core.split('.');
    let n = |s: Option<&str>| s.and_then(|x| x.parse::<u64>().ok());
    let key = (n(it.next())?, n(it.next())?, n(it.next())?, !pre);
    if it.next().is_some() {
        return None;
    }
    Some(key)
}

pub fn is_newer(candidate: &str, current: &str) -> Option<bool> {
    Some(version_key(candidate)? > version_key(current)?)
}

pub struct Response {
    pub status: u16,
    pub body: Vec<u8>,
}

/// GET of an http:// URL (the local update server): HTTP/1.1, Connection: close, Content-Length or chunked bodies.
pub fn http_get(url: &str) -> Result<Response, String> {
    let rest = url.strip_prefix("http://").ok_or_else(|| format!("only http:// URLs, not {}", url))?;
    let (hostport, path) = match rest.find('/') {
        Some(i) => (&rest[..i], &rest[i..]),
        None => (rest, "/"),
    };
    let mut s = TcpStream::connect(hostport).map_err(|e| format!("connect {}: {}", hostport, e))?;
    let _ = s.set_read_timeout(Some(Duration::from_secs(60)));
    write!(s, "GET {} HTTP/1.1\r\nHost: {}\r\nAccept: application/json, application/octet-stream\r\nConnection: close\r\n\r\n", path, hostport)
        .map_err(|e| format!("send: {}", e))?;
    let mut raw = Vec::new();
    s.read_to_end(&mut raw).map_err(|e| format!("read: {}", e))?;
    parse_response(&raw)
}

pub fn parse_response(raw: &[u8]) -> Result<Response, String> {
    let end = raw.windows(4).position(|w| w == b"\r\n\r\n").ok_or("no end of headers")?;
    let head = String::from_utf8_lossy(&raw[..end]).to_string();
    let mut lines = head.split("\r\n");
    let status_line = lines.next().unwrap_or("");
    let status: u16 = status_line.split_whitespace().nth(1).and_then(|c| c.parse().ok()).ok_or_else(|| format!("bad status line {:?}", status_line))?;
    let mut length: Option<usize> = None;
    let mut chunked = false;
    for l in lines {
        if let Some((k, v)) = l.split_once(':') {
            match k.trim().to_ascii_lowercase().as_str() {
                "content-length" => length = v.trim().parse().ok(),
                "transfer-encoding" => chunked = v.to_ascii_lowercase().contains("chunked"),
                _ => {}
            }
        }
    }
    let rest = &raw[end + 4..];
    let body = if chunked {
        let mut out = Vec::new();
        let mut p = 0;
        loop {
            let nl = rest[p..].windows(2).position(|w| w == b"\r\n").ok_or("bad chunk")?;
            let size = usize::from_str_radix(String::from_utf8_lossy(&rest[p..p + nl]).split(';').next().unwrap_or("").trim(), 16).map_err(|_| "bad chunk size")?;
            p += nl + 2;
            if size == 0 {
                break;
            }
            out.extend_from_slice(rest.get(p..p + size).ok_or("short chunk")?);
            p += size + 2;
        }
        out
    } else {
        if let Some(n) = length {
            if rest.len() != n {
                return Err(format!("body is {} bytes, Content-Length says {}", rest.len(), n));
            }
        }
        rest.to_vec()
    };
    Ok(Response { status, body })
}

/// verify_signature of tauri-plugin-updater: both the public key and the signature are base64 of the minisign text.
pub fn verify(pubkey_b64: &str, sig_b64: &str, data: &[u8]) -> Result<String, String> {
    let text = |s: &str, what: &str| -> Result<String, String> {
        String::from_utf8(b64_decode(s).ok_or_else(|| format!("{} is not base64", what))?).map_err(|_| format!("{} is not UTF-8", what))
    };
    let pk = minisign_verify::PublicKey::decode(&text(pubkey_b64, "the public key")?).map_err(|e| format!("public key: {}", e))?;
    let sig = minisign_verify::Signature::decode(&text(sig_b64, "the signature")?).map_err(|e| format!("signature: {}", e))?;
    pk.verify(data, &sig, true).map_err(|e| format!("{}", e))?;
    Ok(sig.trusted_comment().to_string())
}

fn signed_version(trusted_comment: &str) -> Option<&str> {
    trusted_comment.split('\t').find_map(|f| f.strip_prefix("version:"))
}

fn cstr(b: &[u8]) -> String {
    let end = b.iter().position(|&c| c == 0).unwrap_or(b.len());
    String::from_utf8_lossy(&b[..end]).to_string()
}

fn tar_number(b: &[u8]) -> Result<u64, String> {
    if b[0] & 0x80 != 0 {
        let mut v = (b[0] & 0x7f) as u64;
        for &c in &b[1..] {
            v = v.checked_mul(256).ok_or("tar number too big")? + c as u64;
        }
        return Ok(v);
    }
    let s = cstr(b);
    let s = s.trim();
    if s.is_empty() {
        return Ok(0);
    }
    u64::from_str_radix(s, 8).map_err(|_| format!("bad tar number {:?}", s))
}

/// `LEN key=value\n` records of a pax header
fn pax_records(data: &[u8]) -> Vec<(String, String)> {
    let mut out = Vec::new();
    let mut p = 0;
    while p < data.len() {
        let Some(sp) = data[p..].iter().position(|&c| c == b' ') else { break };
        let Ok(len) = String::from_utf8_lossy(&data[p..p + sp]).parse::<usize>() else { break };
        if len == 0 || p + len > data.len() {
            break;
        }
        let rec = String::from_utf8_lossy(&data[p + sp + 1..p + len]).to_string();
        if let Some((k, v)) = rec.trim_end_matches('\n').split_once('=') {
            out.push((k.to_string(), v.to_string()));
        }
        p += len;
    }
    out
}

fn safe_relative(name: &str) -> Result<PathBuf, String> {
    let p = Path::new(name);
    let mut out = PathBuf::new();
    for c in p.components() {
        match c {
            Component::Normal(x) => out.push(x),
            Component::CurDir => {}
            _ => return Err(format!("unsafe path in the archive: {:?}", name)),
        }
    }
    Ok(out)
}

/// Unpack the tar of an .app archive into `dest`, dropping the first path component (the plugin's `skip(1)`). Returns the number of files.
pub fn untar_skip1(tar: &[u8], dest: &Path) -> Result<usize, String> {
    let (mut i, mut files) = (0usize, 0usize);
    let (mut long_name, mut long_link): (Option<String>, Option<String>) = (None, None);
    let (mut pax_path, mut pax_link): (Option<String>, Option<String>) = (None, None);
    while i + 512 <= tar.len() {
        let h = &tar[i..i + 512];
        if h.iter().all(|&b| b == 0) {
            break;
        }
        let mut sum = 0u64;
        for (n, &b) in h.iter().enumerate() {
            sum += if (148..156).contains(&n) { b' ' as u64 } else { b as u64 };
        }
        if tar_number(&h[148..156])? != sum {
            return Err("bad tar header checksum".into());
        }
        let size = tar_number(&h[124..136])? as usize;
        let typ = h[156];
        let mut name = cstr(&h[0..100]);
        if &h[257..262] == b"ustar" && h[262] == 0 {
            let prefix = cstr(&h[345..500]);
            if !prefix.is_empty() {
                name = format!("{}/{}", prefix, name);
            }
        }
        let start = i + 512;
        let data = tar.get(start..start + size).ok_or("tar entry is cut short")?;
        i = start + size.div_ceil(512) * 512;
        match typ {
            b'L' => {
                long_name = Some(cstr(data));
                continue;
            }
            b'K' => {
                long_link = Some(cstr(data));
                continue;
            }
            b'x' => {
                for (k, v) in pax_records(data) {
                    match k.as_str() {
                        "path" => pax_path = Some(v),
                        "linkpath" => pax_link = Some(v),
                        _ => {}
                    }
                }
                continue;
            }
            b'g' => continue,
            _ => {}
        }
        let name = pax_path.take().or(long_name.take()).unwrap_or(name);
        let link = pax_link.take().or(long_link.take()).unwrap_or_else(|| cstr(&h[157..257]));
        let rel = safe_relative(&name)?;
        let rel: PathBuf = rel.components().skip(1).collect();
        if rel.as_os_str().is_empty() {
            continue; // the top folder itself
        }
        let target = dest.join(&rel);
        // never write through a symlink that an earlier entry made
        let mut anc = dest.to_path_buf();
        for c in rel.components().take(rel.components().count() - 1) {
            anc.push(c);
            if fs::symlink_metadata(&anc).map(|m| m.file_type().is_symlink()).unwrap_or(false) {
                return Err(format!("the archive writes through a symlink: {:?}", name));
            }
        }
        let mode = (tar_number(&h[100..108])? & 0o7777) as u32;
        match typ {
            b'5' => {
                fs::create_dir_all(&target).map_err(|e| format!("mkdir {:?}: {}", target, e))?;
                fs::set_permissions(&target, fs::Permissions::from_mode(mode | 0o700)).map_err(|e| format!("chmod {:?}: {}", target, e))?;
            }
            b'0' | 0 => {
                if let Some(p) = target.parent() {
                    fs::create_dir_all(p).map_err(|e| format!("mkdir {:?}: {}", p, e))?;
                }
                fs::write(&target, data).map_err(|e| format!("write {:?}: {}", target, e))?;
                fs::set_permissions(&target, fs::Permissions::from_mode(mode)).map_err(|e| format!("chmod {:?}: {}", target, e))?;
                files += 1;
            }
            b'2' => {
                if Path::new(&link).is_absolute() {
                    return Err(format!("absolute symlink in the archive: {:?} -> {:?}", name, link));
                }
                if let Some(p) = target.parent() {
                    fs::create_dir_all(p).map_err(|e| format!("mkdir {:?}: {}", p, e))?;
                }
                symlink(&link, &target).map_err(|e| format!("symlink {:?}: {}", target, e))?;
                files += 1;
            }
            t => return Err(format!("tar entry type {:?} of {:?} is not supported", t as char, name)),
        }
    }
    Ok(files)
}

/// The .app that holds the running executable: .../X.app/Contents/MacOS/exe
pub fn bundle_of(exe: &Path) -> Result<PathBuf, String> {
    let app = exe.parent().and_then(|p| p.parent()).and_then(|p| p.parent()).ok_or("the executable is not in a bundle")?;
    if app.extension().and_then(|e| e.to_str()) != Some("app") || !exe.parent().map(|p| p.ends_with("Contents/MacOS")).unwrap_or(false) {
        return Err(format!("{:?} is not in an .app bundle", exe));
    }
    Ok(app.to_path_buf())
}

/// What the plugin's fallback does when the volume cannot swap: the old bundle to a backup, the staged one in its place, the backup back when
/// the second rename fails.
pub fn replace_bundle(target: &Path, staged: &Path, backup: &Path) -> std::io::Result<()> {
    fs::rename(target, backup)?;
    if let Err(e) = fs::rename(staged, target) {
        let _ = fs::rename(backup, target);
        return Err(e);
    }
    Ok(())
}

pub fn settings_path() -> PathBuf {
    let home = std::env::var("HOME").unwrap_or_else(|_| ".".into());
    Path::new(&home).join("Library").join("Application Support").join("dev.inix.tauri-apple-probe").join("settings.json")
}

/// The check, download, verify, install and restart. `endpoint` is a template; `pubkey` is plugins.updater.pubkey.
pub fn run(endpoint: &str, pubkey: &str, current: &str) -> i32 {
    say(&format!("current {}", current));
    // a setting the update must keep
    let sp = settings_path();
    if !sp.exists() {
        if let Some(d) = sp.parent() {
            let _ = fs::create_dir_all(d);
        }
        match fs::write(&sp, "{\"theme\":\"dark\"}\n") {
            Ok(()) => say("settings written {\"theme\":\"dark\"}"),
            Err(e) => {
                say(&format!("failed: settings: {}", e));
                return EXIT_FAILED;
            }
        }
    }
    let url = endpoint.replace("{{target}}", "darwin").replace("{{arch}}", "aarch64").replace("{{current_version}}", current);
    say(&format!("check {}", url));
    let r = match http_get(&url) {
        Ok(r) => r,
        Err(e) => {
            say(&format!("failed: {}", e));
            return EXIT_FAILED;
        }
    };
    if r.status == 204 {
        say("none (204)");
        return 0;
    }
    if r.status != 200 {
        say(&format!("failed: the endpoint answered {}", r.status));
        return EXIT_FAILED;
    }
    let json: serde_json::Value = match serde_json::from_slice(&r.body) {
        Ok(v) => v,
        Err(e) => {
            say(&format!("failed: the endpoint's JSON: {}", e));
            return EXIT_FAILED;
        }
    };
    let version = json["version"].as_str().unwrap_or("");
    match is_newer(version, current) {
        Some(true) => say(&format!("available {}", version)),
        Some(false) => {
            say(&format!("none ({} is not newer than {})", version, current));
            return 0;
        }
        None => {
            say(&format!("failed: version {:?} is not x.y.z", version));
            return EXIT_FAILED;
        }
    }
    let plat = &json["platforms"];
    let entry = ["darwin-aarch64-app", "darwin-aarch64"].iter().map(|k| &plat[*k]).find(|v| v.is_object());
    let Some(entry) = entry else {
        say("failed: no platform entry for darwin-aarch64");
        return EXIT_FAILED;
    };
    let (Some(dl), Some(sig)) = (entry["url"].as_str(), entry["signature"].as_str()) else {
        say("failed: the platform entry has no url or signature");
        return EXIT_FAILED;
    };
    let archive = match http_get(dl) {
        Ok(r) if r.status == 200 => r.body,
        Ok(r) => {
            say(&format!("failed: the download answered {}", r.status));
            return EXIT_FAILED;
        }
        Err(e) => {
            say(&format!("failed: download: {}", e));
            return EXIT_FAILED;
        }
    };
    say(&format!("downloaded {} bytes", archive.len()));
    let comment = match verify(pubkey, sig, &archive) {
        Ok(c) => c,
        Err(e) => {
            say(&format!("refused: signature: {}", e));
            return EXIT_REFUSED;
        }
    };
    if let Some(sv) = signed_version(&comment) {
        if is_newer(sv, version) != Some(false) || is_newer(version, sv) != Some(false) {
            say(&format!("refused: the signature is for version {}, the endpoint announced {}", sv, version));
            return EXIT_REFUSED;
        }
    }
    say("signature ok");
    let exe = match std::env::current_exe().map_err(|e| e.to_string()).and_then(|e| fs::canonicalize(&e).map_err(|x| x.to_string())) {
        Ok(e) => e,
        Err(e) => {
            say(&format!("failed: current_exe: {}", e));
            return EXIT_FAILED;
        }
    };
    let app = match bundle_of(&exe) {
        Ok(a) => a,
        Err(e) => {
            say(&format!("failed: {}", e));
            return EXIT_FAILED;
        }
    };
    let tar = {
        let mut out = Vec::new();
        if let Err(e) = flate2::read::GzDecoder::new(&archive[..]).read_to_end(&mut out) {
            say(&format!("refused: archive: {}", e));
            return EXIT_REFUSED;
        }
        out
    };
    let parent = app.parent().unwrap_or(Path::new("."));
    let stage = parent.join(format!(".inix-update-{}", std::process::id()));
    let _ = fs::remove_dir_all(&stage);
    let staged = stage.join("new.app");
    let fail = |code: i32, msg: String| {
        let _ = fs::remove_dir_all(&stage);
        say(&msg);
        code
    };
    if let Err(e) = fs::create_dir_all(&staged) {
        return fail(EXIT_FAILED, format!("failed: staging folder: {}", e));
    }
    match untar_skip1(&tar, &staged) {
        Ok(n) => say(&format!("unpacked {} files", n)),
        Err(e) => return fail(EXIT_REFUSED, format!("refused: archive: {}", e)),
    }
    let _ = fs::set_permissions(&staged, fs::Permissions::from_mode(0o755));
    let name = exe.file_name().map(|n| n.to_os_string()).unwrap_or_default();
    if !staged.join("Contents").join("MacOS").join(&name).is_file() {
        return fail(EXIT_REFUSED, "refused: the archive has no Contents/MacOS/<this executable>".into());
    }
    if let Err(e) = replace_bundle(&app, &staged, &stage.join("previous.app")) {
        return fail(EXIT_FAILED, format!("failed: replace the bundle: {}", e));
    }
    let _ = fs::remove_dir_all(&stage);
    say(&format!("installed {} in {}", version, app.display()));
    let new_exe = app.join("Contents").join("MacOS").join(&name);
    say(&format!("start {}", new_exe.display()));
    match std::process::Command::new(&new_exe).arg("--inix-updated").status() {
        Ok(s) => s.code().unwrap_or(EXIT_FAILED),
        Err(e) => {
            say(&format!("failed: start the new version: {}", e));
            EXIT_FAILED
        }
    }
}

/// The new version, started by `run` of the old one.
pub fn updated(version: &str) -> i32 {
    say(&format!("running {}", version));
    match fs::read_to_string(settings_path()) {
        Ok(s) => say(&format!("settings kept {}", s.trim())),
        Err(e) => say(&format!("settings lost: {}", e)),
    }
    0
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn base64() {
        assert_eq!(b64_decode("aGVsbG8=").unwrap(), b"hello");
        assert_eq!(b64_decode("aGVsbG8").unwrap(), b"hello");
        assert!(b64_decode("a*b").is_none());
    }

    #[test]
    fn versions() {
        assert_eq!(is_newer("0.2.0", "0.1.0"), Some(true));
        assert_eq!(is_newer("0.1.0", "0.1.0"), Some(false));
        assert_eq!(is_newer("0.10.0", "0.9.9"), Some(true));
        assert_eq!(is_newer("1.0.0-rc.1", "1.0.0"), Some(false));
        assert_eq!(is_newer("x", "1.0.0"), None);
    }

    #[test]
    fn http() {
        let r = parse_response(b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\nabc").unwrap();
        assert_eq!((r.status, r.body), (200, b"abc".to_vec()));
        assert!(parse_response(b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\n\r\nabc").is_err());
        let r = parse_response(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n2\r\nde\r\n0\r\n\r\n").unwrap();
        assert_eq!(r.body, b"abcde".to_vec());
        assert_eq!(parse_response(b"HTTP/1.1 204 No Content\r\n\r\n").unwrap().status, 204);
    }

    #[test]
    fn paths() {
        assert!(safe_relative("../x").is_err());
        assert!(safe_relative("/x").is_err());
        assert_eq!(safe_relative("A.app/Contents/x").unwrap(), PathBuf::from("A.app/Contents/x"));
        assert_eq!(bundle_of(Path::new("/a/X.app/Contents/MacOS/x")).unwrap(), PathBuf::from("/a/X.app"));
        assert!(bundle_of(Path::new("/a/Contents/MacOS/x")).is_err());
    }
}
