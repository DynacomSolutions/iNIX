#!/bin/sh
# 10.INIX-839: the pinned Swift 6.4.1 toolchain and the system pieces a CI pod lacks for building Swift Build (libncurses/libtinfo 6 into the
# toolchain's lib/swift/linux, the SQLite headers, the libsqlite3.so and libncurses.so link names), as scripts/ci/swiftpm-driver-inputs.sh prepares
# them for the SwiftPM driver (same pins, same steps; that recipe keeps its own copy for now, so its key and artefact do not change).
# Sourced after common.sh, with ROOT, SWIFT_URL, SWIFT_SHA, NCURSES_*, TINFO_* and SQLITE_* set by the caller. swift_pod_prep sets SWB (the
# toolchain's usr folder), exports CPATH and LIBRARY_PATH, and sets POD_SWIFT_FLAGS (the `swift build` flags for the SQLite headers and link names).
swift_pod_prep() {
  mkdir -p "$ROOT/dl"
  SW=$ROOT/swift; [ -x "$SW/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin/swift" ] || { get "$SWIFT_URL" "$SWIFT_SHA" "$ROOT/dl/swift.tgz"; untar "$ROOT/dl/swift.tgz" "$SW"; rm -f "$ROOT/dl/swift.tgz"; }
  SWB=$SW/swift-6.4.1-RELEASE-ubuntu24.04/usr
  # into lib/swift/linux, on the RUNPATH of every Swift tool, as xcode-inputs.sh does (the pod has no dpkg-deb: the .deb is read in Python)
  SWL=$SWB/lib/swift/linux
  for lib in "ncurses $NCURSES_URL $NCURSES_SHA" "tinfo $TINFO_URL $TINFO_SHA"; do
    set -- $lib
    if [ ! -s "$SWL/lib$1.so.6" ]; then
      get "$2" "$3" "$ROOT/dl/$1.deb"
      python3 -I -c '
import io, sys, tarfile
d = open(sys.argv[1], "rb").read(); i = 8   # an ar archive: 8-byte magic, then 60-byte member headers
while i < len(d):
    n = d[i:i+16].decode().strip(); s = int(d[i+48:i+58]); i += 60
    if n.startswith("data.tar"):
        t = tarfile.open(fileobj=io.BytesIO(d[i:i+s]))
        m = [m for m in t if m.isfile() and "/" + sys.argv[3] + ".so.6." in m.name][0]
        open(sys.argv[2] + "/" + sys.argv[3] + ".so.6", "wb").write(t.extractfile(m).read())
    i += s + (s & 1)
' "$ROOT/dl/$1.deb" "$SWL" "lib$1"
      [ -s "$SWL/lib$1.so.6" ]; rm -f "$ROOT/dl/$1.deb"
    fi
  done
  SQ=$ROOT/sysdeps; mkdir -p "$SQ/include" "$SQ/lib"
  if [ ! -s "$SQ/include/sqlite3.h" ]; then
    get "$SQLITE_URL" "$SQLITE_SHA" "$ROOT/dl/sqlite3-dev.deb"
    python3 -I -c '
import io, sys, tarfile
d = open(sys.argv[1], "rb").read(); i = 8   # an ar archive: 8-byte magic, then 60-byte member headers
while i < len(d):
    n = d[i:i+16].decode().strip(); s = int(d[i+48:i+58]); i += 60
    if n.startswith("data.tar"):
        t = tarfile.open(fileobj=io.BytesIO(d[i:i+s]))
        for h in ("sqlite3.h", "sqlite3ext.h"):
            open(sys.argv[2] + "/" + h, "wb").write(t.extractfile("./usr/include/" + h).read())
    i += s + (s & 1)
' "$ROOT/dl/sqlite3-dev.deb" "$SQ/include"
    [ -s "$SQ/include/sqlite3.h" ]; rm -f "$ROOT/dl/sqlite3-dev.deb"
  fi
  # the link names the image lacks (it has only the runtime libraries the pinned swift-build loads): libsqlite3.so, and libncurses.so (llbuild's
  # -lncurses), a linker script over libncursesw.so.6 and libtinfo.so.6 as Ubuntu's libncurses-dev writes it (setupterm is in libtinfo)
  lib() { l=$({ ldconfig -p || /sbin/ldconfig -p; } 2>/dev/null | awk -v n="$1" '$1 == n && /x86-64/ { print $NF; exit }')
          for c in /usr/lib/x86_64-linux-gnu/$1 /usr/lib64/$1 /usr/lib/$1; do [ -n "$l" ] || { [ -e "$c" ] && l=$c; }; done
          [ -n "$l" ] || { echo "swift-pod-prep: no $1 on this host" >&2; exit 1; }; echo "$l"; }
  sq=$(lib libsqlite3.so.0); nc=$(lib libncursesw.so.6); ti=$(lib libtinfo.so.6)
  ln -sf "$sq" "$SQ/lib/libsqlite3.so"; echo "INPUT($nc $ti)" > "$SQ/lib/libncurses.so"
  export CPATH=$SQ/include${CPATH:+:$CPATH} LIBRARY_PATH=$SQ/lib${LIBRARY_PATH:+:$LIBRARY_PATH}
  POD_SWIFT_FLAGS="-Xcc -I$SQ/include -Xcxx -I$SQ/include -Xlinker -L$SQ/lib"
}
