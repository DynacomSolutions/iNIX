#!/usr/bin/env python3
"""mo-4zvmmv: the iPhone container of a standalone watchOS app, and an offline check of the finished artefact. dist.py watch-container and watch-check
call this file, and bundle/export_archive.py does when it exports a watch-only archive for App Store Connect.

App Store Connect refused a Payload that holds only the watch app (90100, 90508, 90870; docs/research/inix-592-asc-validate.md). It accepted an iPhone app
with ITSWatchOnlyContainer and LSApplicationLaunchProhibited that holds the watch app (WKWatchOnly) in Watch/ (watchonly-stub, the same note). Apple's
open-source Swift Build names this product com.apple.product-type.application.watchapp2-container (DarwinProductTypes.xcspec).

The container executable is compiled from STUB_SOURCE with clang and an iPhoneOS SDK, or given as a file. No Apple binary is copied.
Versions, names and toolchain keys come from the watch app, the SDK name and version from the executable. The icon comes from the watch app's Assets.car, or
from a 1024 px PNG. Nothing here signs, reads a secret or uses the network. The check decodes embedded profiles but does not verify their signatures.
"""
import datetime, json, os, plistlib, shutil, struct, subprocess, sys, tempfile, zipfile, zlib
from xml.parsers.expat import ExpatError

HERE = os.path.dirname(os.path.realpath(__file__)); SCRIPTS = os.path.dirname(HERE)
for _d in ("bundle", "assets", "signing", "asc-upload", "lib"):  # append: bundle/dist.py must not hide distribute/dist.py
    if os.path.join(SCRIPTS, _d) not in sys.path: sys.path.append(os.path.join(SCRIPTS, _d))
import assemble, common, safe_extract, signlib  # noqa: E402
import build_artefacts as B  # noqa: E402  ORIENT and TOOLCHAIN, as the accepted container was stamped

STUB_SOURCE = "int main(void) { return 0; }\n"  # LSApplicationLaunchProhibited: the container never launches
IOS_MIN = "15.0"  # IPHONEOS_DEPLOYMENT_TARGET of the watchapp2-container product type (Swift Build, DarwinProductTypes.xcspec)
DEVICE_FAMILY = (1,)  # iPhone
WATCH_SUFFIX = ".watchkitapp"  # Xcode's watch-only template: container ID, then the watch app ID with this suffix
CPU_ARM64, CPU_ARM64_32 = 0x0100000C, 0x0200000C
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


def macho(path):
    """common.macho, or None for a missing or damaged file."""
    try: return common.macho(path)
    except (OSError, ValueError, struct.error): return None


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


def valid_icon_name(name):
    """Plain single-segment icon name: no path separators, NUL, '.' or '..'."""
    return isinstance(name, str) and bool(name) and "/" not in name and "\\" not in name and "\0" not in name and name not in (".", "..")


def ios_icon(work, name, png):
    """(Assets.car path, [loose PNG paths], partial Info.plist) of a single-size iOS app icon (assets/watchcar.py)."""
    import watchcar
    if not valid_icon_name(name): raise Refused(f"CFBundleIcons: invalid icon name {name!r}")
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
    m = macho(stub)
    if not m or m["platform"] != 2 or CPU_ARM64 not in cpu_types(stub): raise Refused("CFBundleExecutable: the stub is not an arm64 iOS Mach-O")
    if padded(m.get("sdk")) == (0, 0, 0): raise Refused("DTSDKName: the stub states no SDK version")
    return stub


def cpu_types(path):
    """CPU types of a thin or fat Mach-O, arm64_32 (32-bit header) included."""
    with open(path, "rb") as f: d = f.read(4096)
    if d[:4] in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
        step = 32 if d[3] == 0xBF else 20; n = struct.unpack(">I", d[4:8])[0]
        return [struct.unpack_from(">I", d, 8 + i * step)[0] for i in range(n) if 12 + i * step <= len(d)]
    return [struct.unpack("<I", d[4:8])[0]] if len(d) >= 8 and d[:4] in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe") else []


# --- builder ---

