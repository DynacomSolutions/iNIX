//! 14.INIX-841: mincore(2), which Apple's libsqlite3 calls on every pointer of a tokenizer module that fts3_tokenizer() registers; a failure
//! there is a brk (SIGTRAP). SpringBoard died that way: InternationalTextSearch's ITSRegisterSQLiteICUTokenizer, from AppPrediction's
//! ATXInformationStore. Outcomes: the Mac runner's (Mac oracle, mac-oracle.json). A Darwin page here is 16 KB (hw.pagesize).
#![cfg(target_vendor = "apple")]
use std::ffi::{c_char, c_int, c_void, CStr};

const PAGE: usize = 16384;
// MINCORE_REFERENCED 2 and MODIFIED 4: the Mac sets them (Mac run 43676668722: 0x87 for a written anonymous page, 0x03 for a code page);
// dxrun leaves them clear, as Linux keeps no such state that a process reads without root. Either is accepted, for these two bits only.
const REF_MOD: u8 = 0x06;
fn flags(v: &[u8]) -> Vec<u8> { v.iter().map(|b| b & !REF_MOD).collect() }

fn mincore(addr: *const u8, len: usize, vec: &mut [u8]) -> Result<(), i32> {
    if unsafe { libc::mincore(addr as *mut c_void, len, vec.as_mut_ptr() as *mut _) } == 0 { Ok(()) } else { Err(std::io::Error::last_os_error().raw_os_error().unwrap()) }
}

fn anon(len: usize) -> *mut u8 {
    let p = unsafe { libc::mmap(std::ptr::null_mut(), len, libc::PROT_READ | libc::PROT_WRITE, libc::MAP_ANON | libc::MAP_PRIVATE, -1, 0) };
    assert_ne!(p, libc::MAP_FAILED);
    p as *mut u8
}

#[test]
fn mincore_of_mapped_pages() {
    // a pointer into the heap, not page aligned, as libsqlite3's check passes it: one page, resident
    let b = Box::new([7u8; 24]);
    let mut v = [0xeeu8; 2];
    assert_eq!(mincore(b.as_ptr().wrapping_add(3), 8, &mut v), Ok(()), "mincore of a heap pointer");
    assert_eq!((v[0] & !REF_MOD, v[1]), (0x81, 0xee), "one page byte: MINCORE_ANONYMOUS 0x80 | INCORE 1");
    // three anonymous pages, the middle one never touched: one byte per 16 KB page
    let p = anon(3 * PAGE);
    unsafe { *p = 1; *p.add(2 * PAGE) = 1 };
    let mut v = [0xeeu8; 4];
    assert_eq!(mincore(p, 3 * PAGE, &mut v), Ok(()));
    assert_eq!(flags(&v[..3]), [0x81, 0x80, 0x81], "pages touched, untouched, touched");
    assert_eq!(v[3], 0xee, "one byte per page");
    // a page of the test's own code: file-backed and resident
    let mut v = [0xeeu8; 1];
    assert_eq!(mincore(mincore_of_mapped_pages as *const () as *const u8, 8, &mut v), Ok(()));
    assert_eq!(v[0] & !REF_MOD, 0x01, "a code page: INCORE 1, not anonymous");
    unsafe { libc::munmap(p as *mut c_void, 3 * PAGE) };
}

#[test]
fn mincore_of_unmapped_memory() {
    // no error on a Mac (not ENOMEM): Mac run 43676353100 gives 0x80, anonymous and not resident
    let p = anon(PAGE);
    unsafe { libc::munmap(p as *mut c_void, PAGE) };
    let mut v = [0xeeu8; 1];
    assert_eq!((mincore(p, 8, &mut v), v[0]), (Ok(()), 0x80), "MINCORE_ANONYMOUS, not resident");
}

