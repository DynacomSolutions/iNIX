#!/usr/bin/env python3
"""10.INIX-818: write a vendored copy of the iNIX setup action, for a repository of another GitHub organisation.

GitHub does not let a workflow use a private action of another organisation (docs/consumer-ci.md, "Actions access"). The consumer commits this copy
and runs it as a local action:

  python3 -I scripts/consumer/vendor_action.py --rev COMMIT --dest PATH/.github/actions/inix-apple-toolchain
  - uses: ./.github/actions/inix-apple-toolchain/.github/actions/setup

The copy holds the action folder and the script folders that setup.sh and the key() functions of scripts/ci read for the components
swift, dxrun and rust, and the offline release checks of a macOS app (the layout setup.sh expects: REPO is three folders above the action). It is taken from a commit of iNIX main with git archive,
so file modes are kept and no untracked file gets in. INIX-VENDORED names the commit. Because the artefact keys hash these files, a copy of a main
commit finds the registry bundle of that commit. The xcodeproj component (inix-xcodebuild) is included since 10.INIX-830. Components tauri, cocoapods and launchd need more folders: add them to FOLDERS first.
"""
import argparse, os, subprocess, sys, tarfile, io

FOLDERS = [
    ".github/actions/setup",
    "scripts/ci",
    "scripts/sdk",
    "scripts/darwinuser",
    "scripts/cargo-apple",
    "scripts/lld-arm64e",
    "scripts/lib",
    # 10.INIX-830 (gap G7): the xcodeproj component. setup.sh and swiftpm-driver-inputs.sh, swbuild-inputs.sh read scripts/swiftbuild; setup.sh runs
    # scripts/xcodeproj-ingest/inix_xcodebuild.py (it imports scripts/bundle) and scripts/safari-ext/convert.py
    "scripts/swiftbuild",
    "scripts/xcodeproj-ingest",
    "scripts/safari-ext",
    "scripts/bundle",
]
# single files for the release step of a macOS app (offline Gatekeeper check, bundle seal check): scripts/gatekeeper/static_inputs.py and what it imports
FILES = [
    "scripts/image/no-viraptor/actool",  # native ARM64 fallback for unsupported catalogues
    "scripts/xctest/uitest_layout.py",  # xcuitest_run stages Apple's runner for inix-xcodebuild test
    "scripts/gatekeeper/static_inputs.py",
    "scripts/gatekeeper/apple_roots.py",
    "scripts/gatekeeper/dmg_read.py",
    "scripts/signing/adhoc.py",
    "scripts/hfsdmg/udif_info.py",
    # the stand-ins that make_developer_dir.py copies into the developer folder (its STANDIN_FILES): selftest_vendor_action.py keeps this list equal to it
    "scripts/assets/car.py", "scripts/assets/watchcar.py", "scripts/assets/visioncar.py", "scripts/assets/vtexture.py", "scripts/assets/colourdm2.py",
    "scripts/assets/lzfse.py", "scripts/assets/texturecar.py", "scripts/assets/astc.py", "scripts/assets/iconcar.py", "scripts/assets/rbcpu.py",
    "scripts/assets/icon_tables_509.bin", "scripts/assets/icon_levels_527.bin", "scripts/assets/catalystcar.py", "scripts/assets/icnscat.py",
    "scripts/assets/maccar.py", "scripts/assets/icnsmac.py", "scripts/assets/iconscale.py", "scripts/assets/cgbi.py", "scripts/assets/ciscale_669.py",
    "scripts/assets/tvcar.py", "scripts/assets/radiosity239.py",
    "scripts/assets/unicar.py", "scripts/assets/jpegfile.py", "scripts/assets/heicfile.py", "scripts/assets/stickercar.py", "scripts/assets/vectorcar.py", "scripts/assets/symbolcar.py", "scripts/assets/svgdraw.py", "scripts/assets/pdfdraw.py",
    "scripts/assets/vraster.py", "scripts/assets/vstroke.py", "scripts/assets/syscolours.py",
    "scripts/assets/dither668.bin", "scripts/assets/curve16_718.bin", "scripts/assets/icns_template_544.bin", "scripts/assets/rbcpu_27.json", "scripts/assets/rbcpu_layers.json",
    "scripts/l10n/l10n.py", "scripts/appletools/coredata.py",
    "scripts/appletools/msl.py", "scripts/appletools/mslparse.py", "scripts/appletools/metal.py", "scripts/appletools/llir.py", "scripts/appletools/bcw.py", "scripts/appletools/bitcode.py", "scripts/appletools/airv29.py", "scripts/appletools/reflect.py",
    "scripts/ib/xib2nib.py", "scripts/ib/ibarchive.py", "scripts/ib/nibarchive.py", "scripts/ib/macnib.py", "scripts/ib/appkit.py", "scripts/ib/aksb.py", "scripts/ib/aklayout.py", "scripts/ib/aksizes.py", "scripts/ib/akcolor.py", "scripts/ib/akgrid.py",
    "scripts/ib/aktile.py", "scripts/ib/autolayout.py", "scripts/ib/ib_blobs.py", "scripts/ib/tiling.py", "scripts/ib/cfplist.py",
    "scripts/ib/watchsb.py", "scripts/ib/font_widths_618.json", "scripts/ib/font_metrics_626.json.gz",
    "scripts/metal-wine/textures.py",
]
# tests of the action and of the scripts: no consumer runs them
SKIP = ("selftest_",)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--rev", required=True, help="iNIX commit (full SHA) of main")
    ap.add_argument("--dest", required=True, help="folder to write; it must not exist or must be empty")
    ap.add_argument("--repo", default=os.getcwd(), help="iNIX checkout (default: the current folder)")
    a = ap.parse_args(argv)
    sha = subprocess.run(["git", "-C", a.repo, "rev-parse", "--verify", a.rev + "^{commit}"], check=True, capture_output=True, text=True).stdout.strip()
    if len(a.rev) != 40 or sha != a.rev:
        sys.exit(f"vendor_action: give the full 40-character commit SHA (got {a.rev}, resolves to {sha})")
    if os.path.isdir(a.dest) and os.listdir(a.dest):
        sys.exit(f"vendor_action: {a.dest} is not empty")
    os.makedirs(a.dest, exist_ok=True)
    data = subprocess.run(["git", "-C", a.repo, "archive", "--format=tar", sha, *FOLDERS, *FILES], check=True, capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        keep = [m for m in t.getmembers() if not os.path.basename(m.name).startswith(SKIP)]
        names = [m.name for m in keep if m.isfile()]
        t.extractall(a.dest, members=keep, filter="tar")
    with open(os.path.join(a.dest, "INIX-VENDORED"), "w") as f:
        f.write(f"iNIX commit {sha}\nfolders {' '.join(FOLDERS)}\nfiles {' '.join(FILES)}\ncount {len(names)}\nmade by scripts/consumer/vendor_action.py; do not edit by hand\n")
    print(f"vendor_action: {len(names)} files of {sha[:12]} in {a.dest}")


if __name__ == "__main__":
    main()
