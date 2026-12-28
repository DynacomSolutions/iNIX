# shellcheck shell=sh
# Source from recipes that install Linux binaries. This is the architecture
# of the process running the tools. The Apple target is independent of it.
case $(uname -m) in
  aarch64|arm64)
    linux_arch=aarch64
    deb_arch=arm64
    GO_SHA=fe4789e92b1f33358680864bbe8704289e7bb5fc207d80623c308935bd696d49
    llvm_arch=ARM64
    swift_suffix=-aarch64
    SWIFT_SHA=b85dd70e204bc363ce62f1e35bd1887810d0e04487d13de8fd9d042635972f45
    LLVM_SHA=56d005e339c979a696ed6c244e6472e16f3b1371e48987a07e6145bda7ee0d03
    RCS_SHA=4af92c87ddf52f5f2d1258a3b4e56c7dcb8f1b2468df744976c5f139e031961f
    OAM_SHA=31afdcbcd6700559d4ecd7f0e59b57fd758a8ae5fdae78f9965b372c0f59758f
    NCURSES_SHA=bb5013fc7f24f3ed740d50449bfea3fb4ffce1e33787b6bc7f82ea3d377bc03c
    TINFO_SHA=baef0f6776f84c7eed4f1146d6e5774689567dad43216894d41da02e6608e4b3
    SQLITE_SHA=cca1f981b5c4aedd7468478ebf538d8cb3465a3bad37710f8a85d661e1d046bf
    ;;
  x86_64|amd64)
    linux_arch=x86_64
    deb_arch=amd64
    GO_SHA=5c2c3b16caefa1d968a94c1daca04a7ca301a496d9b086e17ad77bb81393f053
    llvm_arch=X64
    swift_suffix=
    SWIFT_SHA=7d246c7114077ad01dba4ad897628446ada4c489d6c7dbcf39ae3f25cbe17e8b
    LLVM_SHA=ca9fe385a5d9e2d88132dc0e23a00e9f87f38fa75f67207b5e457d208e71d013
    RCS_SHA=dbe85cedd8ee4217b64e9a0e4c2aef92ab8bcaaa41f20bde99781ff02e600002
    OAM_SHA=bc804ac517a4f1df270bacb655c9f7f57635bb4484dd536740b2516ae7a7b441
    NCURSES_SHA=72300f09f02669c06c99b641ea795d52300ec7eb65eaccddf7bc3b72934f0ef5
    TINFO_SHA=072d908f38f51090ca28ca5afa3b46b2957dc61fe35094c0b851426859a49a51
    SQLITE_SHA=afb550eb103e717000a2c7adae2e06e3eebd2952bf7d243ae2f1ca8594307563
    ;;
  *) echo "iNIX has no Linux toolchain for $(uname -m)" >&2; return 2 ;;
esac

GO_URL=https://go.dev/dl/go1.26.5.linux-$deb_arch.tar.gz
swift_tree=swift-6.4.1-RELEASE-ubuntu24.04$swift_suffix
llvm_tree=LLVM-23.1.3-Linux-$llvm_arch
rcs_tree=apple-codesign-0.29.0-$linux_arch-unknown-linux-musl
SWIFT_URL=https://download.swift.org/swift-6.4.1-release/ubuntu2404$swift_suffix/swift-6.4.1-RELEASE/$swift_tree.tar.gz
LLVM_URL=https://github.com/llvm/llvm-project/releases/download/llvmorg-23.1.3/$llvm_tree.tar.xz
RCS_URL=https://github.com/indygreg/apple-platform-rs/releases/download/apple-codesign%2F0.29.0/$rcs_tree.tar.gz
OAM_URL=https://github.com/xtool-org/OpenAppleMacros/releases/download/v1.3.0/OpenAppleMacrosServer-$linux_arch
# The Debian archives include data.tar.xz, which Python can read without zstd.
NCURSES_URL=https://deb.debian.org/debian/pool/main/n/ncurses/libncurses6_6.4-4_$deb_arch.deb
TINFO_URL=https://deb.debian.org/debian/pool/main/n/ncurses/libtinfo6_6.4-4_$deb_arch.deb
SQLITE_URL=https://deb.debian.org/debian/pool/main/s/sqlite3/libsqlite3-dev_3.40.1-2+deb12u2_$deb_arch.deb

# Old probes use the names of the original x86-64 archives as layout
# constants. In an ARM64 bundle, keep relative links to the native trees.
# No tool from the other architecture is installed or executed.
linux_download_links() {
  [ "$linux_arch" = aarch64 ] || return 0
  linux_download_link "$llvm_tree" "$1/llvm-23.1.3/LLVM-23.1.3-Linux-X64" || return 1
  linux_download_link "$swift_tree" "$1/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04"
}

# Refuse to hide a stale x86-64 directory on a reused build volume.
linux_download_link() {
  [ "$(readlink "$2" 2>/dev/null)" = "$1" ] || ln -sT "$1" "$2"
}
