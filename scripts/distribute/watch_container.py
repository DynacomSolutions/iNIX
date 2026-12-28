#!/usr/bin/env python3
"""mo-4zvmmv: the iPhone container of a standalone watchOS app, and an offline check of the finished artefact. dist.py watch-container and watch-check
call this file, and bundle/export_archive.py does when it exports a watch-only archive for App Store Connect.

App Store Connect refused a Payload that holds only the watch app (90100, 90508, 90870; docs/research/inix-592-asc-validate.md). It accepted an iPhone app
with ITSWatchOnlyContainer and LSApplicationLaunchProhibited that holds the watch app (WKWatchOnly) in Watch/ (watchonly-stub, the same note). Apple's
open-source Swift Build names this product com.apple.product-type.application.watchapp2-container (DarwinProductTypes.xcspec).

The container executable is compiled from STUB_SOURCE with clang and an iPhoneOS SDK, or given as a file. No Apple binary is copied.
Versions, names and toolchain keys come from the watch app, the SDK name and version from the executable. The icon comes from the watch app's Assets.car, or
from a 1024 px PNG. Nothing here signs, reads a secret or uses the network. CMS integrity and profile membership are checked offline.
Only the exporter with --apple-root also checks the profile's chain of trust.
"""
import datetime, json, os, plistlib, shutil, ssl, struct, subprocess, sys, tempfile, zipfile, zlib
from xml.parsers.expat import ExpatError

HERE = os.path.dirname(os.path.realpath(__file__)); SCRIPTS = os.path.dirname(HERE)
for _d in ("bundle", "assets", "signing", "asc-upload", "lib"):  # append: bundle/dist.py must not hide distribute/dist.py
    if os.path.join(SCRIPTS, _d) not in sys.path: sys.path.append(os.path.join(SCRIPTS, _d))
import adhoc, assemble, common, safe_extract, sig_dump, signlib  # noqa: E402
import build_artefacts as B  # noqa: E402  ORIENT and TOOLCHAIN, as the accepted container was stamped

STUB_SOURCE = "int main(void) { return 0; }\n"  # LSApplicationLaunchProhibited: the container never launches
IOS_MIN = "15.0"  # IPHONEOS_DEPLOYMENT_TARGET of the watchapp2-container product type (Swift Build, DarwinProductTypes.xcspec)
DEVICE_FAMILY = (1,)  # iPhone
WATCH_SUFFIX = ".watchkitapp"  # Xcode's watch-only template: container ID, then the watch app ID with this suffix
LAUNCH_KEYS = ("UILaunchStoryboardName", "UILaunchStoryboards", "UILaunchScreen", "UILaunchScreens")  # the list in Apple's 90870 message
CONTAINER_KEYS = ("ITSWatchOnlyContainer", "LSApplicationLaunchProhibited")
# mo-4zvmmv: names the container folder already uses, so its executable cannot have them (an app named Watch.app is legal)
TAKEN = ("watch", "info.plist", "pkginfo", "assets.car", "frameworks", "plugins", "_codesignature", "embedded.mobileprovision")


class Refused(ValueError): pass


def plist(path):
    """The dictionary of a plist file. ValueError for a malformed file or another root type (mo-4zvmmv)."""
    with open(path, "rb") as f:
        try: info = plistlib.load(f)
        except ExpatError as e: raise ValueError(f"malformed XML plist: {e}")
    if not isinstance(info, dict): raise ValueError("the plist is not a dictionary")
    return info


def write_plist(path, info):
    with open(path, "wb") as f: plistlib.dump(info, f, fmt=plistlib.FMT_BINARY)


def is_standalone_watch_app(app):
    """True for a flat watchOS app with WKApplication and no companion: the shape that needs a container before App Store Connect takes it."""
    try: i = plist(os.path.join(app, "Info.plist"))
    except (OSError, ValueError): return False
    return i.get("CFBundleSupportedPlatforms") == ["WatchOS"] and i.get("WKApplication") is True and "WKCompanionAppBundleIdentifier" not in i


def watch_product(info):
    """Include malformed and simulator watch products so store export cannot fall back to a bare watch Payload."""
    return (info.get("CFBundleSupportedPlatforms") in (["WatchOS"], ["WatchSimulator"]) or
            info.get("DTPlatformName") in ("watchos", "watchsimulator") or info.get("WKApplication") is True or info.get("WKWatchOnly") is True)


def is_watch_container(root, children):
    """Recognise a watch-only container even if it lost a flag. An ordinary companion stays on the iOS path."""
    return (root.get("ITSWatchOnlyContainer") is True or any(i.get("WKWatchOnly") is True for i in children)
            or (root.get("LSApplicationLaunchProhibited") is True and bool(children)))


def executable(bundle, info):
    name = info.get("CFBundleExecutable")
    if not valid_file_name(name): raise Refused(f"CFBundleExecutable: need a file name in {os.path.basename(bundle)}, got {name!r}")
    path = os.path.join(bundle, name)
    if os.path.islink(path): raise Refused(f"CFBundleExecutable: {name} is a symbolic link")
    return path


def device_images(path, platform):
    """Map each device architecture to its load commands. Check every actual Mach-O header, including the second slice."""
    try:
        arch = common.slices(path)
        images = common.macho_slices(path)
    except (OSError, ValueError, struct.error): return {}
    allowed = ("arm64", "arm64_32") if platform == "watchos" else ("arm64",)
    if len(arch) != len(images) or any(c not in allowed for c, _, _ in arch): return {}
    if any(m["platform"] != common.PLATFORMS[platform][2] or m["filetype"] != 2 for m in images): return {}
    return {a[0]: m for a, m in zip(arch, images)}


def padded(version):
    """A version as three numbers, so that 15 equals 15.0."""
    try: k = common.ver_key(version)
    except ValueError: raise Refused(f"MinimumOSVersion: {version!r} is not a version")
    return k + (0,) * (3 - len(k))


