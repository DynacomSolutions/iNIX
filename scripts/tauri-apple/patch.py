#!/usr/bin/env python3
"""10.INIX-745: let tauri-cli and tauri-bundler build the macOS .app bundle on a Linux host.

Upstream compiles the macOS bundler (tauri-bundler src/bundle/macos) and the CLI's macOS settings (entitlements, Info.plist merge) only on
macOS hosts (`#[cfg(target_os = "macos")]`). Nothing in that code needs macOS itself: it writes Info.plist with the plist crate, the .icns
with the icns crate, copies files and calls `codesign` and `xattr`, which scripts/tauri-apple/bin replaces with rcodesign and a no-op. This
script widens those gates to Linux hosts and leaves everything else as upstream has it, so the bundle is made by Tauri's own code.

  patch.py --cli DIR --bundler DIR      DIR: an unpacked crate (tauri-cli-X.Y.Z, tauri-bundler-X.Y.Z) from crates.io

Every edit must match; a version whose source moved fails here (exit 1) rather than producing a partly patched CLI.
"""
import argparse, pathlib, re, sys

MAC = '#[cfg(target_os = "macos")]'
ANY = '#[cfg(any(target_os = "macos", target_os = "linux"))]'
MAC_DEP = "[target.'cfg(target_os = \"macos\")'.dependencies.{}]"
ANY_DEP = "[target.'cfg(any(target_os = \"macos\", target_os = \"linux\"))'.dependencies.{}]"


class Patcher:
    def __init__(self, root):
        self.root = pathlib.Path(root)
        self.errors = []

    def sub(self, rel, old, new, count=1):
        """replace the literal `old` exactly `count` times (count=None: one or more)"""
        p = self.root / rel
        s = p.read_text()
        n = s.count(old)
        if n == 0 or (count is not None and n != count):
            self.errors.append(f"{p}: expected {count or '1+'} of {old[:90]!r}, found {n}")
            return
        p.write_text(s.replace(old, new))

    def gate_one_of(self, rel, afters):
        """gate() on the first of AFTERS that the file has (tauri-cli 2.x and 3.x spell some lines differently)"""
        s = (self.root / rel).read_text()
        for after in afters:
            if re.search(r'#\[cfg\(target_os = "macos"\)\](?:\s*\n\s*#\[[^\n]*\])*\s*\n\s*' + re.escape(after), s):
                return self.gate(rel, after)
        self.errors.append(f"{self.root / rel}: no macOS gate before any of {afters}")

    def widen_all(self, patterns, exclude=()):
        """10.INIX-781: every macOS-host gate (and its `not(...)` counterpart) in the files matching PATTERNS (globs under the crate root)
        becomes macOS-or-Linux; at least one file must change"""
        changed = 0
        for pat in patterns:
            for p in sorted(self.root.glob(pat)):
                rel = p.relative_to(self.root).as_posix()
                if any(rel.startswith(e) for e in exclude):
                    continue
                s = p.read_text()
                s2 = s.replace(MAC, ANY).replace('not(target_os = "macos")', 'not(any(target_os = "macos", target_os = "linux"))')
                s2 = s2.replace('cfg_attr(not(any(target_os = "macos", target_os = "linux")), ', 'cfg_attr(not(any(target_os = "macos", target_os = "linux")), ')
                if s2 != s:
                    p.write_text(s2); changed += 1
        if not changed:
            self.errors.append(f"{self.root}: no macOS gate in {patterns}")

    def widen_deps(self):
        """every `[target.'cfg(target_os = "macos")'.dependencies.X]` of Cargo.toml becomes macOS-or-Linux"""
        p = self.root / "Cargo.toml"
        p.write_text(p.read_text().replace("[target.'cfg(target_os = \"macos\")'.dependencies.", "[target.'cfg(any(target_os = \"macos\", target_os = \"linux\"))'.dependencies."))

    def has(self, rel, text):
        return text in (self.root / rel).read_text()

    def gate(self, rel, after, count=1):
        """widen the macOS gate right before `after` (other attribute lines may sit between them)"""
        p = self.root / rel
        s = p.read_text()
        pat = re.compile(r'#\[cfg\(target_os = "macos"\)\]((?:\s*\n\s*#\[[^\n]*\])*\s*\n\s*)(' + re.escape(after) + ')')
        s2, n = pat.subn(ANY.replace('\\', '\\\\') + r'\1\2', s)
        if n != count:
            self.errors.append(f"{p}: expected {count} macOS gate(s) before {after!r}, found {n}")
            return
        p.write_text(s2)


