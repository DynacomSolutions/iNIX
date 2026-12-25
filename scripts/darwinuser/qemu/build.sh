#!/bin/sh
# 10.INIX-703: build the pinned qemu-aarch64 (linux-user only, TCG plugins on) that dxrun's DXRUN_NOPATCH lanes run under, with the
# local patch series in patches/ applied in order. Nothing in patches/ is posted upstream.
#   sh scripts/darwinuser/qemu/build.sh PREFIX [WORKDIR]
#   PREFIX: install prefix, e.g. .data/DynacomSolutions/iNIX/toolchains/qemu-11.1.3-inix  (gives PREFIX/bin/qemu-aarch64)
#   WORKDIR: where the tarball is fetched and built (default /var/tmp/inix-703/qemu-build); QEMU_TARBALL=path skips the fetch.
# Patches:
#   0001  linux-user/aarch64: PR_PAC_SET_ENABLED_KEYS / PR_PAC_GET_ENABLED_KEYS (per-thread SCTLR_EL1 EnIA/EnIB/EnDA/EnDB), as in Linux
#         arch/arm64/kernel/pointer_auth.c. XNU runs arm64 (non-arm64e) programs with these keys off; dxrun asks for that through the prctl.
#   0002  target/arm: a TCG CPU property pauth-fpac-combined (default on). Off gives FEAT_FPAC without FEAT_FPACCOMBINE (APA/API 0b0100):
#         AUT* traps on a failed authentication, the combined BRAA/RETAA/LDRAA do not and use the corrupted pointer. That is what the
#         Mac's crash reports show (EXC_ARM_PAC_FAIL from AUT*, a translation fault after BRAA; 10.INIX-724).
#   0003  linux-user/aarch64: PR_INIX_SET_FAST_BRK (0x494e4958) fast-brk trampoline for Darwin syscalls (14.806). Bypasses SIGTRAP,
#         4.5 KiB rt_sigframe + FPSIMD save/restore, and host rt_sigprocmask on brk #0x7dd / brk #0x7dc while falling back to normal
#         SIGTRAP for sigreturn, sigprocmask, pthread_sigmask, and bsdthread_create.
#   0004  accel/tcg: shift AArch64 PC by 2 and fold upper bits in user-mode tb_jmp_cache_hash_func (14.806) so 4-byte aligned PCs
#         use all 4096 jump-cache buckets with zero extra memory.
#   0005  target/arm: lazy user-mode BTI tracking (14.806) skips BTYPE tracking and guarded-page checks until a guest maps a
#         PROT_BTI page, eliminating duplicate TBs and indirect-branch helper calls for non-BTI guests.
#   0006  accel/tcg: enlarge user-mode tb_jmp_cache to 16384 entries (14 bits), devirtualize arm_get_tb_cpu_state in
#         helper_lookup_tb_ptr for LTO inlining, and raise user-mode default TCG code buffer to 256 MiB (14.806).
#   0007  target/arm: user-mode fast path in pauth_helper.c (14.806) bypasses aa64_va_parameters, pauth_check_trap,
#         and pauth_key_enabled register-table overhead on every PAC/AUT/XPAC instruction.
#   0008  accel/tcg: user-mode direct cross-page TB chaining in translator_use_goto_tb and elision of unused
#         can_do_io stores in translator_loop (14.806).
#   0009  target/arm & accel/tcg: user-mode fast path in inix_get_tb_cpu_state / helper_lookup_tb_ptr and fused
#         autia/autib_combined[_bl]_lookup helpers for RETAA/RETAB/BRA*/BLRA* (14.806).
#   0010  target/arm: user-mode inline 48-bit VA + TBI0 + xxHash64 fast paths in pauth_addpac, pauth_auth, and pauth_strip (14.806).
#   0011  accel/tcg & target/arm: user-mode frameless helper_lookup_tb_ptr hit path and TCG_CALL_NO_RWG_SE on pac* helpers (14.806).
#   0012  target/arm: user-mode 2-multiply 128-bit wymix keyed hash for pauth-impdef instead of 12-multiply qemu_xxhash64_4 (14.806).
#   0013  target/arm: user-mode SP TBI elision, tighter shift-based TBI0 stripping, and TSO-friendly RCsc/RCpc barriers (14.806).
#   0014  target/arm: user-mode intra-TB untagged-register TBI elision and clean-base TBI hoisting (14.806).
#   0015  target/arm: the user-mode counter runs at 24 MHz, as on Apple's machines (mo-4zvmmv). Swift's runtime has that number built in.
# Needs: cc, python3, meson's bundled copy (qemu ships it), ninja, pkg-config, glib-2.0, zlib. Run it in a bounded scope, e.g.
#   systemd-run --user --scope -p IOWeight=10 -p CPUWeight=20 -p RuntimeMaxSec=3600 sh scripts/darwinuser/qemu/build.sh PREFIX
set -eu
VERSION=11.1.3
SHA256=5a8289c7940dc77d3873c81a6c29ba3afe1446fc9d36e77fa1658cdbecb84b22
URL=https://download.qemu.org/qemu-$VERSION.tar.xz
here=$(cd "$(dirname "$0")" && pwd)
prefix=${1:?usage: build.sh PREFIX [WORKDIR]}
work=${2:-/var/tmp/inix-703/qemu-build}
mkdir -p "$work"
tarball=${QEMU_TARBALL:-$work/qemu-$VERSION.tar.xz}
if [ ! -f "$tarball" ]; then curl -sSfL -o "$tarball.part" "$URL" && mv "$tarball.part" "$tarball"; fi
echo "$SHA256  $tarball" | sha256sum -c --quiet -
src=$work/qemu-$VERSION
rm -rf "$src"
tar -C "$work" -xf "$tarball"
for p in "$here"/patches/*.patch; do
  echo "apply $(basename "$p")"
  patch -d "$src" -p1 --forward --quiet < "$p"
done
cd "$src"
extra_cflags="-O3"
if [ "$(uname -m)" = "x86_64" ]; then
  extra_cflags="-O3 -march=x86-64-v3"
fi
if echo 'int f(void){return 0;}' | ${CC:-cc} -x c -c -fzero-call-used-regs=skip -o /dev/null - 2>/dev/null; then
  extra_cflags="$extra_cflags -fzero-call-used-regs=skip"
fi
if echo 'int f(void){return 0;}' | ${CC:-cc} -x c -c -fno-stack-protector -o /dev/null - 2>/dev/null; then
  extra_cflags="$extra_cflags -fno-stack-protector"
fi
./configure --prefix="$prefix" --target-list=aarch64-linux-user --enable-plugins --enable-lto --disable-stack-protector --extra-cflags="$extra_cflags" \
  --disable-system --disable-tools --disable-docs \
  --disable-werror --disable-download >"$work/configure.log" 2>&1 || { tail -30 "$work/configure.log"; exit 1; }
make -j"${JOBS:-$(nproc)}" >"$work/make.log" 2>&1 || { tail -40 "$work/make.log"; exit 1; }
make install >"$work/install.log" 2>&1 || { tail -20 "$work/install.log"; exit 1; }
# Record what was built: the tarball, each patch and the binary.
{
  echo "qemu $VERSION $SHA256"
  for p in "$here"/patches/*.patch; do echo "patch $(basename "$p") $(sha256sum "$p" | cut -d' ' -f1)"; done
  echo "bin qemu-aarch64 $(sha256sum "$prefix/bin/qemu-aarch64" | cut -d' ' -f1)"
} > "$prefix/BUILDINFO"
"$prefix/bin/qemu-aarch64" --version | head -1
echo "$prefix/bin/qemu-aarch64"
