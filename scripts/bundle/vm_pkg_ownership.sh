#!/bin/bash
# 10.INIX-603: owners and modes Apple's productbuild and pkgbuild write into the Payload cpio and the Bom, on the scripts/bundle/pkg_ownership.py fixture
# (regular members plus 0600 and 0700 private ones). Prints the oracle lines that docs/research/oracle/productbuild-ownership.txt records. No account, nothing signed.
set -u
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT; umask 022
P="python3 -I scripts/bundle/pkg_ownership.py"
echo "--- tools: $(sw_vers -productVersion) $(xcodebuild -version 2>/dev/null | tr '\n' ' ') id=$(id -u):$(id -g) umask=$(umask)"
printf 'int main(void){return 0;}\n' > "$W/m.c"
xcrun clang -arch arm64 -mmacosx-version-min=26.0 "$W/m.c" -o "$W/App" || { echo "clang failed: stub executable"; rm -f "$W/App"; }
$P fixture "$W/f" $( [ -f "$W/App" ] && echo "$W/App" )
echo "--- fixture on disk (mode uid gid path)"; (cd "$W/f" && find . -exec stat -f '%p %u %g %N' {} + | sort -k4)
echo "--- productbuild --component App.app /Applications"; productbuild --component "$W/f/App.app" /Applications "$W/component.pkg"; echo "rc=$?"
echo "=====PRODUCTBUILD-MEMBERS-BEGIN====="; $P dump "$W/component.pkg"; echo "=====PRODUCTBUILD-MEMBERS-END====="
echo "--- lsbom -p mugf (Apple's reader)"; pkgutil --expand "$W/component.pkg" "$W/x" && lsbom -p mugf "$W"/x/*.pkg/Bom
echo "--- cpio -itv of the Payload (Apple's reader)"; mkdir -p "$W/c"; (cd "$W/c" && gzip -dc "$W"/x/*.pkg/Payload | cpio -itv 2>&1 | head -40)
echo "--- pkgbuild --root --install-location /Applications (default ownership)"; mkdir -p "$W/root"; cp -Rp "$W/f/App.app" "$W/root/"
pkgbuild --root "$W/root" --identifier dev.inix.throwaway --version 1.0 --install-location /Applications "$W/pkgbuild.pkg"; echo "rc=$?"
echo "=====PKGBUILD-MEMBERS-BEGIN====="; $P dump "$W/pkgbuild.pkg"; echo "=====PKGBUILD-MEMBERS-END====="
echo "--- pkgbuild --ownership preserve"; pkgbuild --root "$W/root" --identifier dev.inix.throwaway --version 1.0 --install-location /Applications --ownership preserve "$W/preserve.pkg"; echo "rc=$?"
echo "=====PRESERVE-MEMBERS-BEGIN====="; $P dump "$W/preserve.pkg"; echo "=====PRESERVE-MEMBERS-END====="
