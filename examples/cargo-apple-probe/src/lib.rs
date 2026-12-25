//! 10.INIX-744: probe crate for Rust Apple targets built on Linux.
use std::ffi::CString;

extern "C" {
    fn probe_fnv1a(s: *const std::os::raw::c_char) -> u64;
    fn probe_platform() -> i32;
    fn probe_cxx_words(s: *const std::os::raw::c_char, distinct: *mut u64) -> u64;
}

/// (words, distinct words) of `s`, counted by the C++ code the cc crate built (libc++ containers and streams).
pub fn cxx_words(s: &str) -> (u64, u64) {
    let c = CString::new(s).unwrap();
    let mut d = 0;
    let n = unsafe { probe_cxx_words(c.as_ptr(), &mut d) };
    (n, d)
}

/// FNV-1a of `s`, computed by the C code the cc crate built.
pub fn fnv1a(s: &str) -> u64 {
    let c = CString::new(s).unwrap();
    unsafe { probe_fnv1a(c.as_ptr()) }
}

/// 1 macOS, 2 iOS device, 3 iOS simulator, from the SDK's TargetConditionals.h.
pub fn c_platform() -> i32 {
    unsafe { probe_platform() }
}

/// The same value from Rust's own cfg.
pub fn rust_platform() -> i32 {
    if cfg!(all(target_os = "ios", target_abi = "sim")) {
        3
    } else if cfg!(target_os = "ios") {
        2
    } else if cfg!(target_os = "macos") {
        1
    } else {
        0
    }
}

/// Sum 0..n over `tasks` tokio tasks that send their parts through an mpsc channel.
pub async fn channel_sum(tasks: u64, n: u64) -> u64 {
    let (tx, mut rx) = tokio::sync::mpsc::channel(8);
    for t in 0..tasks {
        let tx = tx.clone();
        tokio::spawn(async move {
            let part: u64 = (0..n).filter(|i| i % tasks == t).sum();
            tx.send(part).await.unwrap();
        });
    }
    drop(tx);
    let mut total = 0;
    while let Some(p) = rx.recv().await {
        total += p;
    }
    total
}

#[cfg(target_vendor = "apple")]
pub mod apple {
    use core_foundation::array::CFArray;
    use core_foundation::base::TCFType;
    use core_foundation::number::CFNumber;
    use core_foundation::string::CFString;
    use objc2_foundation::{NSArray, NSNumber, NSProcessInfo, NSString};

    /// Round trip a string through CFString, with its UTF-16 length.
    pub fn cf_roundtrip(s: &str) -> (String, isize) {
        let cf = CFString::new(s);
        (cf.to_string(), cf.char_len())
    }

    /// Sum of a CFArray of CFNumbers.
    pub fn cf_array_sum(v: &[i64]) -> i64 {
        let nums: Vec<CFNumber> = v.iter().map(|&x| CFNumber::from(x)).collect();
        let arr = CFArray::from_CFTypes(&nums);
        arr.iter().map(|n| n.to_i64().unwrap()).sum::<i64>() + 0 * arr.as_concrete_TypeRef() as i64
    }

    /// NSString uppercase through Objective-C message sends.
    pub fn ns_upper(s: &str) -> String {
        NSString::from_str(s).uppercaseString().to_string()
    }

    /// NSArray of NSNumbers: count and sum through objc2.
    pub fn ns_array(v: &[i32]) -> (usize, i64) {
        let nums: Vec<_> = v.iter().map(|&x| NSNumber::new_i32(x)).collect();
        let arr = NSArray::from_retained_slice(&nums);
        let sum = (0..arr.count()).map(|i| arr.objectAtIndex(i).as_i64()).sum();
        (arr.count(), sum)
    }

    /// NSProcessInfo: process identifier and the OS major version.
    pub fn process_info() -> (i32, isize) {
        let pi = NSProcessInfo::processInfo();
        (pi.processIdentifier(), pi.operatingSystemVersion().majorVersion)
    }
}
