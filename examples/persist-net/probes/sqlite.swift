import Foundation
import SQLite3

// SQLite C API (libsqlite3 from the SDK): open, schema versioning through user_version, bound statement, open failure.
private let transient = unsafeBitCast(-1, to: sqlite3_destructor_type.self)  // SQLITE_TRANSIENT

func runProbe() async {
    var db: OpaquePointer?
    let path = NSTemporaryDirectory() + "probe.sqlite"
    guard sqlite3_open_v2(path, &db, SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE | SQLITE_OPEN_FULLMUTEX, nil) == SQLITE_OK else {
        print("open failed", sqlite3_errmsg(db).map(String.init(cString:)) ?? "")
        sqlite3_close(db)
        return
    }
    defer { sqlite3_close(db) }
    var version: Int32 = 0
    var stmt: OpaquePointer?
    if sqlite3_prepare_v2(db, "PRAGMA user_version", -1, &stmt, nil) == SQLITE_OK, sqlite3_step(stmt) == SQLITE_ROW { version = sqlite3_column_int(stmt, 0) }
    sqlite3_finalize(stmt)
    if version < 1 {
        sqlite3_exec(db, "BEGIN; CREATE TABLE IF NOT EXISTS note(id INTEGER PRIMARY KEY, title TEXT NOT NULL); PRAGMA user_version = 1; COMMIT;", nil, nil, nil)
    }
    if sqlite3_prepare_v2(db, "INSERT INTO note(title) VALUES (?1)", -1, &stmt, nil) == SQLITE_OK {
        sqlite3_bind_text(stmt, 1, "hello", -1, transient)
        let rc = sqlite3_step(stmt)
        print(rc == SQLITE_DONE, rc == SQLITE_READONLY, rc == SQLITE_FULL, rc == SQLITE_BUSY)
    }
    sqlite3_finalize(stmt)
}
