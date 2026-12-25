# 14.INIX-841: mincore under dxrun (SpringBoard's SIGTRAP in libsqlite3)

## Symptom
R3 runs 32 and 33: SpringBoard stopped with signal 5 on a dispatch worker, pc 0x1dd7276c0 = libsqlite3 `_fts3TokenizerFunc+0x548`
(`brk #1`), lr 0x1dd7274e0, x0 = x1 = -1. Call chain: `-[ATXHomeScreenSuggestionClient init…]` → `-[ATXInformationStore init]` →
`-[_PASSqliteDatabase initWithFilename:…]` → InternationalTextSearch `_ITSRegisterSQLiteICUTokenizer+0x114` → `sqlite3_step` →
`_fts3TokenizerFunc`. Just before the trap, the log has `dxrun: BSD syscall 78 not implemented`, `-> errno 78`.

## Cause
`ITSRegisterSQLiteICUTokenizer` enables `fts3_tokenizer()` (`sqlite3_db_config(db, SQLITE_DBCONFIG_ENABLE_FTS3_TOKENIZER, 1, NULL)`),
builds a 56-byte tokenizer module and registers it with `SELECT fts3_tokenizer(?1, ?2)` (name, the module pointer as an 8-byte blob).
Apple's libsqlite3 then checks the module pointer and each of its six words with `mincore(ptr, 8, &byte)`
(`_fts3TokenizerFunc+0x350`…`+0x410`); a nonzero result branches to `brk #1` at `+0x548`. Darwin BSD syscall 78 is `mincore`, and dxrun
had no handler: it returned ENOSYS (78). The cause is dxrun, not a missing runtime file.

## Fix
`scripts/darwinuser/dxrun/bsd.c` `DS_mincore`, as XNU:
- ADDR is rounded down and ADDR+LEN up to the 16 KB Darwin page (`hw.pagesize` 16384); one byte per page.
- A page that is not mapped is not an error (Mac: no ENOMEM).
- `MINCORE_INCORE` 1: from the host's `mincore` (a Darwin page is resident when one of its four 4 KB host pages is).
- `MINCORE_ANONYMOUS` 0x80: when no file is mapped there, from the inode field of the `/proc/self/maps` line (`dx_va_file`, vm.c);
  a page that is not mapped counts as anonymous, as on the Mac.

## Difference from the Mac
`MINCORE_REFERENCED` 2 and `MINCORE_MODIFIED` 4 stay clear under dxrun. The Mac sets them (run 43676668722: 0x87 for a written anonymous
page, 0x03 for a resident code page). Linux keeps no such state that a process reads without root: `/proc/self/pagemap`'s soft-dirty bit
is set for every page of a new mapping until `clear_refs` is written, so it does not say "modified"; there is no referenced bit.
libsqlite3's check reads only the result. The test accepts either value for these two bits only.

## Mac record (tests/mincore.rs)
| Case | Mac | dxrun |
|---|---|---|
| a heap pointer, not page aligned, 8 bytes | 0, 0x87 | 0, 0x81 |
| 3 anonymous pages, middle not touched | 0, 0x87 0x80 0x87 | 0, 0x81 0x80 0x81 |
| a page of the test's code | 0, 0x03 | 0, 0x01 |
| a page unmapped after mmap | 0, 0x80 | 0, 0x80 |
| fts3_tokenizer() registers a module, as ITS | SQLITE_ROW | SQLITE_ROW (main: brk at SpringBoard's pc) |
