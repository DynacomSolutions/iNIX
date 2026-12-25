#!/usr/bin/env python3
"""mo-734w4v: make the installer package of a signed macOS app on Linux. The package installs the app in /Applications.

  package-macos.py --app DesktopTest.app --out DesktopTest.pkg [--installer-p12 FILE --installer-password-file FILE] [--rcodesign BIN]
  package-macos.py --self-test

Sign, notarise and staple the app first with `scripts/distribute/dist.py`: the package carries the app as it is. README.md has the whole flow.
With a Developer ID Installer certificate this script signs the package, and `dist.py notarise --path DesktopTest.pkg --staple --mode real` notarises it.
Without that certificate the package is unsigned. Gatekeeper blocks a double click on it, but `sudo installer -pkg DesktopTest.pkg -target /` installs it."""
import argparse, os, plistlib, re, shutil, subprocess, sys, tempfile

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), "scripts")
sys.path.insert(0, os.path.join(SCRIPTS, "bundle"))
from archive import xar_read, xar_write  # noqa: E402
from assemble import make_macos_pkg  # noqa: E402


def read(pkg):
    with open(pkg, "rb") as f: return xar_read(f.read())  # it checks the table of contents and the checksum of each member


def fix_location(pkg):
    """Installer puts an app that <relocate> lists over another copy of it, for example one in a build folder, and not in /Applications.
    make_macos_pkg lists the app, because Apple's `productbuild --component` does. This writes what pkgbuild writes when BundleIsRelocatable is false."""
    files = {name: data for name, data in read(pkg).items() if data is not None}
    info = next(name for name in files if name.endswith("/PackageInfo"))
    files[info], found = re.subn(rb"<relocate>.*?</relocate>", b"<relocate/>", files[info], flags=re.S)
    assert found == 1, files[info]
    small = {name for name in files if not name.endswith("/Payload")}
    with open(pkg, "wb") as f: f.write(xar_write(files, gz=small, dirmode=0o700, bare={info, "Distribution"}))


def make(app, out, p12=None, password_file=None, rcodesign=None):
    with open(os.path.join(app, "Contents/Info.plist"), "rb") as f: min_os = plistlib.load(f)["LSMinimumSystemVersion"]
    with tempfile.TemporaryDirectory(prefix="inix-pkg-") as d:
        pkg = make_macos_pkg(app, os.path.join(d, "unsigned.pkg"), min_os=min_os)  # min_os selects the layout that Apple's productbuild writes
        fix_location(pkg)
        if p12:
            unsigned, pkg = pkg, os.path.join(d, "signed.pkg")
            subprocess.run([rcodesign, "sign", "--p12-file", p12, "--p12-password-file", password_file, unsigned, pkg], check=True)
        shutil.copyfile(pkg, out)
    print(f"package-macos: {out} ({'signed' if p12 else 'unsigned'})")


def self_test():
    with tempfile.TemporaryDirectory(prefix="inix-pkg-test-") as d:
        app, pkg, tool = (os.path.join(d, n) for n in ("Fixture.app", "Fixture.pkg", "rcodesign"))
        subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "distribute/dist.py"), "fixture-app", "--out", app, "--name", "Fixture"], check=True, stdout=subprocess.DEVNULL)

        def signing_tool(script):
            with open(tool, "w") as f: f.write("#!/bin/sh\n" + script)
            os.chmod(tool, 0o755)

        make(app, pkg)
        files = read(pkg)
        info = next(v for n, v in files.items() if n.endswith("PackageInfo"))
        assert b'install-location="/Applications"' in info and b'path="./Fixture.app"' in info and b"<relocate/>" in info, info
        assert b'<os-version min="14.0"/>' in files["Distribution"], files["Distribution"]

        os.remove(pkg)
        signing_tool(f'[ "$1 $2 $3 $4 $5" = "sign --p12-file id.p12 --p12-password-file id.txt" ] && cp "$6" "$7" && touch {d}/signed\n')
        make(app, pkg, "id.p12", "id.txt", tool)
        assert os.path.exists(d + "/signed") and read(pkg) == files, "the package was not signed"

        os.remove(pkg)
        signing_tool("exit 3\n")
        try: make(app, pkg, "id.p12", "id.txt", tool)
        except subprocess.CalledProcessError: assert not os.path.exists(pkg), "a package that was not signed must not be written"
        else: raise AssertionError("a signing tool that fails must stop the script")
    print("package-macos: self-test ok")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--app"); ap.add_argument("--out")
    ap.add_argument("--installer-p12"); ap.add_argument("--installer-password-file")
    ap.add_argument("--rcodesign", default=os.environ.get("INIX_RCODESIGN") or shutil.which("rcodesign"))
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test: return self_test()
    if not (a.app and a.out): ap.error("--app and --out are needed")
    if bool(a.installer_p12) != bool(a.installer_password_file): ap.error("--installer-p12 and --installer-password-file go together")
    if a.installer_p12 and not a.rcodesign: ap.error("rcodesign is needed to sign")
    make(a.app.rstrip("/"), a.out, a.installer_p12, a.installer_password_file, a.rcodesign)


if __name__ == "__main__":
    main()