def overlaps(a, b):
    """True when one path is, holds or lies in the other."""
    a, b = os.path.realpath(a), os.path.realpath(b)
    return a == b or a.startswith(b + os.sep) or b.startswith(a + os.sep)


def check_outputs(source, out, xcarchive=None, ipa=None, stub=None, icon=None):
    """mo-4zvmmv: refuse, before anything is written, an output that would replace or change an input or another output."""
    seen = [(n, p) for n, p in (("--input", source), ("--stub", stub), ("--icon", icon)) if p]
    for flag, path in (("--out", out), ("--xcarchive", xcarchive), ("--ipa", ipa)):
        if not path: continue
        for other, p in seen:
            if overlaps(path, p): raise Refused(f"{flag} must not be, hold or lie in {other}: {path}")
        seen.append((flag, path))


def apps_in(folder):
    return sorted(n for n in os.listdir(folder) if n.endswith(".app")) if os.path.isdir(folder) else []


def guard_tree(root, label):
    """Refuse a folder that is a symbolic link or holds an absolute or escaping symbolic link."""
    if os.path.islink(root): raise Refused(f"{label}: symbolic link '{os.path.basename(root)}' is refused")
    for dp, dn, fn in os.walk(root):
        for n in dn + fn:
            full = os.path.join(dp, n)
            if not os.path.islink(full): continue
            rel = os.path.relpath(full, root)
            if os.path.isabs(os.readlink(full)) or not safe_extract.inside(root, rel):
                raise Refused(f"{label}: unsafe symbolic link '{rel}' in {os.path.basename(root)}")


def input_app(path):
    """(watch app, archive or None) from a .app or an .xcarchive whose only app is in Products/Applications."""
    path = os.path.abspath(path).rstrip("/")
    if path.endswith(".app") and os.path.isdir(path):
        if os.path.islink(path): raise Refused(f"ApplicationPath: symbolic link '{os.path.basename(path)}' is refused")
        return path, None
    if path.endswith(".xcarchive") and os.path.isdir(path):
        if os.path.islink(path): raise Refused(f"ApplicationPath: symbolic link '{os.path.basename(path)}' is refused")
        prod = os.path.join(path, "Products"); d = os.path.join(prod, "Applications")
        if os.path.islink(prod) or os.path.islink(d): raise Refused("ApplicationPath: Products/Applications is a symbolic link")
        found = apps_in(d)
        if len(found) != 1: raise Refused(f"ApplicationPath: the archive holds {len(found)} apps in Products/Applications; need exactly one watch app")
        app = os.path.join(d, found[0])
        if os.path.islink(app): raise Refused(f"ApplicationPath: symbolic link '{found[0]}' is refused")
        return app, path
    raise Refused(f"the input is not a .app or .xcarchive folder: {path}")


# --- icon ---

def car_images(car_path):
    """{facet: [(row, rendition bytes)]} of an Assets.car."""
    import carread
    with open(car_path, "rb") as f: data = f.read()
    out = {}
    try:
        for k, c, facet in carread.renditions(data): out.setdefault(facet, []).append((carread.base(k, c, facet), c))
    except Exception as e: raise Refused(f"CFBundleIcons: Assets.car cannot be read ({type(e).__name__}: {str(e)[:100]})")
    return out


def icon_name(info):
    icons = info.get("CFBundleIcons")
    p = icons.get("CFBundlePrimaryIcon") if isinstance(icons, dict) else None
    return (p.get("CFBundleIconName") if isinstance(p, dict) else p) or info.get("CFBundleIconName")


def has_icon_content(app, info):
    car = os.path.join(app, "Assets.car"); name = icon_name(info)
    try: return bool(name) and os.path.isfile(car) and name in car_images(car)
    except Refused: return False


def plain_png(w, h, rgba):
    """8-bit RGBA PNG with IHDR, IDAT and IEND only: the icon writer refuses a source PNG with other chunks (4.INIX-635)."""
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    raw = b"".join(b"\0" + rgba[y * w * 4:(y + 1) * w * 4] for y in range(h))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw, 9)) + ch(b"IEND", b"")


def icon_png_from_car(car_path, name):
    """The 1024 px watch icon of the input's Assets.car as PNG bytes. Only the pixel forms carread.py decodes, and only an opaque icon."""
    import carread, watchcar
    for row, c in car_images(car_path).get(name, []):
        if row["layout"] != 12 or row["size"] != "1024x1024": continue
        try:
            if c[24:28] == b"BGRA":
                _, _, rows = watchcar.csi_pixels(c); raw = b"".join(carread.opaque(c, rows))
                rgba = bytearray(raw); rgba[0::4], rgba[2::4] = raw[2::4], raw[0::4]
            elif c[24:28] == watchcar.GA8:
                ga = watchcar.ga8_bytes(c); rgba = bytearray(2 * len(ga)); rgba[0::4] = rgba[1::4] = rgba[2::4] = ga[0::2]; rgba[3::4] = ga[1::2]
            else: break
        except ValueError: break
        if any(a != 255 for a in rgba[3::4]): raise Refused(f"CFBundleIcons: the icon '{name}' has transparent pixels; give an opaque 1024 px PNG with --icon (export: --watch-icon)")
        return plain_png(1024, 1024, bytes(rgba))
    raise Refused(f"CFBundleIcons: cannot take a 1024 px image of '{name}' from the watch app's Assets.car; give it with --icon PNG (export: --watch-icon)")


def valid_file_name(name):
    """Plain single-segment name: no path separators, NUL, '.' or '..'."""
    return isinstance(name, str) and bool(name) and "/" not in name and "\\" not in name and "\0" not in name and name not in (".", "..")