def container_id(watch_id, bundle_id, watch_bundle_id):
    """(container ID, watch app ID): the watch app ID must be below the container ID."""
    wid = watch_bundle_id or watch_id
    cid = bundle_id or (wid[:-len(WATCH_SUFFIX)] if wid.endswith(WATCH_SUFFIX) else None)
    if not cid: raise Refused(f"CFBundleIdentifier: '{wid}' does not end in {WATCH_SUFFIX}; give the container ID with watch-container --bundle-id (and --watch-bundle-id when the watch ID is not below it)")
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
        if not info.get(k): raise Refused(f"{k}: missing from the watch app's Info.plist")
    if apps_in(app) or apps_in(os.path.join(app, "Watch")): raise Refused("Watch: the input holds a nested app, so it is not a standalone watch app")
    if not valid_icon_name(icon_name(info)): raise Refused(f"CFBundleIcons: invalid icon name {icon_name(info)!r}")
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
    m = macho(os.path.join(watch, info["CFBundleExecutable"]))
    watch_min = info.get("MinimumOSVersion") or (m or {}).get("minos")
    if not watch_min: raise Refused("MinimumOSVersion: missing from the watch app and from its executable")
    given = macho(stub) if stub else None  # a given stub states its own minimum
    ios_min = ios_min or (given or {}).get("minos") or IOS_MIN
    if given and padded(given.get("minos")) > padded(ios_min): raise Refused(f"MinimumOSVersion: the stub needs iOS {given['minos']}, above --ios-min {ios_min}")

    slice32 = CPU_ARM64_32 in cpu_types(os.path.join(watch, info["CFBundleExecutable"]))  # watch-check reports it; App Store processing asked for it once
    filled = [k for k in B.TOOLCHAIN if not info.get(k)]  # an app our tools built may lack them: stamp the repo's pinned values
    toolchain = {k: info.get(k) or v for k, v in B.TOOLCHAIN.items()}
    if info.get("BuildMachineOSBuild"): toolchain["BuildMachineOSBuild"] = info["BuildMachineOSBuild"]
    facts = sdk_facts(ios_sdk) if ios_sdk else None

    work = tempfile.mkdtemp(prefix="inix-watch-container-")
    try:
        exe = make_stub(work, stub, ios_sdk, clang, ios_min)
        # mo-4zvmmv: iOS keys never take watchOS SDK values. The version is the executable's own, the build only that of the same iPhoneOS SDK.
        sdk_ver = macho(exe)["sdk"]; sdk_name = "iphoneos" + sdk_ver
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
        write_plist(os.path.join(inner, "Info.plist"), winfo)
        shutil.rmtree(out, ignore_errors=True); os.makedirs(os.path.dirname(out), exist_ok=True); shutil.move(built, out)
    finally: shutil.rmtree(work, ignore_errors=True)
    return {"app": out, "container_id": cid, "watch_id": wid, "archive": archive, "filled": filled, "arm64_32": slice32, "sdk_build": sdk_build}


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


def signed_entitlements(exe):
    import export_archive as E
    return E.archived_entitlements(exe)


def nested_bundles(app):
    """Every .app and .appex below app, parents before children."""
    return sorted(os.path.join(d, n) for d, ns, _ in os.walk(app) for n in ns if n.endswith((".app", ".appex")) and not os.path.islink(os.path.join(d, n)))


def signing_problems(app, bundles):
    """(profile problems, identifier problems) of a signed artefact: each bundle's embedded profile and signed application-identifier (mo-4zvmmv)."""
    now = datetime.datetime.now(datetime.timezone.utc); bad, wrong = [], []
    for b, i in bundles:
        rel = os.path.relpath(b, app); path = os.path.join(b, "embedded.mobileprovision"); prof = None
        ent = signed_entitlements(os.path.join(b, str(i.get("CFBundleExecutable"))))
        aid = str(ent.get("application-identifier", ""))
        if aid.partition(".")[2] != i.get("CFBundleIdentifier"): wrong.append(f"{rel}: application-identifier {aid or 'none'} does not match the bundle")
        if not os.path.isfile(path): bad.append(f"{rel}: no embedded.mobileprovision"); continue
        try: prof = signlib.decode_profile(path)
        except (signlib.Reject, OSError) as e: bad.append(f"{rel}: the profile cannot be decoded ({str(e)[:80]})"); continue
        allowed = prof.get("Entitlements") or {}; expires = prof.get("ExpirationDate")
        if prof.get("ProvisionedDevices") is not None or prof.get("ProvisionsAllDevices") or allowed.get("get-task-allow"): bad.append(f"{rel}: not an App Store profile")
        if expires is None or expires.replace(tzinfo=datetime.timezone.utc) <= now: bad.append(f"{rel}: the profile has expired")
        try: signlib.match_app_id(str(allowed.get("application-identifier", "")), aid)
        except signlib.Reject: wrong.append(f"{rel}: the profile allows {allowed.get('application-identifier')!r}, not {aid!r}")
        team = ent.get("com.apple.developer.team-identifier")
        if team is not None and team not in (prof.get("TeamIdentifier") or []): wrong.append(f"{rel}: team {team!r} is not the profile's")
    return bad, wrong


