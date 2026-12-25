//! 10.INIX-864: a directory read while its entries are unlinked. std::fs::remove_dir_all reads a directory in getdirentries64 calls and
//! unlinks each entry before the next call; on APFS the next call goes on after the last entry it returned, so every entry is seen once.
//! dxrun loaded the listing again after each change and went on at the old index, so it skipped as many entries as were already gone:
//! remove_dir_all of 3000 files failed with ENOTEMPTY (66).
use std::collections::HashSet;
use std::path::PathBuf;

const N: usize = 3000;

fn dir(name: &str) -> PathBuf {
    let d = std::env::temp_dir().join(format!("cap-rmdirall-{name}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&d);
    std::fs::create_dir_all(&d).unwrap();
    for i in 0..N {
        std::fs::File::create(d.join(format!("f{i}"))).unwrap();
    }
    d
}

#[test]
fn remove_dir_all_of_3000_files() {
    let d = dir("rm");
    std::fs::remove_dir_all(&d).unwrap();
    assert!(!d.exists());
}

#[test]
fn read_dir_sees_every_entry_while_each_is_unlinked() {
    let d = dir("seen");
    let mut seen = HashSet::new();
    for e in std::fs::read_dir(&d).unwrap() {
        let e = e.unwrap();
        std::fs::remove_file(e.path()).unwrap();
        assert!(seen.insert(e.file_name()), "{:?} seen twice", e.file_name());
    }
    let left = std::fs::read_dir(&d).unwrap().count();
    assert_eq!((seen.len(), left), (N, 0), "entries seen while unlinking, entries left");
    std::fs::remove_dir(&d).unwrap();
}