def ios_icon(work, name, png):
    """(Assets.car path, [loose PNG paths], partial Info.plist) of a single-size iOS app icon (assets/watchcar.py)."""
    import watchcar
    if not valid_file_name(name): raise Refused(f"CFBundleIcons: invalid icon name {name!r}")
    if png[:8] != b"\x89PNG\r\n\x1a\n" or png[16:24] != struct.pack(">II", 1024, 1024): raise Refused("CFBundleIcons: the icon must be a 1024x1024 PNG")
    cat = os.path.join(work, "Icon.xcassets"); d = os.path.join(cat, name + ".appiconset"); os.makedirs(d)
    with open(os.path.join(d, "icon.png"), "wb") as f: f.write(png)
    with open(os.path.join(d, "Contents.json"), "w") as f:
        json.dump({"images": [{"filename": "icon.png", "idiom": "universal", "platform": "ios", "size": "1024x1024"}], "info": {"author": "inix", "version": 1}}, f)
    try: car, partial = watchcar.compile_catalogues([cat], IOS_MIN, name, None, False, "iphoneos")
    except watchcar.CarError as e: raise Refused(f"CFBundleIcons: {e.msg}")
    out = os.path.join(work, "Assets.car"); loose = []
    with open(out, "wb") as f: f.write(car)
    for fn, data in watchcar.LOOSE_FILES.items():
        loose.append(os.path.join(work, fn))
        with open(loose[-1], "wb") as f: f.write(data)
    return out, loose, partial


# --- stub and SDK ---

def sdk_facts(sdk):
    """(canonical name, version, build or None) of an iPhoneOS SDK folder."""
    try:
        with open(os.path.join(sdk, "SDKSettings.json")) as f: j = json.load(f)
        name, ver = j["CanonicalName"], j["Version"]
    except (OSError, ValueError, KeyError) as e: raise Refused(f"DTSDKName: {sdk} has no readable SDKSettings.json ({type(e).__name__})")
    if not name.startswith("iphoneos"): raise Refused(f"DTSDKName: --ios-sdk must be an iPhoneOS SDK, not {name}")
    try: build = plist(os.path.join(sdk, "System/Library/CoreServices/SystemVersion.plist")).get("ProductBuildVersion")
    except (OSError, ValueError): build = None
    return name, ver, build


def make_stub(work, stub, sdk, clang, min_os):
    """The container executable: the given file, or STUB_SOURCE compiled for arm64 iOS with clang and lld."""
    if not stub:
        clang = clang or os.environ.get("INIX_CLANG") or shutil.which("clang")
        if not sdk or not clang: raise Refused("CFBundleExecutable: the container needs an executable: give --stub FILE (export: --watch-stub), or --ios-sdk DIR with clang and lld (INIX_CLANG)")
        src = os.path.join(work, "stub.c"); stub = os.path.join(work, "stub")
        with open(src, "w") as f: f.write(STUB_SOURCE)
        r = subprocess.run([clang, "-target", f"arm64-apple-ios{min_os}", "-isysroot", sdk, "-fuse-ld=lld", "-o", stub, src], capture_output=True, text=True, timeout=120)
        if r.returncode: raise Refused("CFBundleExecutable: the stub does not compile: " + (r.stderr.strip().splitlines() or ["?"])[0][:200])
    if not os.path.isfile(stub): raise Refused(f"CFBundleExecutable: no stub file {stub}")
    m = device_images(stub, "iphoneos").get("arm64")
    if not m: raise Refused("CFBundleExecutable: the stub is not an arm64 iOS Mach-O executable")
    if padded(m.get("sdk")) == (0, 0, 0): raise Refused("DTSDKName: the stub states no SDK version")
    return stub


# --- builder ---

def container_id(watch_id, bundle_id, watch_bundle_id):
    """(container ID, watch app ID): the watch app ID must be below the container ID."""
    wid = watch_bundle_id or watch_id
    cid = bundle_id or (wid[:-len(WATCH_SUFFIX)] if wid.endswith(WATCH_SUFFIX) else None)
    if not cid: raise Refused(f"CFBundleIdentifier: '{wid}' does not end in {WATCH_SUFFIX}; give --watch-container-id on export or --bundle-id on watch-container (and --watch-bundle-id when the watch ID is not below it)")
    if not wid.startswith(cid + "."): raise Refused(f"CFBundleIdentifier: the watch app ID '{wid}' must be below the container ID '{cid}' (give --watch-bundle-id)")
    return cid, wid


def guard_links(app):
    """Refuse symlinks that are absolute, escape APP, or sit on paths the builder modifies."""
    guard_tree(app, "Info.plist")
    for b in [app] + nested_bundles(app):
        for n in ("Info.plist", "embedded.mobileprovision", "_CodeSignature"):
            if os.path.islink(os.path.join(b, n)):
                raise Refused(f"{n}: symbolic link in {os.path.basename(b)} is refused")


def watch_info(app):
    """The input's Info.plist, or Refused with the key that makes it no standalone watch app."""
    guard_links(app)
    try: info = plist(os.path.join(app, "Info.plist"))
    except (OSError, ValueError) as e: raise Refused(f"Info.plist: not readable ({type(e).__name__})")
    if info.get("CFBundleSupportedPlatforms") != ["WatchOS"] or info.get("DTPlatformName") != "watchos":
        raise Refused(f"CFBundleSupportedPlatforms: need ['WatchOS'] with DTPlatformName watchos (a device build), got {info.get('CFBundleSupportedPlatforms')} and {info.get('DTPlatformName')!r}")
    if info.get("WKApplication") is not True: raise Refused("WKApplication: the input is not a watch app (WKApplication is not true)")
    if "WKCompanionAppBundleIdentifier" in info: raise Refused("WKCompanionAppBundleIdentifier: the watch app names an iPhone companion, so it is not standalone")
    if info.get("UIDeviceFamily", [4]) != [4]: raise Refused(f"UIDeviceFamily: a watch app has [4], got {info.get('UIDeviceFamily')}")
    for k in ("CFBundleIdentifier", "CFBundleExecutable", "CFBundleShortVersionString", "CFBundleVersion", "DTPlatformVersion", "DTSDKName"):
        if not isinstance(info.get(k), str) or not info[k].strip(): raise Refused(f"{k}: need a non-empty string in the watch app's Info.plist")
    if apps_in(app) or apps_in(os.path.join(app, "Watch")): raise Refused("Watch: the input holds a nested app, so it is not a standalone watch app")
    if not valid_file_name(icon_name(info)): raise Refused(f"CFBundleIcons: invalid icon name {icon_name(info)!r}")
    if not has_icon_content(app, info): raise Refused("CFBundleIcons: the watch app has no icon (CFBundleIconName in CFBundleIcons, with that name in Assets.car)")
    return info