def check_app(app):
    """[(rule id, PASS|FAIL|SKIP, detail)] for the top app of a Payload."""
    res = []
    def rule(rid, good, detail=""): res.append((rid, "PASS" if good else "FAIL", "" if good else detail))
    def load(b):
        try: return plist(os.path.join(b, "Info.plist"))
        except (OSError, ValueError) as e: raise Refused(f"Info.plist: not a readable dictionary in {os.path.relpath(b, app)} ({type(e).__name__})")
    def icon(b, i): return has_icon_content(b, i)
    r = load(app)
    rule("root-platform", r.get("DTPlatformName") == "iphoneos" and r.get("CFBundleSupportedPlatforms") == ["iPhoneOS"], f"DTPlatformName {r.get('DTPlatformName')!r}, CFBundleSupportedPlatforms {r.get('CFBundleSupportedPlatforms')}")
    fam = r.get("UIDeviceFamily")
    rule("root-device-family", isinstance(fam, list) and 1 in fam and all(x in (1, 2) for x in fam), f"UIDeviceFamily {fam}")
    rule("root-launch-screen", any(k in r for k in LAUNCH_KEYS), "none of " + ", ".join(LAUNCH_KEYS))
    for rid, k in zip(("container-its-watch-only", "container-launch-prohibited"), CONTAINER_KEYS): rule(rid, r.get(k) is True, f"{k} is not true in the root app")
    exe = os.path.join(app, str(r.get("CFBundleExecutable"))); m = macho(exe) if os.path.isfile(exe) else None
    low = bool(m) and m["platform"] == 2 and CPU_ARM64 in cpu_types(exe) and (not m["minos"] or padded(m["minos"]) <= padded(r.get("MinimumOSVersion")))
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
    rule("watch-folder", one, f"need exactly one app, in Watch/; found {nested}")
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
        rule("watch-no-companion", "WKCompanionAppBundleIdentifier" not in w, "WKCompanionAppBundleIdentifier is set")
        rule("watch-device-family", w.get("UIDeviceFamily") == [4], f"UIDeviceFamily {w.get('UIDeviceFamily')}")
        thin = [os.path.relpath(b, app) for b, i in watch if not (os.path.isfile(x := os.path.join(b, str(i.get("CFBundleExecutable")))) and CPU_ARM64_32 in cpu_types(x))]
        rule("watch-arm64_32", not thin, "no arm64_32 slice in the executable of " + ", ".join(thin))
        rule("watch-icon", icon(wa, w), "no CFBundleIconName with that name in Assets.car")
    if not any(os.path.isdir(os.path.join(b, "_CodeSignature")) for b, _ in bundles):
        res += [(rid, "SKIP", "unsigned artefact") for rid in ("provisioning-profile", "signed-application-identifier")]
    else:
        bad, wrong = signing_problems(app, bundles)
        rule("provisioning-profile", not bad, "; ".join(bad))
        rule("signed-application-identifier", not wrong, "; ".join(wrong))
    return res


def check(path):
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
        elif path.endswith(".app") and os.path.isdir(path): return [("payload-one-app", "PASS", "")] + check_app(path)
        else: raise Refused(f"not a .ipa file, .xcarchive or .app folder: {path}")
        found = apps_in(d)
        if len(found) != 1 or os.path.islink(os.path.join(d, found[0])): return [("payload-one-app", "FAIL", f"need exactly one .app, found {found}")]
        return [("payload-one-app", "PASS", "")] + check_app(os.path.join(d, found[0]))
    finally:
        if work: shutil.rmtree(work, ignore_errors=True)


def report(results):
    """One line per rule."""
    out = []
    for rid, status, detail in results:
        code, source = RULES[rid]
        out.append(f"{status} {rid}{f' [{code}]' if code else ''}" + (f": {detail}" if detail else "") + f" (source: {source})")
    return out
