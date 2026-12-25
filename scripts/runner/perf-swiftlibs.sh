# 10.INIX-484: sourced by the repro-signed perf cells. usage: . perf-swiftlibs.sh DOWNLOADS WORK
# The pod has no Swift runtime on the loader path: the patched swift-build and the Linux macro plugin need libswiftCore.so. The toolchain's
# libncurses and libtinfo copies must not shadow the system ones (same filter as perf-swiftbuild.sh).
_SW=$1/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr; _L=$2/swb-libs; mkdir -p "$_L"
for _f in "$_SW"/lib/swift/linux/*.so*; do case $_f in */libncurses*|*/libtinfo*) ;; *) ln -sf "$_f" "$_L/";; esac; done
export LD_LIBRARY_PATH=$_L
# Swift Build runs `dsymutil` from PATH (release builds); the bundle's toolset has it. Appended, so the toolchain's own tools win.
export PATH=$PATH:$HOME/.swiftpm/swift-sdks/darwin.artifactbundle/toolset/bin