def patch_bundler(b):
    for dep in ("icns", "tauri-macos-sign", "time"):
        b.sub("Cargo.toml", MAC_DEP.format(dep), ANY_DEP.format(dep))
    b.gate("src/bundle.rs", "mod macos;")
    # bundle dispatch: app, ios, dmg arms
    b.gate("src/bundle.rs", "PackageType::MacOsBundle => macos::app::bundle_project")
    b.gate("src/bundle.rs", "PackageType::IosBundle => macos::ios::bundle_project")
    b.gate("src/bundle.rs", "PackageType::Dmg => {")
    # the .app clean-up when only dmg or updater was asked for
    b.sub("src/bundle.rs", MAC + "\n  {\n    // Clean up .app", ANY + "\n  {\n    // Clean up .app")
    # patch_binary: on macOS hosts the app and dmg are not patched; the Linux-host branch would refuse them
    b.sub("src/bundle.rs", '    crate::PackageType::Nsis => b"__TAURI_BUNDLE_TYPE_VAR_NSS",\n    _ => {\n      return Err(crate::Error::InvalidPackageType(\n        package_type.short_name().to_owned(),\n        "Linux".to_owned(),',
          '    crate::PackageType::Nsis => b"__TAURI_BUNDLE_TYPE_VAR_NSS",\n    // 10.INIX-745: as on macOS hosts\n    crate::PackageType::MacOsBundle | crate::PackageType::Dmg => return Ok(()),\n    _ => {\n      return Err(crate::Error::InvalidPackageType(\n        package_type.short_name().to_owned(),\n        "Linux".to_owned(),')
    for t in ("PackageType::IosBundle,", "PackageType::MacOsBundle,", "PackageType::Dmg,"):
        b.gate("src/bundle/settings.rs", t)
    for v in ("TimeError(", "Plist(", "AppleNotarization(", "AppleCodesign("):
        b.gate("src/error.rs", v)
    b.gate("src/error.rs", "#[allow(clippy::enum_variant_names)]")
    # updater: the macOS app archive, chosen by target instead of host
    u = "src/bundle/updater_bundle.rs"
    b.sub(u, '  #[cfg(target_os = "macos")]\n  return bundle_update_macos(bundles);',
          '  #[cfg(target_os = "macos")]\n  return bundle_update_macos(bundles);\n  // 10.INIX-745\n  #[cfg(target_os = "linux")]\n'
          '  if matches!(target_os, TargetPlatform::MacOS) {\n    return bundle_update_macos(bundles);\n  }')
    b.gate(u, "fn bundle_update_macos(")
    b.sub(u, "    create_tar(source_path, &osx_archived_path)", "    create_tar_app(source_path, &osx_archived_path)")
    b.sub(u, MAC + "\nfn create_tar_from_src<", ANY + "\nfn create_tar_from_src_app<")
    b.sub(u, "#[cfg(any(target_os = \"linux\", target_os = \"macos\"))]\nfn create_tar(src_dir: &Path, dest_path: &Path) -> crate::Result<PathBuf> {",
          ANY + "\nfn create_tar_app(src_dir: &Path, dest_path: &Path) -> crate::Result<PathBuf> {\n"
          "  use flate2::{write::GzEncoder, Compression};\n  let dest_file = fs_utils::create_file(dest_path)?;\n"
          "  let gzip_encoder = GzEncoder::new(dest_file, Compression::default());\n"
          "  let gzip_encoder = create_tar_from_src_app(src_dir, gzip_encoder)?;\n  let mut dest_file = gzip_encoder.finish()?;\n"
          "  dest_file.flush()?;\n  Ok(dest_path.to_owned())\n}\n\n" + MAC + "\nfn create_tar_from_src<P: AsRef<Path>, W: Write>(src_dir: P, dest_file: W) -> crate::Result<W> {\n"
          "  create_tar_from_src_app(src_dir, dest_file)\n}\n\n"
          "#[cfg(any(target_os = \"linux\", target_os = \"macos\"))]\nfn create_tar(src_dir: &Path, dest_path: &Path) -> crate::Result<PathBuf> {")


def patch_cli(c):
    for dep in ("plist", "tauri-macos-sign"):
        c.sub("Cargo.toml", MAC_DEP.format(dep), ANY_DEP.format(dep))
    c.gate("src/helpers/mod.rs", "pub mod plist;")
    c.gate("src/error.rs", "MacosSign(")
    r = "src/interface/rust.rs"
    # 2.x: `let entitlements = if let Some(plugin_config)`; 3.x: `let entitlements = {` and a gated fn required_entitlements
    c.gate_one_of(r, ["let entitlements = if let Some(plugin_config)", "let entitlements = {"])
    if c.has(r, "fn required_entitlements("):
        c.gate(r, "fn required_entitlements(")
    if (c.root / "src/runtime/mod.rs").exists() and c.has("src/runtime/mod.rs", "pub fn macos_entitlements("):
        c.gate("src/runtime/mod.rs", "pub fn macos_entitlements(")
    c.sub(r, '  #[cfg(not(target_os = "macos"))]\n  let entitlements = None;',
          '  #[cfg(not(any(target_os = "macos", target_os = "linux")))]\n  let entitlements = None;')
    c.sub(r, '      #[cfg(not(target_os = "macos"))]\n      info_plist: None,\n      #[cfg(target_os = "macos")]\n      info_plist: {',
          '      #[cfg(not(any(target_os = "macos", target_os = "linux")))]\n      info_plist: None,\n      ' + ANY + '\n      info_plist: {')