def build(source, out, stub=None, ios_sdk=None, clang=None, icon=None, bundle_id=None, watch_bundle_id=None, ios_min=None, device_family=DEVICE_FAMILY, name=None):
    """Write the container app at out (NAME.app) with the watch app in Watch/. Returns {app, container_id, watch_id, archive (the input archive or None), filled}."""
    watch, archive = input_app(source); out = os.path.abspath(out).rstrip("/")
    if not out.endswith(".app"): raise Refused(f"--out must end with .app: {out}")
    check_outputs(archive or watch, out, stub=stub, icon=icon)
    info = watch_info(watch)
    cid, wid = container_id(info["CFBundleIdentifier"], bundle_id, watch_bundle_id)
    if wid != info["CFBundleIdentifier"] and os.path.isdir(os.path.join(watch, "PlugIns")): raise Refused("CFBundleIdentifier: --watch-bundle-id cannot rename a watch app with PlugIns")
    stem = name or os.path.basename(out)[:-4]
    if not stem or "/" in stem or stem in (".", ".."): raise Refused(f"CFBundleName: unusable container name {stem!r}")
    images = device_images(executable(watch, info), "watchos")
    if not images: raise Refused("CFBundleExecutable: need a watchOS device executable in every slice of the watch app")
    # Xcode 27 puts arm64 (minimum 26) ahead of arm64_32. The latter may still target an older watch.
    watch_min = info.get("MinimumOSVersion") or min((m["minos"] for m in images.values() if m["minos"]), key=padded, default=None)
    if not watch_min: raise Refused("MinimumOSVersion: missing from the watch app and from its executable")
    given = device_images(stub, "iphoneos").get("arm64") if stub else None
    ios_min = ios_min or (given or {}).get("minos") or IOS_MIN
    if given and padded(given.get("minos")) > padded(ios_min): raise Refused(f"MinimumOSVersion: the stub needs iOS {given['minos']}, above --ios-min {ios_min}")

    slice32 = "arm64_32" in images
    filled = [k for k in B.TOOLCHAIN if not info.get(k)]  # an app our tools built may lack them: stamp the repo's pinned values
    toolchain = {k: info.get(k) or v for k, v in B.TOOLCHAIN.items()}
    if info.get("BuildMachineOSBuild"): toolchain["BuildMachineOSBuild"] = info["BuildMachineOSBuild"]
    facts = sdk_facts(ios_sdk) if ios_sdk else None

    work = tempfile.mkdtemp(prefix="inix-watch-container-")
    try:
        exe = make_stub(work, stub, ios_sdk, clang, ios_min)
        # mo-4zvmmv: iOS keys never take watchOS SDK values. The version is the executable's own, the build only that of the same iPhoneOS SDK.
        sdk_ver = common.macho(exe)["sdk"]; sdk_name = "iphoneos" + sdk_ver
        ios_toolchain = {k: v for k, v in toolchain.items() if k not in ("DTSDKBuild", "DTPlatformBuild")}
        sdk_build = facts[2] if facts and padded(facts[1]) == padded(sdk_ver) else None
        if sdk_build: ios_toolchain.update(DTSDKBuild=sdk_build, DTPlatformBuild=sdk_build)
        if icon:
            with open(icon, "rb") as f: png = f.read()
        else: png = icon_png_from_car(os.path.join(watch, "Assets.car"), icon_name(info))
        car, loose, partial = ios_icon(work, icon_name(info), png)
        display = info.get("CFBundleDisplayName") or info.get("CFBundleName") or stem
        keys = {**partial, "CFBundleDisplayName": display, "CFBundleName": info.get("CFBundleName") or display,
                "ITSWatchOnlyContainer": True, "LSApplicationLaunchProhibited": True, "UILaunchScreen": {}, "UIRequiredDeviceCapabilities": ["arm64"],
                "UISupportedInterfaceOrientations": B.ORIENT, "UISupportedInterfaceOrientations~ipad": B.ORIENT}
        if stem.lower() in TAKEN: keys["CFBundleExecutable"] = stem + "-container"
        for k in ("CFBundleDevelopmentRegion", "ITSAppUsesNonExemptEncryption"):
            if k in info: keys[k] = info[k]
        spec = {"kind": "app", "platform": "iphoneos", "name": stem, "bundle_id": cid, "min_os": ios_min, "device_family": list(device_family),
                "version": info["CFBundleShortVersionString"], "build": info["CFBundleVersion"], "sdk": {"canonical": sdk_name, "version": sdk_ver},
                "toolchain": ios_toolchain, "info": keys, "executable": exe, "assets_car": car, "resources": loose}
        built = assemble.assemble(spec, os.path.join(work, "out"))
        inner = os.path.join(built, "Watch", os.path.basename(watch)); shutil.copytree(watch, inner, symlinks=True)
        for b in [inner] + nested_bundles(inner):  # an old signature or profile is not kept: export signs each again
            shutil.rmtree(os.path.join(b, "_CodeSignature"), ignore_errors=True)
            if os.path.lexists(os.path.join(b, "embedded.mobileprovision")): os.remove(os.path.join(b, "embedded.mobileprovision"))
        # CFBundleDisplayName: the accepted watch app had it (nested-store/build.py stamps it on every nested bundle)
        winfo = dict(info, CFBundleDisplayName=info.get("CFBundleDisplayName") or info.get("CFBundleName") or stem, CFBundleIdentifier=wid, WKWatchOnly=True, UIDeviceFamily=[4], MinimumOSVersion=watch_min, **toolchain)
        # A standalone archive can carry this independent-companion key. watchOS rejects it together with WKWatchOnly (INIX-267).
        winfo.pop("WKRunsIndependentlyOfCompanionApp", None)
        winfo.setdefault("CFBundleInfoDictionaryVersion", "6.0")
        winfo.setdefault("CFBundlePackageType", "APPL")
        write_plist(os.path.join(inner, "Info.plist"), winfo)
        if not os.path.lexists(os.path.join(inner, "PkgInfo")):
            with open(os.path.join(inner, "PkgInfo"), "wb") as f: f.write(b"APPL????")
        os.chmod(executable(inner, winfo), 0o755)
        shutil.rmtree(out, ignore_errors=True); os.makedirs(os.path.dirname(out), exist_ok=True); shutil.move(built, out)
    finally: shutil.rmtree(work, ignore_errors=True)
    return {"app": out, "container_id": cid, "watch_id": wid, "archive": archive, "filled": filled, "arm64_32": slice32, "sdk_build": sdk_build}


