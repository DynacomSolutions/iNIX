set -e
W=<data-dir>/scratch/20261206-ubt-mac; BR=<data-dir>/roots/inix-866-home/dxroot-inputs/cache/c40bc1a2140fd9377160becb66cf270a/root; L=<data-dir>/roots/inix-866-home/xcode-inputs/downloads/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin; X=<data-dir>/roots/inix-866-home/xcode-inputs/downloads/xcode-27-cirrus
r=$W/root4; rm -rf $r; mkdir -p $r
for e in $(ls -A $BR); do [ $e = Applications ] || [ $e = usr ] || ln -s $BR/$e $r/$e; done
cp -a $W/../20261205-unreal-measure/root2/.inix-dxroot $W/../20261205-unreal-measure/root2/.cryptex-done $r/ 2>/dev/null || true
mkdir $r/usr; for e in $(ls -A $BR/usr); do [ $e = bin ] || ln -s $BR/usr/$e $r/usr/$e; done
mkdir $r/usr/bin; for e in $(ls -A $BR/usr/bin); do ln -s $BR/usr/bin/$e $r/usr/bin/$e; done
for s in xcode-select xcodebuild xcrun plutil; do cp $W/standins/$s $r/usr/bin/$s; done
d=$r/Applications/Xcode_27.1.app/Contents/Developer; mkdir -p $d/Toolchains/XcodeDefault.xctoolchain/usr/bin $d/Platforms/MacOSX.platform/Developer/SDKs
for t in clang clang++ ld64.lld llvm-ar llvm-libtool-darwin llvm-lipo llvm-strip llvm-nm llvm-objdump llvm-dsymutil llvm-install-name-tool llvm-ranlib llvm-size llvm-otool; do [ -e $L/$t ] && ln -s $L/$t $d/Toolchains/XcodeDefault.xctoolchain/usr/bin/$t; done
b=$d/Toolchains/XcodeDefault.xctoolchain/usr/bin
ln -s $L/ld64.lld $b/ld; ln -s $L/llvm-ar $b/ar; ln -s $L/llvm-libtool-darwin $b/libtool; ln -s $L/llvm-lipo $b/lipo; ln -s $L/llvm-strip $b/strip; ln -s $L/llvm-nm $b/nm; ln -s $L/llvm-dsymutil $b/dsymutil; ln -s $L/llvm-install-name-tool $b/install_name_tool; ln -s $L/llvm-ranlib $b/ranlib
for s in MacOSX.sdk MacOSX27.0.sdk MacOSX27.sdk; do ln -s $X/sdks/MacOSX.platform/Developer/SDKs/$s $d/Platforms/MacOSX.platform/Developer/SDKs/$s; done
echo ok
# hard link (not symlink) so clang finds its own InstalledDir inside the toolchain: libc++ of the SDK and the resource dir
T=$d/Toolchains/XcodeDefault.xctoolchain/usr
for n in clang clang++; do rm $T/bin/$n; ln $L/clang-23 $T/bin/$n; done
mkdir -p $T/include/c++ $T/lib; ln -s $X/sdks/MacOSX.platform/Developer/SDKs/MacOSX.sdk/usr/include/c++/v1 $T/include/c++/v1; ln -s $L/../lib/clang $T/lib/clang
rm -f $b/ld; printf '#!/bin/sh\nexec %s/ld64.lld "$@"\n' $L > $b/ld; chmod +x $b/ld
# 15.813 pass 2: real folder for usr/libexec with PlistBuddy stand-in, and the translating ld in the toolchain
rm $r/usr/libexec; mkdir $r/usr/libexec; for e in $(ls -A $BR/usr/libexec); do ln -s $BR/usr/libexec/$e $r/usr/libexec/$e; done
cp $W/standins/PlistBuddy $r/usr/libexec/PlistBuddy
cp $W/standins/ld $b/ld; chmod +x $b/ld
# xcodebuild stand-in in the Developer folder too (UBT runs $DEVELOPER_DIR/usr/bin/xcodebuild)
mkdir -p $d/usr/bin; cp $W/standins/xcodebuild $d/usr/bin/xcodebuild; chmod +x $d/usr/bin/xcodebuild
