import System

// 7.INIX-337: System `Stat` (FilePath.stat, FileDescriptor.stat, lstat form) on watchOS and visionOS. Compile-only: nothing here has run.
// probe: system-stat
func runProbe() async {
    guard #available(watchOS 27.0, visionOS 27.0, *) else { return }
    let path = FilePath("/")
    if let s = try? path.stat(), let l = try? path.stat(followTargetSymlink: false) {
        print(s.size, s.permissions, s.type == .directory, l.type == .symbolicLink, s.sizeAllocated)
    }
    if let fd = try? FileDescriptor.open(path, .readOnly), let s = try? fd.stat() {
        print(s.size, s.deviceID)
        try? fd.close()
    }
}