def add_export_options(parser):
    g = parser.add_argument_group("standalone watchOS store export")
    g.add_argument("--watch-stub", default=os.environ.get("INIX_WATCH_STUB"), help="arm64 iPhone stub, required without --ios-sdk")
    g.add_argument("--ios-sdk", default=os.environ.get("INIX_SDK_IPHONEOS"), help="iPhoneOS SDK to build the stub or supply its build metadata")
    g.add_argument("--watch-icon", default=os.environ.get("INIX_WATCH_ICON"), help="1024 px marketing PNG if Assets.car has no usable rendition")
    g.add_argument("--watch-container-id", help="iPhone App Store Connect bundle ID, normally the watch ID without .watchkitapp")
    g.add_argument("--watch-bundle-id", help="override the nested watch ID, which must be below the container ID")


def store_app(app, work, *, stub=None, ios_sdk=None, icon=None, bundle_id=None, watch_bundle_id=None):
    """Prepare a top-level app for store export. Return a new container only for a watch product.

    Check an existing container in place, without judging its archive-time profiles. Export replaces those.
    Ordinary iOS apps, including paired apps, need no watch-only processing.
    """
    root = plistlib.loads(safe_extract.read_file(app, "Info.plist"))
    if not isinstance(root, dict): raise Refused("Info.plist: the product plist is not a dictionary")
    if watch_product(root):
        result = build(app, os.path.join(work, os.path.basename(app)), stub=stub, ios_sdk=ios_sdk, icon=icon,
                       bundle_id=bundle_id, watch_bundle_id=watch_bundle_id)
        require_store_app(result["app"], signed=False)
        return result
    watch = os.path.join(app, "Watch")
    if os.path.isdir(watch) or root.get("ITSWatchOnlyContainer") is True:
        guard_links(app)
        children = [plist(os.path.join(watch, n, "Info.plist")) for n in apps_in(watch)]
        if is_watch_container(root, children): require_store_app(app, signed=False)
    return None


def require_store_app(app, *, signed, now=None):
    problems = [line for line in report(check_app(app, signing="required" if signed else "skip", now=now)) if line.startswith("FAIL ")]
    if problems: raise Refused("; ".join(problems))


def write_archive(app, out, source=None):
    """An unsigned .xcarchive around the container app. source: the input archive, whose Name, Team, dSYMs and SwiftSupport are kept."""
    out = os.path.abspath(out).rstrip("/")
    if not out.endswith(".xcarchive"): raise Refused(f"--xcarchive must end with .xcarchive: {out}")
    if overlaps(out, app) or source and overlaps(out, source): raise Refused("--xcarchive must not be, hold or lie in the input")
    if source:
        for d in ("dSYMs", "SwiftSupport"):
            p = os.path.join(source, d)
            if os.path.lexists(p): guard_tree(p, d)
    old = plist(os.path.join(source, "Info.plist")) if source else {}
    info = plist(os.path.join(app, "Info.plist")); name = os.path.basename(app)
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(app, os.path.join(out, "Products", "Applications", name), symlinks=True)
    for d in ("dSYMs", "SwiftSupport"):
        if source and os.path.isdir(os.path.join(source, d)): shutil.copytree(os.path.join(source, d), os.path.join(out, d), symlinks=True)
    props = {k: v for k, v in (old.get("ApplicationProperties") or {}).items() if k in ("SigningIdentity", "Team")}
    props.setdefault("SigningIdentity", "-")
    props.update(ApplicationPath="Applications/" + name, Architectures=["arm64"], CFBundleIdentifier=info["CFBundleIdentifier"],
                 CFBundleShortVersionString=info["CFBundleShortVersionString"], CFBundleVersion=info["CFBundleVersion"])
    stem = name[:-4]
    top = {"ApplicationProperties": props, "ArchiveVersion": old.get("ArchiveVersion", 2), "CreationDate": old.get("CreationDate") or datetime.datetime(2025, 1, 1),
           "Name": old.get("Name", stem), "SchemeName": old.get("SchemeName", stem)}
    with open(os.path.join(out, "Info.plist"), "wb") as f: plistlib.dump(top, f, fmt=plistlib.FMT_XML)
    return out


def write_ipa(app, out, source=None):
    if not out.endswith(".ipa"): raise Refused(f"--ipa must end with .ipa: {out}")
    sw = os.path.join(source, "SwiftSupport") if source else None
    if sw and os.path.lexists(sw): guard_tree(sw, "SwiftSupport")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    return assemble.make_ipa(app, out, {"SwiftSupport": sw} if sw and os.path.isdir(sw) else None)


# --- offline check ---