def patch_cli_ios(c):
    """10.INIX-781: the `tauri ios` subcommands (init, build, xcode-script) and the iOS target of `tauri build`"""
    c.widen_deps()
    c.widen_all(["src/lib.rs", "src/error.rs", "src/helpers/mod.rs", "src/interface/rust.rs", "src/interface/rust/*.rs", "src/mobile/**/*.rs",
                 "src/runtime/*.rs", "src/info/*.rs", "src/build.rs", "src/bundle.rs", "src/dev.rs", "src/init.rs"],
                exclude=("src/mobile/android/",))
    # the IDE build scripts (Xcode's "Build Rust Code") get the CLI's TAURI*, WRY*, CARGO_*, RUST_* variables, not RUSTUP_*: with a RUSTUP_HOME
    # other than ~/.rustup (the setup action's own Rust) the cargo they start picks another toolchain, and swift-rs another sysroot
    c.sub("src/mobile/mod.rs", '      || k.starts_with("RUST_")\n', '      || k.starts_with("RUST_")\n      || k.starts_with("RUSTUP_") // 10.INIX-781\n')


def patch_mobile2(m):
    """cargo-mobile2's `apple` module (Xcode project, xcodebuild, simctl) on Linux hosts; its per-OS helpers (src/os) stay as they are"""
    m.widen_deps()
    m.widen_all(["src/**/*.rs"], exclude=("src/os/", "src/bin/", "src/util/git/", "src/android/"))
    # after the PATH checks, install_all asks gem and brew for outdated packages and installs the Rust Xcode plugin; a Linux runner has
    # neither, and iNIX pins its own tools (xcodegen, the stand-ins in scripts/tauri-apple/bin)
    m.sub("src/apple/deps/mod.rs", "    gem_cache.initialize()?;\n",
          "    #[cfg(target_os = \"linux\")]\n    if true {\n      return Ok(()); // 10.INIX-781\n    }\n    gem_cache.initialize()?;\n")
    # the iOS `cargo build` of Xcode's "Build Rust Code" phase takes the [patch.crates-io] that scripts/tauri-apple/swift_patch.py wrote into
    # gen/apple/.tauri (the Swift build of tauri, tauri-plugin and tauri-utils is gated on a macOS host); no file, no change
    m.sub("src/apple/target.rs",
          "        let color = if force_color { \"always\" } else { \"auto\" };\n        self.cargo(config, metadata, \"build\")\n",
          "        let color = if force_color { \"always\" } else { \"auto\" };\n"
          "        let inix_config = config.project_dir().join(\".tauri\").join(\"inix-cargo.toml\"); // 10.INIX-781\n"
          "        let inix_config = (cfg!(target_os = \"linux\") && inix_config.is_file()).then_some(inix_config);\n"
          "        self.cargo(config, metadata, \"build\")\n")
    m.sub("src/apple/target.rs",
          "                cmd.args([\"--color\", color]);\n                Ok(())\n",
          "                cmd.args([\"--color\", color]);\n                if let Some(f) = &inix_config {\n                    cmd.arg(\"--config\").arg(f);\n                }\n                Ok(())\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cli", required=True)
    ap.add_argument("--bundler", required=True)
    ap.add_argument("--mobile2", help="the unpacked cargo-mobile2 crate of tauri-cli's lock (10.INIX-781: tauri ios on Linux)")
    a = ap.parse_args()
    b, c = Patcher(a.bundler), Patcher(a.cli)
    patch_bundler(b)
    patch_cli(c)
    errs = b.errors + c.errors
    if a.mobile2:
        m = Patcher(a.mobile2)
        patch_cli_ios(c); patch_mobile2(m)
        errs = b.errors + c.errors + m.errors
    for e in errs:
        print("tauri-apple patch:", e, file=sys.stderr)
    if errs:
        return 1
    print("tauri-apple patch: applied to", a.cli, "and", a.bundler)
    return 0


if __name__ == "__main__":
    sys.exit(main())