#[repr(C)]
struct Db(c_void);
#[repr(C)]
struct Stmt(c_void);
#[link(name = "sqlite3")]
extern "C" {
    fn sqlite3_open(name: *const c_char, db: *mut *mut Db) -> c_int;
    fn sqlite3_db_config(db: *mut Db, op: c_int, ...) -> c_int;
    fn sqlite3_prepare_v2(db: *mut Db, sql: *const c_char, n: c_int, st: *mut *mut Stmt, tail: *mut *const c_char) -> c_int;
    fn sqlite3_step(st: *mut Stmt) -> c_int;
    fn sqlite3_column_bytes(st: *mut Stmt, i: c_int) -> c_int;
    fn sqlite3_bind_blob(st: *mut Stmt, i: c_int, p: *const c_void, n: c_int, d: isize) -> c_int;
    fn sqlite3_finalize(st: *mut Stmt) -> c_int;
    fn sqlite3_errmsg(db: *mut Db) -> *const c_char;
    fn sqlite3_close(db: *mut Db) -> c_int;
}
const ROW: c_int = 100;
const ENABLE_FTS3_TOKENIZER: c_int = 1004; // SQLITE_DBCONFIG_ENABLE_FTS3_TOKENIZER
const TRANSIENT: isize = -1;

fn run(db: *mut Db, sql: &CStr, blob: Option<&[u8]>, want: c_int) -> *mut Stmt {
    let mut st = std::ptr::null_mut();
    let rc = unsafe { sqlite3_prepare_v2(db, sql.as_ptr(), -1, &mut st, std::ptr::null_mut()) };
    assert_eq!(rc, 0, "prepare {sql:?}: {:?}", unsafe { CStr::from_ptr(sqlite3_errmsg(db)) });
    if let Some(b) = blob { assert_eq!(unsafe { sqlite3_bind_blob(st, 1, b.as_ptr() as _, b.len() as c_int, TRANSIENT) }, 0) }
    let rc = unsafe { sqlite3_step(st) };
    assert_eq!(rc, want, "step {sql:?}: {:?}", unsafe { CStr::from_ptr(sqlite3_errmsg(db)) });
    st
}

// a tokenizer module as ITSRegisterSQLiteICUTokenizer builds it: iVersion 0 and the five calls (sqlite3_tokenizer_module); never called here
extern "C" fn tk_create(_n: c_int, _a: *const *const c_char, _t: *mut *mut c_void) -> c_int { 1 }
extern "C" fn tk_destroy(_t: *mut c_void) -> c_int { 0 }
extern "C" fn tk_open(_t: *mut c_void, _i: *const c_char, _n: c_int, _c: *mut *mut c_void) -> c_int { 1 }
extern "C" fn tk_close(_c: *mut c_void) -> c_int { 0 }
extern "C" fn tk_next(_c: *mut c_void, _t: *mut *const c_char, _n: *mut c_int, _s: *mut c_int, _e: *mut c_int, _p: *mut c_int) -> c_int { 101 }
#[repr(C)]
struct Module { version: c_int, create: usize, destroy: usize, open: usize, close: usize, next: usize, language_id: usize } // 56 bytes, as ITS's: libsqlite3 checks all 6 words

#[test]
fn sqlite_fts3_tokenizer_registers_a_module() {
    // what ITSRegisterSQLiteICUTokenizer does (SpringBoard, from ATXInformationStore): enable fts3_tokenizer(), then register a module of its
    // own by its pointer; Apple's libsqlite3 checks each pointer of the module with mincore first
    let mut db = std::ptr::null_mut();
    assert_eq!(unsafe { sqlite3_open(c":memory:".as_ptr(), &mut db) }, 0);
    assert_eq!(unsafe { sqlite3_db_config(db, ENABLE_FTS3_TOKENIZER, 1 as c_int, std::ptr::null_mut::<c_int>()) }, 0);
    let m = Box::new(Module { version: 0, create: tk_create as *const () as usize, destroy: tk_destroy as *const () as usize, open: tk_open as *const () as usize, close: tk_close as *const () as usize, next: tk_next as *const () as usize, language_id: 0 });
    let ptr = (&*m as *const Module as usize).to_ne_bytes();
    let st = run(db, c"SELECT fts3_tokenizer('probe841', ?1)", Some(&ptr), ROW);
    unsafe { sqlite3_finalize(st) };
    let st = run(db, c"SELECT fts3_tokenizer('probe841')", None, ROW);
    let n = unsafe { sqlite3_column_bytes(st, 0) } as usize;
    eprintln!("fts3_tokenizer('probe841') read back: {n} bytes"); // ITS does not read it back; the Mac record shows what libsqlite3 gives
    unsafe { sqlite3_finalize(st) };
    assert_eq!(unsafe { sqlite3_close(db) }, 0);
}