V592 = "recorded verdict, inix-592 round 1 (watchonly)"
ACCEPTED = "recorded accepted shape, watchonly-stub (inix-286, inix-592)"
DOCS = "Apple documentation"
PLIST_DOCS = "https://developer.apple.com/documentation/bundleresources/information-property-list/"
# id: (Apple error code where a recorded verdict names one, source)
RULES = {
    "payload-one-app": (None, "offline rule of asc-upload/validate.py, from Apple's IPA layout; inference"),
    "root-platform": ("90508", V592),
    "root-device-family": ("90100", V592),
    "root-launch-screen": ("90870", V592),
    "container-its-watch-only": (None, "recorded refusal without a code, inix-286 round 3"),
    "container-launch-prohibited": (None, "recorded refusal without a code, inix-286 round 3"),
    "watch-folder": (None, ACCEPTED),
    "watch-platform": (None, ACCEPTED),
    "watch-application": (None, "inference from the key's use in the accepted shape; " + PLIST_DOCS + "wkapplication has no description text"),
    "watch-only-key": (None, ACCEPTED + "; no refusal recorded for its absence"),
    "watch-no-companion": (None, DOCS + " (" + PLIST_DOCS + "wkwatchonly: no related iOS app) and the accepted shape"),
    "watch-device-family": (None, ACCEPTED),
    "watch-arm64_32": (None, "recorded refusal without a code, inix-286 round 1 (watch app); for its extensions, inference"),
    "bundle-id-prefix": (None, DOCS + " for companion watch apps (" + PLIST_DOCS + "cfbundleidentifier); for this shape and extensions, inference"),
    "versions-equal": (None, "inference: nested-store/verify.py requires it, no refusal recorded"),
    "minimum-os": (None, "inference"),
    "root-icon": (None, "inference: the codes recorded for a missing icon are for tvOS, visionOS and macOS"),
    "watch-icon": (None, "inference"),
    "provisioning-profile": (None, "recorded refusal without a code, inix-263 (Missing Provisioning Profile); the App Store kind and expiry are inference"),
    "signed-application-identifier": ("90164", "recorded verdict, inix-592 (ios-ext-no-child-profiles): the embedded profile must allow the signed identifier"),
    "display-name": (None, "recorded refusal without a code, inix-286 (extensions); for the apps, the accepted shape"),
    "root-executable": (None, "inference: no refusal recorded"),
    "root-device-capabilities": (None, "accepted shape; the refusal recorded in inix-286 is for extensions"),
    "root-sdk": (None, "inference: the accepted container named its own iPhoneOS SDK"),
}


def signed_entitlements(exe, bid, team):
    """Check each slice's pages, sealed slots, identifiers and CMS. Return the common entitlements and actual signer.

    The embedded signer must occur in DeveloperCertificates. Do not treat another certificate from its chain as the signer.
    """
    folder = os.path.dirname(exe)
    adhoc.verify(folder, os.path.basename(exe), None, want_adhoc=False)
    with open(exe, "rb") as f: data = f.read()
    first = None
    with tempfile.TemporaryDirectory(prefix="inix-watch-cms-") as work:
        cd, signer = os.path.join(work, "cd"), os.path.join(work, "signer")
        for n, (offset, size) in enumerate(adhoc.slices(exe)):
            blobs = adhoc.superblob(f"slice {n}", data[offset:offset + size])
            for k in (0, 0x1000):
                if k not in blobs: continue
                directory = sig_dump.code_directory(blobs[k])
                if directory["identifier"] != bid or directory.get("team") != team:
                    raise Refused(f"slice {n} CodeDirectory is not for {team}.{bid}")
            if 5 not in blobs or 0x10000 not in blobs: raise Refused(f"slice {n} lacks entitlements or a CMS signature")
            ent = plistlib.loads(blobs[5][8:])
            if not isinstance(ent, dict): raise Refused(f"slice {n} has no entitlement dictionary")
            with open(cd, "wb") as f: f.write(blobs[0])
            signlib.sh(["openssl", "cms", "-verify", "-inform", "DER", "-binary", "-noverify", "-content", cd,
                        "-signer", signer, "-out", os.devnull], blobs[0x10000][8:])
            with open(signer) as f: leaf = ssl.PEM_cert_to_DER_cert(f.read())
            if first and first != (ent, leaf): raise Refused(f"slice {n} entitlements or signer differ from slice 0")
            first = ent, leaf
    if not first: raise Refused("missing executable slices")
    return first


def nested_bundles(app):
    """Every .app and .appex below app, parents before children."""
    return sorted(os.path.join(d, n) for d, ns, _ in os.walk(app) for n in ns if n.endswith((".app", ".appex")) and not os.path.islink(os.path.join(d, n)))


def signing_problems(app, bundles, now=None):
    """The stub, watch app and any extensions have individual iOS store profiles and the same signing identity."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    bad, wrong, identity = [], [], None
    for b, i in bundles:
        rel = os.path.relpath(b, app); path = os.path.join(b, "embedded.mobileprovision")
        if not os.path.isfile(path): bad.append(f"{rel}: no embedded.mobileprovision"); continue
        try: prof = signlib.decode_profile(path)
        except (signlib.Reject, OSError) as e: bad.append(f"{rel}: the profile cannot be decoded ({str(e)[:80]})"); continue
        if not isinstance(prof, dict) or not isinstance(prof.get("Entitlements"), dict):
            bad.append(f"{rel}: missing profile Entitlements"); continue
        allowed = prof.get("Entitlements") or {}; expires = prof.get("ExpirationDate")
        if prof.get("ProvisionedDevices") is not None or prof.get("ProvisionsAllDevices") or allowed.get("get-task-allow"): bad.append(f"{rel}: not an App Store profile")
        if not signlib.profile_valid_at(expires, now): bad.append(f"{rel}: the profile has expired")
        if "iOS" not in (prof.get("Platform") or []): bad.append(f"{rel}: need an iOS App Store profile for watch-only distribution")
        team = allowed.get("com.apple.developer.team-identifier")
        if not team or team not in (prof.get("TeamIdentifier") or []): wrong.append(f"{rel}: missing or inconsistent profile team"); continue
        bid = i.get("CFBundleIdentifier")
        try:
            ent, signer = signed_entitlements(executable(b, i), bid, team)
            if signer not in (prof.get("DeveloperCertificates") or []): bad.append(f"{rel}: signing certificate absent from DeveloperCertificates")
            if identity and identity != (team, signer): raise Refused("signing team or certificate differs from the container")
            identity = team, signer
            aid = ent.get("application-identifier", "")
            if aid.partition(".")[2] != bid or aid.partition(".")[0] not in (prof.get("ApplicationIdentifierPrefix") or [team]):
                raise Refused(f"application-identifier {aid or 'none'} does not match the bundle and profile prefix")
            if ent.get("com.apple.developer.team-identifier") != team: raise Refused(f"signed team differs from profile team {team}")
            if ent.get("get-task-allow"): raise Refused("signed with get-task-allow enabled")
            signlib.match_app_id(allowed.get("application-identifier", ""), aid)
            cloud = "com.apple.developer.icloud-container-environment"
            env = allowed.get(cloud)
            if cloud in ent and ent[cloud] not in (env if isinstance(env, list) else [env]):
                raise Refused(f"profile does not grant {cloud}")
            signlib.check_entitlements({k: v for k, v in ent.items() if k not in (cloud, "get-task-allow")}, allowed)
        except (adhoc.Reject, signlib.Reject, Refused, OSError, ValueError, ExpatError, struct.error, KeyError, IndexError, TypeError, AttributeError) as e:
            wrong.append(f"{rel}: {e}")
    return bad, wrong


def check_app(app, *, signing="auto", now=None):
    """[(rule id, PASS|FAIL|SKIP, detail)] for the top app of a Payload."""
    res = []
    def rule(rid, good, detail=""): res.append((rid, "PASS" if good else "FAIL", "" if good else detail))
    def load(b):
        try: return plist(os.path.join(b, "Info.plist"))
        except (OSError, ValueError) as e: raise Refused(f"Info.plist: not a readable dictionary in {os.path.relpath(b, app)} ({type(e).__name__})")
    def icon(b, i): return has_icon_content(b, i)
    guard_links(app)
    r = load(app)
    rule("root-platform", r.get("DTPlatformName") == "iphoneos" and r.get("CFBundleSupportedPlatforms") == ["iPhoneOS"], f"DTPlatformName {r.get('DTPlatformName')!r}, CFBundleSupportedPlatforms {r.get('CFBundleSupportedPlatforms')}")
    fam = r.get("UIDeviceFamily")
    rule("root-device-family", isinstance(fam, list) and 1 in fam and all(x in (1, 2) for x in fam), f"UIDeviceFamily {fam}")
    rule("root-launch-screen", any(k in r for k in LAUNCH_KEYS), "none of " + ", ".join(LAUNCH_KEYS))
    for rid, k in zip(("container-its-watch-only", "container-launch-prohibited"), CONTAINER_KEYS): rule(rid, r.get(k) is True, f"{k} is not true in the root app")
    exe = executable(app, r)
    m = device_images(exe, "iphoneos").get("arm64")
    low = bool(m) and (not m["minos"] or padded(m["minos"]) <= padded(r.get("MinimumOSVersion")))
    rule("root-executable", low, f"CFBundleExecutable {r.get('CFBundleExecutable')!r} is not an arm64 iOS Mach-O that runs on MinimumOSVersion {r.get('MinimumOSVersion')}")
    if m:
        sdk = str(r.get("DTSDKName", ""))
        rule("root-sdk", sdk == f"iphoneos{r.get('DTPlatformVersion')}" and padded(r.get("DTPlatformVersion")) == padded(m["sdk"]), f"DTSDKName {sdk!r}, DTPlatformVersion {r.get('DTPlatformVersion')!r}, the executable's SDK {m['sdk']}")
    caps = r.get("UIRequiredDeviceCapabilities")
    rule("root-device-capabilities", isinstance(caps, (list, dict)) and "arm64" in caps, f"UIRequiredDeviceCapabilities {caps} does not name arm64")
    rule("root-icon", icon(app, r), "no CFBundleIconName with that name in Assets.car")
    infos = {b: load(b) for b in nested_bundles(app)}
    nested = [os.path.relpath(b, app) for b in infos if b.endswith(".app")]
    one = len(nested) == 1 and os.path.dirname(nested[0]) == "Watch"
    extra = [os.path.relpath(b, app) for b in infos if one and not b.startswith(os.path.join(app, nested[0]) + os.sep) and not b.endswith(".app")]
    rule("watch-folder", one and not extra, f"need exactly one app in Watch/ with any extensions inside it, found {nested + extra}")
    bundles = [(app, r)] + list(infos.items())
    nameless = [os.path.relpath(b, app) for b, i in bundles if not i.get("CFBundleDisplayName")]
    rule("display-name", not nameless, "no CFBundleDisplayName in " + ", ".join(nameless))
    if infos:  # mo-4zvmmv: the extensions of the watch app as well as the app
        prefix, versions = [], []
        for b, i in infos.items():
            parent = max((p for p, _ in bundles if b.startswith(p + os.sep)), key=len); pid = dict(bundles)[parent].get("CFBundleIdentifier")
            if not str(i.get("CFBundleIdentifier", "")).startswith(f"{pid}."): prefix.append(f"{i.get('CFBundleIdentifier')!r} is not below {pid!r}")
            versions += [f"{os.path.relpath(b, app)}: {k} {r.get(k)!r} and {i.get(k)!r}" for k in ("CFBundleShortVersionString", "CFBundleVersion") if not r.get(k) or r.get(k) != i.get(k)]
        rule("bundle-id-prefix", not prefix, "; ".join(prefix))
        rule("versions-equal", not versions, ", ".join(versions))
        rule("minimum-os", all(i.get("MinimumOSVersion") for _, i in bundles), "MinimumOSVersion is missing")
    if one:
        wa = os.path.join(app, nested[0]); w = infos[wa]
        watch = [(b, i) for b, i in infos.items() if b == wa or b.startswith(wa + os.sep)]
        other = [f"{os.path.relpath(b, app)}: DTPlatformName {i.get('DTPlatformName')!r}, CFBundleSupportedPlatforms {i.get('CFBundleSupportedPlatforms')}" for b, i in watch
                 if i.get("DTPlatformName") != "watchos" or i.get("CFBundleSupportedPlatforms") != ["WatchOS"]]
        rule("watch-platform", not other, "; ".join(other))
        rule("watch-application", w.get("WKApplication") is True, "WKApplication is not true")
        rule("watch-only-key", w.get("WKWatchOnly") is True, "WKWatchOnly is not true")
        conflicts = [k for k in ("WKCompanionAppBundleIdentifier", "WKRunsIndependentlyOfCompanionApp") if k in w]
        rule("watch-no-companion", not conflicts, "remove " + ", ".join(conflicts) + " from the WKWatchOnly app")
        rule("watch-device-family", w.get("UIDeviceFamily") == [4], f"UIDeviceFamily {w.get('UIDeviceFamily')}")
        thin = [os.path.relpath(b, app) for b, i in watch if "arm64_32" not in device_images(executable(b, i), "watchos")]
        rule("watch-arm64_32", not thin, "need watchOS device executables including arm64_32 in " + ", ".join(thin))
        rule("watch-icon", icon(wa, w), "no CFBundleIconName with that name in Assets.car")
    if signing == "skip": return res
    if signing != "required" and not any(os.path.isdir(os.path.join(b, "_CodeSignature")) for b, _ in bundles):
        res += [(rid, "SKIP", "unsigned artefact") for rid in ("provisioning-profile", "signed-application-identifier")]
    else:
        bad, wrong = signing_problems(app, bundles, now)
        rule("provisioning-profile", not bad, "; ".join(bad))
        rule("signed-application-identifier", not wrong, "; ".join(wrong))
    return res


def check(path, *, require_signed=False):
    """Apply every rule to a .ipa, .xcarchive or .app."""
    path = os.path.abspath(path).rstrip("/"); work = None
    try:
        if path.endswith(".ipa") and os.path.isfile(path):
            work = tempfile.mkdtemp(prefix="inix-watch-check-")
            try:
                with safe_extract.open_zip(path) as z: safe_extract.extract_zip(z, work)
            except (safe_extract.Unsafe, zipfile.BadZipFile) as e: raise Refused(f"unsafe or unreadable .ipa: {e}")
            d = os.path.join(work, "Payload")
        elif path.endswith(".xcarchive") and os.path.isdir(path): d = os.path.join(path, "Products", "Applications")
        elif path.endswith(".app") and os.path.isdir(path): d = None
        else: raise Refused(f"not a .ipa file, .xcarchive or .app folder: {path}")
        if d:
            found = apps_in(d)
            if len(found) != 1 or os.path.islink(os.path.join(d, found[0])): return [("payload-one-app", "FAIL", f"need exactly one .app, found {found}")]
            path = os.path.join(d, found[0])
        return [("payload-one-app", "PASS", "")] + check_app(path, signing="required" if require_signed else "auto")
    finally:
        if work: shutil.rmtree(work, ignore_errors=True)


MAX_INFO_PLIST = 16 * 1024 * 1024


def check_upload(path, art=None, bundle_id=None):
    """Check the exact watch IPA before a build reservation. Only the outer app identifies the IOS build and its record."""
    if not path.lower().endswith(".ipa"): return
    with safe_extract.open_zip(path) as z:
        names = z.namelist()
        roots = [n for n in names if n.startswith("Payload/") and n.endswith(".app/Info.plist") and n.count("/") == 2]
        if len(roots) != 1: raise Refused("Payload needs exactly one .app with an Info.plist")
        def read(name):
            try:
                info = z.getinfo(name)
                if info.file_size > MAX_INFO_PLIST:
                    raise Refused(f"{name}: Info.plist exceeds {MAX_INFO_PLIST} bytes")
                value = plistlib.loads(z.read(info))
            except Refused:
                raise
            except (ValueError, ExpatError, zipfile.BadZipFile, RuntimeError, zlib.error) as e:
                raise Refused(f"{name}: unreadable plist ({type(e).__name__})")
            if not isinstance(value, dict): raise Refused(f"{name}: expected a plist dictionary")
            return value
        root = read(roots[0])
        if watch_product(root):
            raise Refused("Bare watchOS Payload (90100, 90508, 90870). Export the standalone watch archive with method app-store-connect "
                          "and --watch-stub or --ios-sdk to create a signed watch-only iPhone container.")
        prefix = os.path.dirname(roots[0]) + "/Watch/"
        children = [read(n) for n in names if n.startswith(prefix) and n.endswith(".app/Info.plist") and n.count("/") == 4]
        if not is_watch_container(root, children): return
    if bundle_id and bundle_id != root.get("CFBundleIdentifier"):
        raise Refused(f"use the iPhone container bundle ID {root.get('CFBundleIdentifier')!r} for App Store Connect")
    if art is not None:
        for key, value in (("platform", "IOS"), ("version", root.get("CFBundleShortVersionString")), ("build", root.get("CFBundleVersion"))):
            if art.get(key) != value: raise Refused(f"watch-only upload manifest {key} must be {value!r} for the iPhone container")
    failures = [(rid, detail) for rid, status, detail in check(path, require_signed=True) if status == "FAIL"]
    if failures:
        raise Refused("; ".join(f"{rid}: {detail}" for rid, detail in failures))


def report(results):
    """One line per rule."""
    out = []
    for rid, status, detail in results:
        code, source = RULES[rid]
        out.append(f"{status} {rid}{f' [{code}]' if code else ''}" + (f": {detail}" if detail else "") + f" (source: {source})")
    return out
