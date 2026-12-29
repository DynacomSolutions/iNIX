#!/usr/bin/env python3 -I
"""Linux `actool` stand-in for Swift Build and SwiftPM (3.INIX-078).

Same command line as Swift Build's AssetCatalogCompiler.xcspec / AssetCatalogCompiler.swift (swift-build 6.4.1): positional .xcassets
directories, --compile DIR, --export-dependency-info, --output-partial-info-plist, --generate-{swift,objc}-asset-symbols,
--generate-asset-symbol-index, --platform, --target-device, --app-icon, ... scripts/assets/unicar.py writes the car (mo-u65lcr): every asset kind of iOS, macOS, tvOS, watchOS, visionOS and Mac Catalyst. What it
does not write fails with `PATH: error: unsupported ...`, and an empty Assets.car is never written for a catalogue that holds assets.
A drawing or a type identifier that can differ from actool's gives a note, and with INIX_ACTOOL_STRICT=1 an error.
Outside that mode an iOS or macOS catalogue that is refused can still go to viraptor/actool, when there is one (pinned in docs/research/inix-078-tool-standins.md, binary in $INIX_VIRAPTOR_ACTOOL), for the asset kinds that 4.INIX-018 verified against
real actool (same CoreUI rendition keys, layout and pixel format): image sets, colour sets and the legacy iOS app icon.
10.INIX-799: with --compress-pngs and --platform iphoneos the loose app icon PNGs are written as Apple CgBI PNGs (scripts/assets/cgbi.py), as Xcode 27.0 does.
"""
import contextlib, io, json, os, plistlib, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "../../assets")]
from common import die, dependency_info, parse_args, VERSION_XML
import symbols  # 3.INIX-122: Xcode 26.0 symbol file rules

TOOL = "actool"
VALUED = {"--compile", "--output-format", "--export-dependency-info", "--output-partial-info-plist", "--app-icon", "--alternate-app-icon", "--accent-color",
          "--widget-background-color", "--platform", "--minimum-deployment-target", "--target-device", "--standalone-icon-behavior", "--enable-on-demand-resources",
          "--bundle-identifier", "--development-region", "--include-language", "--include-partial-info-plist-localizations", "--generate-swift-asset-symbols",
          "--generate-objc-asset-symbols", "--generate-asset-symbol-index", "--generate-asset-symbol-warnings", "--generate-asset-symbol-errors",
          "--generate-swift-asset-symbol-extensions", "--generate-asset-symbol-framework-support", "--generate-asset-symbol-backwards-deployment-support",
          "--lightweight-asset-runtime-mode", "--launch-image", "--ui-framework-family", "--sticker-pack-strings-file", "--sticker-pack-identifier-prefix",
          "--stickers-icon-role", "--asset-pack-output-specifications", "--filter-for-thinning-device-configuration", "--filter-for-device-model",
          "--filter-for-device-os-version", "--optimization", "--target-name", "--enable-incremental-distill", "--complication",
          "--leaderboard-identifier-prefix", "--leaderboard-set-identifier-prefix"}
FLAGS = {"--warnings", "--errors", "--notices", "--compress-pngs", "--include-all-app-icons", "--skip-app-store-deployment", "--include-sticker-content", "--version", "--print-asset-tag-combinations"}
# Not implemented by the Linux writer: reject instead of ignoring when set.
REJECT_IF_SET = ("--asset-pack-output-specifications",)
PLATFORMS = {"iphoneos": {"universal", "iphone", "ipad"}, "iphonesimulator": {"universal", "iphone", "ipad"}, "macosx": {"universal", "mac"}}
IMG_KEYS = {"filename", "idiom", "scale"}
DARK = [{"appearance": "luminosity", "value": "dark"}]
# 3.INIX-122: ios/Variant-Platforms.imageset (universal, mac, tv, watch, car and vision entries) reaches equal keys, layout and pixel format in the 4.INIX-018 matrix for iOS.
IOS_IDIOMS = {"universal", "iphone", "ipad", "mac", "tv", "watch", "car", "vision"}
COLOR_SPACES = {"srgb", "display-p3", "extended-srgb", "gray-gamma-22"}
WATCH_PLATFORMS = ("watchos", "watchsimulator")  # 4.INIX-141: scripts/assets/watchcar.py writes the whole car
TV_PLATFORMS = ("appletvos", "appletvsimulator")  # 5.INIX-566, 5.INIX-599: image and colour sets by watchcar.py, brand assets and image stacks by tvcar.py; all byte-equal to actool on the committed oracle cars
VISION_PLATFORMS = ("xros", "xrsimulator")  # 7.INIX-289: scripts/assets/visioncar.py writes the whole car


class Gate:
    """Walks a catalogue and records every asset that viraptor/actool cannot reproduce (4.INIX-018 matrix: only 'keys+layout' cases are accepted)."""

    def __init__(self, platform, uikit=False):
        self.uikit = uikit  # 10.INIX-526: --platform macosx --ui-framework-family uikit is a Mac Catalyst target, which takes the iOS catalogue rules
        self.platform, self.errors, self.assets, self.icons, self.single = platform, [], [], 0, False  # assets: (kind, symbol name)
        self.mac, self.dark = False, []  # 4.INIX-608: mac: maccar.py writes the catalogue (viraptor gets the macOS icon and dark variants wrong); dark: image sets with a dark variant, which only the own writers take

    def bad(self, path, msg): self.errors.append((path, msg))

    def walk(self, root, prefix="", _seen=None, _doc=None):
        import watchcar
        doc = _doc or root
        if _seen is None: _seen = {os.path.realpath(root)}
        for name in sorted(os.listdir(root)):
            raw_p = os.path.join(root, name)
            if not os.path.isdir(raw_p): continue
            p = watchcar.safe_path(root, name, root=doc)
            rp = os.path.realpath(p)
            if rp in _seen: raise watchcar.SecurityError(raw_p, "symlink loop in asset catalogue")
            _seen.add(rp)
            stem, ext = os.path.splitext(name)
            if ext == "":
                try:
                    ns = prefix + (stem + "/" if watchcar.load(os.path.join(p, "Contents.json"))["properties"]["provides-namespace"] else "")
                except (OSError, KeyError, ValueError, TypeError, watchcar.CarError): ns = prefix
                self.walk(p, ns, _seen, doc)
            elif ext == ".imageset": self.imageset(p, prefix + stem)
            elif ext == ".colorset": self.colorset(p, prefix + stem)
            elif ext == ".appiconset": self.appiconset(p)
            else: self.bad(p, f"unsupported asset type '{ext}' ({name}); viraptor/actool compiles .imageset, .colorset and the legacy iOS .appiconset only (INIX-078)")

    def contents(self, p):
        import watchcar
        try: return watchcar.load(os.path.join(p, "Contents.json"))
        except watchcar.CarError as e: self.bad(p, e.msg)

    def imageset(self, p, name):
        c = self.contents(p)
        if c is None: return
        n, ok = os.path.basename(p), True
        for e in c.get("images", []):
            fn = e.get("filename", "")
            if fn:
                import watchcar
                watchcar.safe_path(p, fn)
            if e.get("appearances") == DARK and not self.uikit and fn:  # 4.INIX-608: compared for macOS (maccar.py) and with a single-size iOS icon (watchcar.py), see main
                self.dark.append(p); e = {k: v for k, v in e.items() if k != "appearances"}
            if set(e) - IMG_KEYS: why = f"attribute {sorted(set(e) - IMG_KEYS)} (variants other than scale and idiom are not verified against actool)"
            elif fn and fn.rsplit(".", 1)[-1].lower() not in ("png", "jpg", "jpeg"): why = f"image format '{fn}' (PDF and SVG vectors are not supported: actool rasterises them with CoreGraphics at each scale, which is not reproduced)"
            elif fn and e.get("idiom") == "ios-marketing": why = "idiom 'ios-marketing' (actool warns that the image is an unassigned child, c569 y_thin; the warning is not reproduced)"
            elif fn and e.get("idiom", "universal") not in (IOS_IDIOMS if self.platform in ("iphoneos", "iphonesimulator") or self.uikit else PLATFORMS[self.platform]): why = f"idiom '{e.get('idiom')}' for platform {self.platform}"
            else: continue
            ok = False; self.bad(p, f"unsupported image set variant in {n}: {why}")
        if ok: self.assets.append(("image", name))

    def colorset(self, p, name):
        c = self.contents(p)
        if c is None: return
        ok = True
        # 3.INIX-537: Xcode's template AccentColor has one entry with no colour at all; it defines no colour, so the set adds nothing (Xcode 27 actool agrees, run 40882724845)
        # shortcut: assumed from the template, not compared with actool's output yet; confirm with the xcodebuild oracle
        colors = c.get("colors", [])
        if colors and all(set(e) <= {"idiom", "appearances", "color"} and not e.get("color") for e in colors): return
        for e in colors:
            if set(e) <= {"idiom", "appearances", "color"} and not e.get("color"): continue
            col, ap = e.get("color", {}), e.get("appearances", [])
            if set(e) - {"color", "idiom", "appearances"}: why = f"attribute {sorted(set(e) - {'color', 'idiom', 'appearances'})}"
            elif e.get("idiom", "universal") != "universal": why = f"idiom '{e.get('idiom')}'"
            elif col.get("color-space") not in COLOR_SPACES: why = f"colour {'reference' if 'reference' in col else 'space'} '{col.get('reference') or col.get('color-space')}' (system colours are not supported)"
            elif any(a != {"appearance": "luminosity", "value": "dark"} for a in ap): why = "appearance other than dark (high contrast is not verified against actool)"
            else: continue
            ok = False; self.bad(p, f"unsupported colour set variant in {os.path.basename(p)}: {why}")
        if ok: self.assets.append(("color", name))

    def appiconset(self, p):
        import watchcar
        c = self.contents(p)
        if c is None: return
        for e in c.get("images", []):
            fn = e.get("filename", "") if isinstance(e, dict) else ""
            if fn: watchcar.safe_path(p, fn)
        if self.platform == "macosx" and not self.uikit:
            imgs = c.get("images", [])
            if not any(e.get("filename") for e in imgs): return
            self.mac = True; self.icons += 1; return  # 4.INIX-608: maccar.py checks the set (the 10 mac sizes) and writes the whole car
        if self.platform not in ("iphoneos", "iphonesimulator") and not self.uikit:
            return self.bad(p, f"unsupported app icon for platform {self.platform}: only the legacy iOS .appiconset is supported")
        imgs = c.get("images", [])
        if self.platform not in ("iphoneos", "iphonesimulator") and not self.uikit:
            if not any(e.get("filename") for e in imgs): return
            self.mac = True; self.icons += 1; return  # 4.INIX-608: maccar.py checks the set (the 10 mac sizes) and writes the whole car
        if not any(e.get("filename") for e in imgs): return  # 3.INIX-537: a template icon set with no image files holds no icon (Xcode 27 actool: no Assets.car, partial plist {}, run 40882724845)
        if imgs and all(e.get("idiom") == "universal" and e.get("platform") == "ios" for e in imgs):  # 4.INIX-608: with luminosity dark and tinted variants too; watchcar.ios_appicon checks them
            self.single = True; self.icons += 1; return  # 3.INIX-351: scripts/assets/watchcar.py writes the whole car (viraptor writes no single-size icon)
        for e in imgs:
            if e.get("appearances") or e.get("platform") or e.get("idiom") not in ("iphone", "ipad", "ios-marketing"):
                return self.bad(p, f"unsupported app icon {os.path.basename(p)}: single-size, dark and tinted app icons are not supported, only the legacy per-size iOS set")
        self.icons += 1


def merged(docs):
    """One catalogue made of several (their top-level folders)."""
    d = tempfile.mkdtemp(prefix="actool-merge-"); m = os.path.join(d, os.path.basename(docs[0].rstrip("/")) if len(docs) == 1 else "Merged.xcassets"); os.mkdir(m)
    for doc in docs:
        for n in os.listdir(doc):
            src = os.path.join(doc, n)
            if n != "Contents.json" and os.path.isdir(src): shutil.copytree(src, os.path.join(m, n), symlinks=False, dirs_exist_ok=True)
    json.dump({"info": {"author": "xcode", "version": 1}}, open(os.path.join(m, "Contents.json"), "w"))
    return m


def viraptor(cmd, doc):
    exe = os.environ.get("INIX_VIRAPTOR_ACTOOL")
    if not exe or not os.access(exe, os.X_OK): die(TOOL, "INIX_VIRAPTOR_ACTOOL does not point to the viraptor/actool binary")
    r = subprocess.run([exe] + cmd, capture_output=True, text=True)
    if r.returncode: die(doc, f"viraptor/actool failed: {(r.stderr or r.stdout).strip()}")
    return r.stdout


def cgbi_icons(paths, platform, o, doc):
    """10.INIX-799: rewrite the loose app icon PNGs in `paths` as CgBI when --compress-pngs is set on iphoneos (Xcode 27.0 oracle, examples/cgbi-799).
    iphonesimulator is left plain on purpose: it was not compared. A form cgbi.py did not compare stays a plain PNG, with a warning."""
    if platform != "iphoneos" or "--compress-pngs" not in o: return
    import cgbi
    for p in paths:
        with open(p, "rb") as f: src = f.read()
        try: data = cgbi.cgbi(src, p)
        except cgbi.CgbiError as e: print(f"{doc}: warning: {os.path.basename(p)} left as a plain PNG, not CgBI: {e} (10.INIX-799 compared CgBI for 8-bit opaque RGB icons only)", file=sys.stderr); continue
        with open(p, "wb") as f: f.write(data)


def unified_platform(o, platform, one):
    """(platform, target devices) for scripts/assets/unicar.py."""
    return ("catalyst" if platform == "macosx" and one("--ui-framework-family") == "uikit" else platform), o.get("--target-device")


SAID = {"errors": "", "notices": ""}  # what check_names() and unified_car() have to say; deliver() prints it
IOS_LIKE = ("iphoneos", "iphonesimulator") + WATCH_PLATFORMS


def check_names(o, docs, platform, one):
    """Drops the options that name a set no catalogue holds and notes what actool says about them (mo-u65lcr: y-noicon-*, y-nolaunch-ios, y-nocomp-watch, y-noalt-ios, a4-acc-*): a missing app icon of iOS and watchOS and
    a missing iOS launch image are errors, although actool still writes the car; the others are warnings, or pass without a word."""
    import unicar
    SAID.update(dict.fromkeys(SAID, "")); have = unicar.set_names(docs)
    icons = (".brandassets",) if platform in TV_PLATFORMS else (".solidimagestack",) if platform in VISION_PLATFORMS else (".appiconset", ".icon")
    def missing(option, *exts): n = one(option); return n if n and not any(n in have.get(e, ()) for e in exts) else None
    def say(kind, text): SAID[kind] += f"{docs[0] + ': ' if len(docs) == 1 else ''}{'error' if kind == 'errors' else 'warning'}: {text}\n"  # with several catalogues without a path (mb-names-*)
    if n := missing("--complication", ".complicationset"): del o["--complication"]; say("notices", f'The asset catalog does not contain a complication named "{n}".')
    if "--alternate-app-icon" in o:
        names, o["--alternate-app-icon"] = o["--alternate-app-icon"], []
        for n in names:
            if platform in TV_PLATFORMS:  # an image stack of the size of the app icon, not a second brand asset set (al-two-tv, n2-alt-tv)
                size = next((unicar.stack_size(os.path.join(r, s)) for d in docs for r, ds, _ in os.walk(d) for s in ds if s.endswith(".imagestack") and ".brandassets" not in r and unicar.full_name(d, os.path.join(r, s)) == n), None)
                if size is None: say("notices", f'No applicable image stack found for alternate app icon name "{n}".')
                elif size != (400, 240): say("notices", f'Image stack "{n}" not appropriate as an alternate app icon because it does not have the required size {{400, 240}}.')
                else: o["--alternate-app-icon"].append(n)
            elif any(n in have.get(e, ()) for e in icons): o["--alternate-app-icon"].append(n)
    if n := missing("--accent-color", ".colorset"): say("notices", f"Accent color \u2018{n}\u2019 is not present in any asset catalogs.")
    if n := missing("--widget-background-color", ".colorset"): say("notices", f"Background color \u2018{n}\u2019 is not present in any asset catalogs.")
    if n := missing("--app-icon", *icons):
        del o["--app-icon"]
        if platform in IOS_LIKE: say("errors", f'None of the input catalogs contained a matching stickers icon set, app icon set, or icon stack named  "{n}".')
        elif platform in TV_PLATFORMS: say("notices", f'None of the input catalogs contained a matching App Icon & Top Shelf Image brand assets collection named "{n}"')
    if n := missing("--launch-image", ".launchimage"):
        del o["--launch-image"]
        if platform not in TV_PLATFORMS: say("errors", f'None of the input catalogs contained a matching launch image set named  "{n}".')  # tvOS goes on without a word (np-tv)


def colour_keys(o, docs, platform, one):
    """The partial Info.plist keys of --accent-color and --widget-background-color, which actool writes on every platform for a colour set that holds a colour for it (4.INIX-608, 3.INIX-537, mo-u65lcr); the car does not change."""
    keys = [(k, one(opt)) for k, opt in (("NSAccentColorName", "--accent-color"), ("NSWidgetBackgroundColorName", "--widget-background-color")) if one(opt)]
    if not keys: return {}
    import unicar
    have = {n for kind, n, *_ in unicar.symbol_sets(docs, *unified_platform(o, platform, one)) if kind == "color"}
    return {k: v for k, v in keys if v in have}


ERRORS, WARNINGS, NOTICES = (f"/* com.apple.actool.document.{k} */\n" for k in ("errors", "warnings", "notices"))


def left_out(o, docs, platform, one, more="", symbols=False):
    """What a run says about its catalogues: errors, warnings and notices, each under a heading. scripts/assets/unicar.py has the lines for the sets; `more`, the other warnings and notices, may begin with a heading of its own."""
    import unicar
    plat, devices = unified_platform(o, platform, one); errors, lines, notices = ("".join(x + "\n" for x in t) for t in unicar.remarks([d for d in docs if not d.rstrip("/").endswith(".icon")], plat, symbols, one("--launch-image"), one("--app-icon"), devices, "--include-all-app-icons" in o or o.get("--alternate-app-icon", []), one("--minimum-deployment-target"), one("--complication")))
    more = WARNINGS + lines + more.removeprefix(WARNINGS) if lines else more
    return (ERRORS + errors if errors else "") + more + ("" if not notices else notices if NOTICES in more else NOTICES + notices)


def _merge_partial(base, extra):
    """Merge sticker partial Info.plist entries into a catalogue partial Info.plist."""
    merged = dict(base)
    for k, v in (extra or {}).items():
        if k == "NSStickerPacks" and isinstance(v, list):
            existing = list(merged.get(k) or [])
            for pack_id in v:
                if pack_id not in existing:
                    existing.append(pack_id)
            merged[k] = existing
        elif k == "CFBundleIcons" and isinstance(v, dict) and isinstance(merged.get(k), dict):
            icons = dict(merged[k])
            if isinstance(v.get("CFBundlePrimaryIcon"), dict) and isinstance(icons.get("CFBundlePrimaryIcon"), dict):
                icons["CFBundlePrimaryIcon"] = {**icons["CFBundlePrimaryIcon"], **v["CFBundlePrimaryIcon"]}
            for ik, iv in v.items():
                if ik != "CFBundlePrimaryIcon":
                    icons[ik] = iv
            merged[k] = icons
        else:
            merged[k] = v
    return merged


def deliver(o, docs, platform, one, files, partial, before="", copies=(), extra_files=None, all_docs=None):
    """Writes the compiled files ({name: bytes} and the (source, name) pairs of `copies`) into the --compile folder, the partial Info.plist and the dependency file, and lists them as actool does on every platform:
    sorted, with an empty line at the end (242 of 242 live runs of actool 25098; c552 i_macos and c569 m_*, n_* for Xcode 26.0). before: the document warnings and notices that precede the list."""
    out = one("--compile"); words = left_out(o, docs, platform, one, before)  # first: it can refuse a set that the platform has no use for
    partial = {**partial, **colour_keys(o, docs, platform, one)}; os.makedirs(out, exist_ok=True); at = lambda n: os.path.abspath(os.path.join(out, n))
    extra_files = extra_files or {}
    s_packs = {n.split("/", 1)[0] for n in extra_files if n.split("/", 1)[0].lower().endswith(".stickerpack")}
    a_packs = {n.split("/", 1)[0] for n in files if n.split("/", 1)[0].lower().endswith(".stickerpack")}
    dup_packs = sorted(s_packs & a_packs)
    if dup_packs:
        import unicar
        raise unicar.CarError(docs[0], f"duplicate sticker pack '{dup_packs[0]}' across .xcstickers and .xcassets catalogues")
    all_files = {**files, **extra_files}
    res = [at(n) for n in all_files] + [at(n) for _, n in copies]
    if extra_files or files:
        import stickercar
        for n in all_files:
            stickercar.confine_output_path(out, n)
    if extra_files:
        import stickercar
        for n, data in extra_files.items():
            dst = stickercar.confine_output_path(out, n)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "wb") as f: f.write(data)
    for n, data in files.items():
        dst = stickercar.confine_output_path(out, n)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f: f.write(data)
    for src, n in copies: shutil.copyfile(src, at(n))
    cgbi_icons([at(n) for n in all_files if n.endswith(".png")], platform, o, docs[0])  # 10.INIX-799
    pp = one("--output-partial-info-plist")
    if pp:
        with open(pp, "wb") as f: f.write(plistlib.dumps(partial, fmt=plistlib.FMT_XML))
        res.append(os.path.abspath(pp))
    res.sort()
    if one("--export-dependency-info"):
        with open(one("--export-dependency-info"), "wb") as f: f.write(dependency_info(dep_version(), all_docs or docs, res))
    section = lambda k: f"/* com.apple.actool.{k} */\n{SAID[k]}" if SAID[k] else ""
    sys.stdout.write(section("errors") + words + section("notices") + "/* com.apple.actool.compilation-results */\n" + "".join(x + "\n" for x in res) + "\n")
    return 1 if SAID["errors"] else 0


# 4.INIX-552: catalogues that hold no image file at all (examples/asset-oracle/c552, the k_* cases: Kingfisher-Demo's iOS, tvOS, macOS and watchOS
# catalogues). actool writes no Assets.car for them, an empty partial Info.plist and a dependency file with the catalogue and that plist; the
# GenerateAssetSymbols run writes the three symbol files and nothing else. Measured with Swift Build's own command lines on these platforms only.
EMPTY_PLATFORMS = ("iphonesimulator", "appletvsimulator", "macosx", "watchsimulator", "watchos")
EMPTY_KINDS = (".appiconset", ".launchimage", ".brandassets", ".complicationset")  # folders that hold only Contents.json files (stacks, layers and image sets of a brand asset or complication set too)
# 3.INIX-567: the Xcode watchOS template catalogues (Alamofire's watchOS Example, examples/xcodeproj-watch-assets): an image-free app icon set and a
# complication set of image-free image sets, compiled with --complication, write no Assets.car, the empty partial plist, the dependency file and the empty
# symbol files, as 4.INIX-552's empty catalogues (oracle567.sh section D, runs 41010549765 and 41010552789, watchsimulator and watchos, MDT 6.0 and 9.0).
# On the watchOS device only these two kinds were measured.
EMPTY_DEVICE_KINDS = {"watchos": (".appiconset", ".complicationset")}
# 10.INIX-799: --compress-pngs is allowed: an image-free catalogue has no PNG to compress, and Swift Build passes the flag by default (ASSETCATALOG_COMPILER_COMPRESS_PNGS)
EMPTY_OPTS = {"--compress-pngs", "--complication", "--compile", "--output-format", "--notices", "--warnings", "--export-dependency-info", "--output-partial-info-plist", "--app-icon", "--launch-image",
              "--enable-on-demand-resources", "--development-region", "--leaderboard-identifier-prefix", "--leaderboard-set-identifier-prefix", "--target-device",
              "--minimum-deployment-target", "--platform", "--bundle-identifier", "--generate-swift-asset-symbols", "--generate-objc-asset-symbols",
              "--generate-asset-symbol-index", "--generate-swift-asset-symbol-extensions"}
ACTOOL_VERSION = {"26": "actool-24127", "27": "actool-25098"}
ACTOOL_SHORT = {"24127": "26.0", "25098": "27.0"}  # the dependency file's version record (c552 oracle): Xcode 26.0 by default, INIX_ACTOOL_XCODE=27 for Xcode 27.0
EMPTY_PLIST = b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0">\n<dict/>\n</plist>\n'
EMPTY_INDEX = b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0">\n<dict>\n\t<key>colors</key>\n\t<array/>\n\t<key>images</key>\n\t<array/>\n\t<key>symbols</key>\n\t<array/>\n</dict>\n</plist>\n'
EMPTY_OBJC = b'#import <Foundation/Foundation.h>\n\n#if __has_attribute(swift_private)\n#define AC_SWIFT_PRIVATE __attribute__((swift_private))\n#else\n#define AC_SWIFT_PRIVATE\n#endif\n\n#undef AC_SWIFT_PRIVATE\n'


def dep_version():
    v = ACTOOL_VERSION.get(os.environ.get("INIX_ACTOOL_XCODE") or "26")
    if v is None: die(TOOL, "INIX_ACTOOL_XCODE must be 26 or 27")
    return v


def image_free(docs):
    """{set name: kind} when every catalogue holds only image-free icon, launch image and brand asset sets (and stray files at its top), else None.
    4.INIX-569: an iOS launch image set may hold images (its folder is then also in LAUNCH_DIRS); launch_images() checks them."""
    sets = {}; LAUNCH_DIRS.clear()
    for doc in docs:
        for name in os.listdir(doc):
            p = os.path.join(doc, name)
            if not os.path.isdir(p): continue  # Contents.json, or a stray file such as Xcode's README__ignoredByTemplate__
            stem, ext = os.path.splitext(name)
            if ext not in EMPTY_KINDS: return None
            if ext == ".launchimage" and any(f != "Contents.json" for f in os.listdir(p)):
                if any(os.path.isdir(os.path.join(p, f)) for f in os.listdir(p)): return None
                sets[stem] = ext; LAUNCH_DIRS[stem] = p; continue
            for r, _, fs in os.walk(p):
                if any(f != "Contents.json" for f in fs): return None
                try:
                    import watchcar
                    c = watchcar.load(os.path.join(r, "Contents.json"))
                except (OSError, ValueError, watchcar.CarError): return None
                if not isinstance(c, dict) or not isinstance(c.get("images", []), list) or any(not isinstance(e, dict) or "filename" in e for e in c.get("images", [])): return None  # a slot that names a file (even a missing one)
                if ext == ".complicationset" and r != p and not r.endswith(".imageset"): return None  # a complication set holds image sets only
                if ext not in (".brandassets", ".complicationset") and r != p: return None
            sets[stem] = ext
    return sets


LAUNCH_DIRS = {}  # set name -> folder of the launch image sets with images (image_free)
# 4.INIX-569 (examples/asset-oracle{,-xcode27}/c569/l_*, c552/i_ios_launch): the iOS 7.0 and later slots of Xcode's launch image set.
# (idiom, subtype, minimum-system-version) -> (name part, whether the orientation is part of the name, width and height in points of the portrait form)
LAUNCH_SLOTS = {("iphone", None, "7.0"): ("700", False, 320, 480), ("iphone", "retina4", "7.0"): ("700-568h", False, 320, 568),
                ("ipad", None, "7.0"): ("700", True, 768, 1024), ("iphone", "667h", "8.0"): ("800-667h", False, 375, 667),
                ("iphone", "736h", "8.0"): ("800-{o}-736h", True, 414, 736), ("iphone", "2436h", "11.0"): ("1100-{o}-2436h", True, 375, 812),
                ("iphone", "2688h", "12.0"): ("1200-{o}-2688h", True, 414, 896), ("iphone", "1792h", "12.0"): ("1200-{o}-1792h", True, 414, 896)}
LAUNCH_SCALES = {("iphone", None): ("2x",), ("iphone", "retina4"): ("2x",), ("ipad", None): ("1x", "2x"), ("iphone", "667h"): ("2x",),
                 ("iphone", "736h"): ("3x",), ("iphone", "2436h"): ("3x",), ("iphone", "2688h"): ("3x",), ("iphone", "1792h"): ("2x",)}
LAUNCH_LANDSCAPE = {("ipad", None), ("iphone", "736h"), ("iphone", "2436h"), ("iphone", "2688h"), ("iphone", "1792h")}


# 4.INIX-569 (c569 l_ios6*, l_mix*): the iOS 6 slots (no minimum-system-version). (idiom, subtype) -> (name part, whether the orientation is part of the name, points of the portrait form)
LAUNCH6_SLOTS = {("iphone", None): ("", False, 320, 480), ("iphone", "retina4"): ("-568h", False, 320, 568), ("ipad", None): ("", True, 768, 1024)}
LAUNCH6_SCALES = {("iphone", None): ("1x", "2x"), ("iphone", "retina4"): ("2x",), ("ipad", None): ("1x", "2x")}
LAUNCH_REQUIRED = "warning: An iPhone Retina (4-inch) launch image for iOS 7.0 and later is required."
LAUNCH6_NOTICE = "notice: This launch image only applies to iOS 6.x and prior but the minimum deployment is 7.0 or later."


def launch_images(folder, name, devices):
    """4.INIX-569: ([(source PNG, file name, UILaunchImages entry or None for an iOS 6 image, minimum OS)], size warnings, notices, whether the set has the
    iPhone Retina (4-inch) iOS 7.0 image) for the slots the target devices keep, or dies for what was not compared (examples/asset-oracle{,-xcode27}/c569/l_*).
    actool leaves an image of the wrong size out with a warning (l_wrong, l_wrong_pad); it copies the iOS 6 full-screen images under their old names, drops the
    iPad to-status-bar ones and gives a notice for the iOS 6 iPhone Retina (4-inch) image (l_ios6*)."""
    import struct, watchcar
    try: imgs = watchcar.load(os.path.join(folder, "Contents.json")).get("images", [])
    except watchcar.CarError as e: die(folder, e.msg)
    out, seen, retina4, wrong, notices, full6 = [], set(), False, [], [], set()
    for e in imgs:
        if e.get("filename") and e.get("minimum-system-version") is None and e.get("extent") == "full-screen": full6.add((e.get("idiom"), e.get("scale"), e.get("orientation")))
    for e in imgs:
        if not e.get("filename"): continue
        idiom, sub, msv, sc, ori, ext = e.get("idiom"), e.get("subtype"), e.get("minimum-system-version"), e.get("scale"), e.get("orientation"), e.get("extent")
        bad = set(e) - {"filename", "idiom", "subtype", "minimum-system-version", "scale", "orientation", "extent"} or ori not in ("portrait", "landscape")
        if msv is None:
            bad = bad or (idiom, sub) not in LAUNCH6_SLOTS or sc not in LAUNCH6_SCALES[(idiom, sub)] or ori == "landscape" and idiom != "ipad" \
                or ext not in ("full-screen", "to-status-bar") or ext == "to-status-bar" and idiom != "ipad"
        else:
            bad = bad or ext != "full-screen" or (idiom, sub, msv) not in LAUNCH_SLOTS or sc not in LAUNCH_SCALES[(idiom, sub)] or ori == "landscape" and (idiom, sub) not in LAUNCH_LANDSCAPE
        if bad:
            die(folder, f"unsupported launch image slot {json.dumps({k: v for k, v in e.items() if k != 'filename'}, sort_keys=True)}: only Xcode's iOS 6 and iOS 7.0 and later slots were compared (INIX-569)")
        if ext == "to-status-bar" and (idiom, sc, ori) in full6: continue  # actool drops it beside its full-screen image (c569 l_ios6) and copies it under that name when alone (l_ios6_part)
        part, named, w, h = LAUNCH6_SLOTS[(idiom, sub)] if msv is None else LAUNCH_SLOTS[(idiom, sub, msv)]
        if ext == "to-status-bar": w, h = (w, h - 20) if ori == "portrait" else (w - 20, h)  # 768 x 1004 points (portrait), 1024 x 748 (landscape)
        try:
            src = watchcar.safe_path(folder, e["filename"])
            data = watchcar.read_file(folder, e["filename"]) if watchcar.safe_isfile(folder, e["filename"]) else b""
        except watchcar.CarError as ex: die(folder, ex.msg)
        if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR": die(folder, f"launch image '{e['filename']}' is not a PNG file (INIX-569)")
        pw, ph = struct.unpack(">II", data[16:24]); k = int(sc[0])
        want = (w * k, h * k) if ori == "portrait" else (h * k, w * k)
        if (pw, ph) != want:
            if msv is None or idiom not in devices: die(folder, f"unsupported launch image '{e['filename']}' of the wrong size ({pw}x{ph}, not {want[0]}x{want[1]}) in an iOS 6 slot or for a device not built for: not compared (INIX-569)")
            wrong.append(f"./{name}.launchimage/[{idiom}][{sub or ''}][{sc}][{ori}][{ext}][{msv}]: warning: {name}.launchimage/{e['filename']} is {pw}x{ph} but should be {want[0]}x{want[1]}.")
            continue
        if idiom == "iphone" and sub == "retina4" and msv == "7.0": retina4 = True
        if idiom not in devices: continue
        o = ori.capitalize()
        if msv is None:
            stem = name + part + (f"-{o}" if named else "")
            if sub == "retina4": notices.append(f"./{name}.launchimage/[{idiom}][{sub}][{sc}][{ori}][{ext}][]: {LAUNCH6_NOTICE}")
        else:
            stem = f"{name}-" + (part.format(o=o) if "{o}" in part else part + (f"-{o}" if named else ""))
        fn = stem + ("" if sc == "1x" else "@" + sc) + ("~ipad" if idiom == "ipad" else "") + ".png"
        if fn in seen: die(folder, f"two launch images for {fn} (INIX-569)")
        seen.add(fn)
        ent = None if msv is None else {"UILaunchImageMinimumOSVersion": msv, "UILaunchImageName": stem, "UILaunchImageOrientation": o, "UILaunchImageSize": f"{{{w}, {h}}}"}
        out.append((src, fn, ent, 0.0 if msv is None else float(msv)))
    if len(wrong) > 1: die(folder, "unsupported launch image set with more than one image of the wrong size: the order of actool's warnings was not compared (INIX-569)")
    if len(notices) > 1: die(folder, "unsupported launch image set with more than one iOS 6 notice (INIX-569)")
    return out, wrong, notices, retina4


def launch_plan(o, docs, one, launch, folder):
    """4.INIX-569: ([(source PNG, output name)], partial Info.plist keys, the document warnings and notices text) of the launch image set `launch`, or dies for what was not compared.
    c569 l_mdt8, l_mdt11, l_mdt12 and l_ios6_mdt12 give the same files as 13.0 and later, deprecation warning included (Xcode 26.0 and 27.0)."""
    mdt = one("--minimum-deployment-target")
    try: ok = float(mdt) >= 8
    except (TypeError, ValueError): ok = False
    if not ok: die(docs[0], f"unsupported launch image with --minimum-deployment-target {mdt}: compared at 8.0 and later only (INIX-569)")
    if len(docs) != 1: die(docs[0], "unsupported launch image with several catalogues (INIX-569)")
    if set(LAUNCH_DIRS) != {launch}: die(docs[0], "unsupported launch image beside another launch image set with images: Xcode 26.0 and 27.0 print their warnings in different orders (c569 l_wrong_two, INIX-569)")
    devices = set(o.get("--target-device", [])) or {"iphone", "ipad"}
    if devices - {"iphone", "ipad"}: die(docs[0], f"unsupported --target-device {sorted(devices)} with a launch image (INIX-569)")
    imgs, wrong, notices, retina4 = launch_images(folder, launch, devices)
    if not imgs: die(folder, "unsupported launch image set with no image for the target devices: not compared (INIX-569)")
    # entries newest first (by minimum OS, then in the set's order), one per name (c569 l_all7: the 1x and 2x iPad images share theirs)
    entries, names = [], set()
    for _, _, ent, _ in sorted(imgs, key=lambda t: -t[3]):
        if ent and ent["UILaunchImageName"] not in names: names.add(ent["UILaunchImageName"]); entries.append(ent)
    keys = ({"UILaunchImages": entries} if entries else {}) | ({"UILaunchImageFile": launch} if any(ent is None for _, _, ent, _ in imgs) else {})
    sizes = "".join(f"{docs[0]}:{w}\n" for w in wrong)
    warn = WARNINGS + sizes + f"{docs[0]}:./{launch}.launchimage: warning: Launch images are deprecated in iOS 13.0. Use a launch storyboard or XIB instead.\n"
    if "iphone" in devices and not retina4: warn += f"{docs[0]}:./{launch}.launchimage: {LAUNCH_REQUIRED}\n"
    warn += sizes  # actool prints each size warning twice, around the others (c569 l_wrong, l_wrong_pad)
    if notices: warn += NOTICES + "".join(f"{docs[0]}:{n}\n" for n in notices)
    return [(src, fn) for src, fn, _, _ in imgs], keys, warn


def empty_car(o, docs, platform, one):
    if platform not in EMPTY_PLATFORMS + ("iphoneos",) or set(o) - EMPTY_OPTS: return None
    sets = image_free(docs)
    if sets is None: return None
    if platform == "iphoneos" and not LAUNCH_DIRS: return None  # the image-free cases were measured on the simulator platforms
    if LAUNCH_DIRS and platform not in ("iphoneos", "iphonesimulator"): die(docs[0], f"unsupported launch image with images for {platform}: only iOS was compared (a tvOS launch image goes into Assets.car, INIX-569)")
    if platform in EMPTY_DEVICE_KINDS and any(k not in EMPTY_DEVICE_KINDS[platform] for k in sets.values()): return None
    comp = one("--complication")
    if comp and sets.get(comp) != ".complicationset" or ".complicationset" in sets.values() and (not comp or platform not in ("watchsimulator", "watchos")): return None
    icon, launch = one("--app-icon"), one("--launch-image")
    if icon and sets.get(icon) not in (".appiconset", ".brandassets") or launch and sets.get(launch) != ".launchimage": return None
    if one("--enable-on-demand-resources") not in (None, "NO"): return None
    gen = [one(k) for k in ("--generate-swift-asset-symbols", "--generate-objc-asset-symbols", "--generate-asset-symbol-index")]
    if any(gen):
        if not all(gen): return None  # Swift Build always asks for the three together
        sw, objc, index = gen
        ext = one("--generate-swift-asset-symbol-extensions") or "YES"
        if ext not in ("YES", "NO"): die(docs[0], f"bad --generate-swift-asset-symbol-extensions {ext}")
        try: text = (symbols.asset_symbols_swift_ext if ext == "YES" else symbols.asset_symbols_swift)([], platform, one("--minimum-deployment-target"), libs=symbols.frameworks(o.get("--generate-asset-symbol-framework-support") or ()))
        except symbols.Unsupported as e: die(docs[0], f"unsupported asset symbol generation: {e}")
        for p, data in ((index, EMPTY_INDEX), (objc, EMPTY_OBJC), (sw, text.encode())):
            os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True); open(p, "wb").write(data)
        outs = sorted(os.path.abspath(p) for p in gen)
    else:
        if not one("--compile"): die(docs[0], "--compile is required")
        os.makedirs(one("--compile"), exist_ok=True); outs = []; warn = ""
        partial = EMPTY_PLIST
        if launch and LAUNCH_DIRS and launch not in LAUNCH_DIRS: die(docs[0], "unsupported image-free launch image set beside another launch image set with images: not compared (INIX-569)")
        if launch and launch in LAUNCH_DIRS:
            copies, entries, warn = launch_plan(o, docs, one, launch, LAUNCH_DIRS[launch])
            for src, fn in copies:
                dst = os.path.join(one("--compile"), fn); shutil.copyfile(src, dst); outs.append(os.path.abspath(dst))  # a byte copy (c569 l_*)
            partial = plistlib.dumps(entries, fmt=plistlib.FMT_XML) if entries else EMPTY_PLIST  # entries: the launch keys of the partial Info.plist
        pp = one("--output-partial-info-plist")
        if pp: open(pp, "wb").write(partial); outs.append(os.path.abspath(pp))
        outs.sort()  # actool lists and records the plist and the images sorted (c569 l_all7)
        if one("--export-dependency-info"):
            open(one("--export-dependency-info"), "wb").write(dependency_info(dep_version(), docs, outs))
        sys.stdout.write(warn)
    sys.stdout.write("/* com.apple.actool.compilation-results */\n" + "".join(x + "\n" for x in outs) + "\n")
    return 0


def launch_set(o, docs, platform):
    """The name of the iOS launch image set with images that --launch-image names beside other asset sets (c569 l_logo), noted in LAUNCH_DIRS. Any other launch image set gives no file and no warning (mo-u65lcr, y-odd-ios)."""
    if platform not in ("iphoneos", "iphonesimulator") or "--launch-image" not in o: return None
    name = o["--launch-image"][-1]; LAUNCH_DIRS.clear()
    import watchcar
    for doc in docs:
        if not watchcar.safe_isdir(doc, name + ".launchimage"): continue
        p = watchcar.safe_path(doc, name + ".launchimage")
        if any(f != "Contents.json" for _, _, fs in os.walk(p) for f in fs): LAUNCH_DIRS[name] = p
    return name if LAUNCH_DIRS else None


# The options that do not change the car: the last six were compared with and without (mo-u65lcr, o2-* and p3-*)
MOBILE_OPTIONS = {"--compile", "--platform", "--minimum-deployment-target", "--app-icon", "--accent-color", "--output-partial-info-plist", "--export-dependency-info", "--target-device", "--output-format",
                  "--development-region", "--bundle-identifier", "--target-name", "--enable-incremental-distill", "--enable-on-demand-resources", "--notices", "--warnings", "--errors", "--compress-pngs", "--skip-app-store-deployment",
                  "--widget-background-color", "--include-language", "--include-partial-info-plist-localizations", "--optimization", "--ui-framework-family",
                  "--leaderboard-identifier-prefix", "--leaderboard-set-identifier-prefix"}  # Swift Build passes the last two to every tvOS target; they name Game Center sets, a kind of asset that is an error (c552 i_tvos, i_tvos_ext)
UNIFIED_OPTIONS = {"--alternate-app-icon", "--include-all-app-icons", "--standalone-icon-behavior", "--launch-image", "--complication",
                   "--sticker-pack-identifier-prefix", "--sticker-pack-strings-file", "--stickers-icon-role", "--include-sticker-content"}  # what scripts/assets/unicar.py / stickercar.py read as well
SYMBOL_OPTIONS = ("--generate-swift-asset-symbols", "--generate-objc-asset-symbols", "--generate-asset-symbol-index")
LOW_MAC = "unsupported macOS catalogue at --minimum-deployment-target {}: actool adds an older form of each image for releases before 10.15, which was not compared (INIX-608, INIX-569, mo-u65lcr)"
OLDEST = {"iphoneos": (13,), "iphonesimulator": (13,), "appletvos": (13,), "appletvsimulator": (13,), "watchos": (6,), "watchsimulator": (6,), "macosx": (10, 15)}  # the first release without a second, older form of each image in actool's car


def before(mdt, release):
    try: return tuple(int(n) for n in mdt.split(".")) < release
    except ValueError: return True


def aged(docs, platform, mdt):
    """Does actool write a second, older form of the images of these catalogues for the deployment target? A texture set has one form only (zy-lowt-mac1013, zy-lowt-ios12)."""
    kinds = {os.path.splitext(n)[1] for d in docs for n in (d.rstrip("/"), *(n for _, ds, _ in os.walk(d) for n in ds))}
    return before(mdt, OLDEST[platform]) and bool(kinds - {"", ".xcassets", ".textureset", ".mipmapset"})


def unified_car(o, docs, platform, one, extra_files=None, extra_partial=None, extra_notes=(), all_docs=None):
    """mo-u65lcr: Assets.car from scripts/assets/unicar.py, which writes every asset kind on all five platforms and on Mac Catalyst. A drawing that can differ from actool's and a type that was inferred give a
    note, an option that was not compared gives a warning; INIX_ACTOOL_STRICT=1 refuses all three."""
    import unicar, icnsmac, icnscat
    plat, devices = unified_platform(o, platform, one); icon, launch, mdt, strict = one("--app-icon"), one("--launch-image"), one("--minimum-deployment-target"), os.environ.get("INIX_ACTOOL_STRICT") == "1"
    doubts = [(docs[0], "warning", f"option {k} was not compared with actool" + ("; the car is not thinned" if k.startswith("--filter-for-") else "")) for k in sorted(set(o) - MOBILE_OPTIONS - UNIFIED_OPTIONS)]
    if platform != "macosx" and mdt and platform in OLDEST and aged(docs, platform, mdt): doubts.append((docs[0], "warning", f"deployment target {mdt}: actool also writes an older form of each image for releases before {OLDEST[platform][0]}.0; this car does not have it"))
    copies, keys, said = launch_plan(o, docs, one, launch, LAUNCH_DIRS[launch]) if launch and launch_set(o, docs, platform) else ([], {}, "")
    try:
        if platform == "macosx" and plat != "catalyst" and aged(docs, platform, mdt or "14.0"): raise unicar.CarError(docs[0], LOW_MAC.format(mdt))
        car, partial, got = unicar.compile_catalogues(docs, mdt or {"watch": "10.0", "vision": "1.0"}.get(unicar.PLATFORM[plat], "15.0"), plat, devices, launch if platform in TV_PLATFORMS else None, icon, one("--complication"),
                                                      "--include-all-app-icons" in o or o.get("--alternate-app-icon", []), one("--standalone-icon-behavior") or "default",
                                                      sticker_id_prefix=one("--sticker-pack-identifier-prefix"),
                                                      sticker_strings_file=one("--sticker-pack-strings-file"),
                                                      sticker_icon_role=one("--stickers-icon-role"))
        files = {**({"Assets.car": car} if car else {}), **got.loose}
        if got.icon_set and platform == "macosx":  # the file has the name of the icon (n4-cat-named, 4.INIX-569 m_named: Mac Icon.icns); an Icon Composer bundle is no set and brought its own file (ic-cat)
            scaled = []; files[icon + ".icns"] = (icnscat if plat == "catalyst" and not got.mac_icon else icnsmac).compile_set(got.icon_set, scaled); doubts += [(p, "note", t) for p, t in scaled]
    except unicar.W.SecurityError: raise
    except (unicar.CarError, icnsmac.IcnsError, icnscat.IcnsError) as e: print(e, file=sys.stderr); return None
    doubts += [(p, "note", t) for p, t in got.doubts()]
    for path, kind, text in doubts: print(f"{path}: {'error' if strict else kind}: {text}" + (" (refused: INIX_ACTOOL_STRICT=1)" if strict else ""), file=sys.stderr)
    for note in extra_notes: print(note, file=sys.stderr)
    if strict and doubts: return None
    if got.unfit: SAID["errors"] += f'{got.unfit + ": " if len(docs) == 1 else ""}error: The stickers icon set, app icon set, or icon stack named "{icon}" did not have any applicable content.\n'
    if got.notes: said = WARNINGS + "".join(n + "\n" for n in got.notes) + said.removeprefix(WARNINGS)
    merged_partial = _merge_partial({**partial, **keys}, extra_partial) if extra_partial else {**partial, **keys}
    try: return deliver(o, docs, platform, one, files, merged_partial, said, copies, extra_files=extra_files, all_docs=all_docs)
    except unicar.W.SecurityError: raise
    except unicar.CarError as e: print(e, file=sys.stderr); return None


def viraptor_car(o, docs, platform, one, g, extra_files=None, extra_partial=None, extra_notes=(), all_docs=None):
    """The last resort for iOS and macOS outside strict mode: viraptor/actool, whose Assets.car has Apple's keys and layouts but not its bytes."""
    import watchcar
    doc = docs[0] if len(docs) == 1 else merged(docs); out = one("--compile")
    extra_files = extra_files or {}
    try:
        guard_catalogues([doc])
        os.makedirs(out, exist_ok=True); cmd = [doc, "--output-format", "human-readable-text"]
        for k in ("--compile", "--platform", "--minimum-deployment-target", "--app-icon", "--accent-color", "--widget-background-color", "--standalone-icon-behavior",
                  "--development-region", "--include-partial-info-plist-localizations", "--output-partial-info-plist", "--export-dependency-info", "--target-device",
                  "--alternate-app-icon", "--include-language"):
            if k == "--app-icon" and not g.icons: continue  # 3.INIX-537: Xcode 27 actool writes no CFBundleIcons for an icon set without images (oracle run 40882724845: partial plist {})
            if k == "--accent-color" and not any(("color", v) in g.assets for v in o.get(k, [])): continue  # ... nor NSAccentColorName for a colour set without a colour
            for v in o.get(k, []): cmd += [k, v]
        cmd += [k for k in ("--compress-pngs", "--include-all-app-icons", "--skip-app-store-deployment") if k in o]
        stdout = viraptor(cmd, docs[0])
        # 10.INIX-799: the loose PNGs viraptor copied into the --compile folder (the 60 pt iPhone and 76 pt iPad icons of a legacy set)
        cgbi_icons([l.strip() for l in stdout.splitlines() if l.strip().endswith(".png") and os.path.realpath(os.path.dirname(l.strip())) == os.path.realpath(out)], platform, o, docs[0])
        car = os.path.join(out, "Assets.car")
        if g.assets or (g.icons and ("--app-icon" in o or "--include-all-app-icons" in o)):  # an empty car for a catalogue with assets must never pass
            import car as carmod  # scripts/assets/car.py
            try: n = len(carmod.parse(open(car, "rb").read())["renditions"])
            except Exception as e: die(docs[0], f"no usable Assets.car was produced ({e})")
            if n == 0: die(docs[0], "Assets.car holds no renditions although the catalogue has assets")
        extra_paths = []
        if extra_files:
            import stickercar
            for n, data in sorted(extra_files.items()):
                dst = stickercar.confine_output_path(out, n)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with open(dst, "wb") as f: f.write(data)
                extra_paths.append(dst)
        for note in extra_notes: print(note, file=sys.stderr)
        sys.stdout.write(stdout)
        pp = one("--output-partial-info-plist")
        if pp:
            if extra_partial:
                base = {}
                if os.path.exists(pp):
                    with open(pp, "rb") as f: base = plistlib.load(f)
                with open(pp, "wb") as f: f.write(plistlib.dumps(_merge_partial(base, extra_partial), fmt=plistlib.FMT_XML))
            elif not os.path.exists(pp):
                with open(pp, "wb") as f: plistlib.dump({}, f)
        dep = one("--export-dependency-info")
        if dep and (extra_files or (all_docs and len(all_docs) > len(docs)) or not os.path.exists(dep)):
            outs = ([car] if os.path.exists(car) else []) + extra_paths + ([os.path.abspath(pp)] if pp and os.path.exists(pp) else [])
            with open(dep, "wb") as f: f.write(dependency_info(dep_version(), all_docs or docs, sorted(set(outs))))
        return 0
    finally:
        if doc != docs[0]: shutil.rmtree(os.path.dirname(doc), ignore_errors=True)


def guard_catalogues(docs):
    """Verify every directory and referenced filename inside every input catalogue stays confined before any external fallback."""
    import watchcar
    def walk_refs(folder, obj, doc):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k in ("filename", "image-name") and isinstance(v, str) and v: watchcar.safe_path(folder, v, root=doc)
                else: walk_refs(folder, v, doc)
        elif isinstance(obj, list):
            for item in obj: walk_refs(folder, item, doc)
    for d in docs:
        seen = {os.path.realpath(d)}
        stack = [d]
        while stack:
            cur = stack.pop()
            for name in sorted(os.listdir(cur)):
                raw_p = os.path.join(cur, name)
                if os.path.islink(raw_p): watchcar.safe_path(cur, name, root=d)
                if os.path.isdir(raw_p):
                    p = watchcar.safe_path(cur, name, root=d)
                    rp = os.path.realpath(p)
                    if rp in seen: raise watchcar.SecurityError(raw_p, "symlink loop in asset catalogue")
                    seen.add(rp); stack.append(p)
                elif name == "Contents.json":
                    try: walk_refs(cur, watchcar.load(raw_p), d)
                    except watchcar.SecurityError: raise
                    except watchcar.CarError: pass


def attempt(writer, *a):
    """(exit code or None, what it said on stderr) of a writer that can refuse."""
    import watchcar
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        try: rc = writer(*a)
        except watchcar.SecurityError as e: print(e, file=sys.stderr); rc = 1
        except SystemExit: rc = None  # die()
    return rc, err.getvalue()


def tagged(docs):
    """The first folder whose Contents.json has on-demand resource tags, or None."""
    import watchcar
    for d in docs:
        for r, _, fs in os.walk(d):
            if "Contents.json" not in fs: continue
            try:
                if b"on-demand-resource-tags" in watchcar.read_file(r, "Contents.json", root=d): return r
            except watchcar.CarError: continue
    return None


def symbol_run(o, docs, platform, one):
    """The run that writes the symbol files alone, a task of its own in Swift Build. The dependency file and the partial Info.plist are the link step's files, not outputs of this task, so they are deliberately not written here.
    The files do not depend on the car: every platform and every asset kind goes this way (mo-u65lcr: 25 live runs of actool 25098 on the five platforms and on Mac Catalyst)."""
    import unicar
    sw, objc, index = (one(k) for k in SYMBOL_OPTIONS); files = []; bad = lambda why: die(docs[0], f"unsupported asset symbol generation: {why}")
    try: sets = unicar.symbol_sets(docs, *unified_platform(o, platform, one), one("--app-icon"), one("--complication")); words = left_out(o, docs, platform, one, symbols=True)
    except unicar.CarError as e: bad(str(e).replace(os.linesep, " "))
    try:
        if sw:
            # 4.INIX-608: Swift Build writes the option only for NO, so ASSETCATALOG_COMPILER_GENERATE_SWIFT_ASSET_SYMBOL_EXTENSIONS = YES (Maccy) arrives as no option: actool's default, YES (4.INIX-552)
            ext = one("--generate-swift-asset-symbol-extensions") or "YES"; back = one("--generate-asset-symbol-backwards-deployment-support")
            if ext not in ("YES", "NO"): die(docs[0], f"bad --generate-swift-asset-symbol-extensions {ext}")
            if back not in (None, "YES", "NO"): die(docs[0], f"bad --generate-asset-symbol-backwards-deployment-support {back}")
            if back == "YES" and platform not in ("iphoneos", "iphonesimulator"): bad(f"--generate-asset-symbol-backwards-deployment-support YES on {platform} (compared on iOS only, INIX-569)")
            # YES writes the backwards-deployment form whatever the deployment target (Xcode 27.0 names-ios17-bd equals names-ios15, 4.INIX-569)
            mdt = "1.0" if back == "YES" and one("--minimum-deployment-target") else one("--minimum-deployment-target")
            kept = [("color" if k == "color" else "image", n, t) for k, n, _, _, t in sets]; form = "iphoneos" if unified_platform(o, platform, one)[0] == "catalyst" else platform  # Mac Catalyst compares its target with the iOS release (g5-cat). An image set and a symbol set of one name are one member of the Swift file, only the header warns about them (dm-every-s)
            # 4.INIX-618 (c569 y_no_*, Xcode 26.0 and 27.0): with extensions NO a thinnable set has no symbol, unlike YES (its thinnableName form)
            text = (symbols.asset_symbols_swift_ext if ext == "YES" else symbols.asset_symbols_swift)(list(dict.fromkeys((k, n) for k, n, _ in kept)), form, mdt, frozenset((k, n) for k, n, t in kept if t), libs=symbols.frameworks(o.get("--generate-asset-symbol-framework-support") or ()))
            files.append((sw, text.encode()))
        own = [n[:n.rfind("/") + 1] + os.path.splitext(os.path.basename(r))[0] for _, n, _, r, _ in sets]  # the names of the folders: the image of a complication has another one in the car (tr-roless)
        if objc: files.append((objc, symbols.asset_symbols_objc([(k, n, f) for (k, n, *_), f in zip(sets, own)], one("--bundle-identifier")).encode()))
        if index: files.append((index, symbols.asset_symbols_index([(k, f, d, r) for (k, _, d, r, _), f in zip(sets, own)])))
    except symbols.Unsupported as e: bad(f"{e} (INIX-122)")
    for path, data in files:  # after the last check: a run with an error leaves no file
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "wb") as f: f.write(data)
    sys.stdout.write(words + "/* com.apple.actool.compilation-results */\n" + "".join(x + "\n" for x in sorted(os.path.abspath(p) for p, _ in files)) + "\n"); return 0  # sorted, as actool lists them (c552 S runs)


def main(argv):
    o, docs = parse_args(argv, VALUED, FLAGS, TOOL)
    one = lambda k: (o.get(k) or [None])[-1]
    if "--version" in o:
        # 4.INIX-569: the answer of the Xcode in use, byte for byte (examples/asset-oracle{,-xcode27}/c552/actool-version.txt)
        b = dep_version().split("-")[1]
        short = ACTOOL_SHORT[b]
        if b == "25098" and os.environ.get("INIX_ACTOOL_XCODE_RELEASE"):  # 9.INIX-643: actool 25098 also ships in Xcode 27.1 and prints that release here
            short = os.environ["INIX_ACTOOL_XCODE_RELEASE"]
            if short not in ("27.0", "27.1"): die(TOOL, f"INIX_ACTOOL_XCODE_RELEASE must be 27.0 or 27.1, not {short}")
        sys.stdout.buffer.write(plistlib.dumps({"com.apple.actool.version": {"bundle-version": b, "short-bundle-version": short}}, fmt=plistlib.FMT_XML)); return 0
    if not docs: die(TOOL, "no input .xcassets given")
    for d in docs:
        if not os.path.isdir(d): die(d, "asset catalogue not found")
        if os.path.splitext(d.rstrip("/"))[1] not in (".xcassets", ".icon", ".xcstickers"): die(d, f"unsupported input '{os.path.basename(d)}' (expected .xcassets, .xcstickers, or .icon)")
    if "--print-asset-tag-combinations" in o:
        # Swift Build asks this of every app target (SWBApplePlatform/AssetCatalogCompiler.swift). Without on-demand-resource tags the answer is an empty list;
        # a tagged asset would need the real combinations, so it is rejected rather than answered wrongly (3.INIX-121).
        if tagged(docs): die(tagged(docs), "unsupported on-demand-resource-tags (INIX-078 stand-in)")
        sys.stdout.write(plistlib.dumps({"com.apple.actool.asset-tag-combinations": []}).decode()); return 0
    platform = one("--platform") or "macosx"; ios = platform in ("iphoneos", "iphonesimulator"); uikit = platform == "macosx" and one("--ui-framework-family") == "uikit"
    rc = empty_car(o, docs, platform, one)
    if rc is not None: return rc
    for k in REJECT_IF_SET:
        if k in o: die(docs[0], f"unsupported option {k} (INIX-078 stand-in)")
    if platform not in PLATFORMS and platform not in WATCH_PLATFORMS + VISION_PLATFORMS + TV_PLATFORMS: die(docs[0], f"unsupported platform '{platform}' (this Linux actool handles iphoneos, iphonesimulator, macosx, watchos, watchsimulator, appletvos, appletvsimulator, xros, xrsimulator)")
    if any(k in o for k in SYMBOL_OPTIONS): return symbol_run(o, docs, platform, one)
    if not one("--compile"): die(docs[0], "--compile is required")
    sticker_docs = [d for d in docs if d.rstrip("/").endswith(".xcstickers")]
    all_docs = list(docs)
    s_files, s_partial, s_notes = {}, {}, []
    if sticker_docs:
        import stickercar
        try:
            s_files, s_partial, s_notes = stickercar.compile_xcstickers(
                sticker_docs, platform, mdt=one("--minimum-deployment-target") or "17.0",
                id_prefix=one("--sticker-pack-identifier-prefix"),
                strings_file=one("--sticker-pack-strings-file"),
                icon_role=one("--stickers-icon-role"),
                app_icon=one("--app-icon"),
            )
            out = one("--compile")
            for n in s_files:
                stickercar.confine_output_path(out, n)
        except stickercar.W.SecurityError as e:
            print(e, file=sys.stderr); return 1
        except stickercar.CarError as e:
            die(e.path, e.msg)
        other_docs = [d for d in docs if not d.rstrip("/").endswith(".xcstickers")]
        if not other_docs:
            out = one("--compile"); os.makedirs(out, exist_ok=True)
            res = []
            try:
                for n, data in sorted(s_files.items()):
                    dst = stickercar.confine_output_path(out, n)
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    with open(dst, "wb") as f: f.write(data)
                    res.append(dst)
            except stickercar.W.SecurityError as e:
                print(e, file=sys.stderr); return 1
            pp = one("--output-partial-info-plist")
            if pp:
                with open(pp, "wb") as f: f.write(plistlib.dumps(s_partial, fmt=plistlib.FMT_XML))
                res.append(os.path.abspath(pp))
            res.sort()
            if one("--export-dependency-info"):
                with open(one("--export-dependency-info"), "wb") as f: f.write(dependency_info(dep_version(), docs, res))
            for note in s_notes: print(note, file=sys.stderr)
            sys.stdout.write("/* com.apple.actool.compilation-results */\n" + "".join(x + "\n" for x in res) + "\n")
            return 0
        # Mixed .xcstickers + .xcassets run: merge sticker outputs, partial plist, notes and deps into unified_car.
        docs = other_docs
    if "--launch-image" in o and not ios and platform not in TV_PLATFORMS: die(docs[0], f"unsupported option --launch-image for {platform}")
    if "--complication" in o and platform not in WATCH_PLATFORMS: die(docs[0], "unsupported option --complication outside watchOS (INIX-141)")
    if one("--enable-on-demand-resources") == "YES" and tagged(docs): die(docs[0], "unsupported option --enable-on-demand-resources YES with on-demand-resource-tags (INIX-078 stand-in)")
    import unicar
    try: check_names(o, docs, platform, one)
    except unicar.CarError as e: die(e.path, e.msg)
    rc, said = attempt(unified_car, o, docs, platform, one, s_files, s_partial, s_notes, all_docs)
    if rc is None and platform in PLATFORMS and not (uikit or any(d.rstrip("/").endswith(".icon") for d in docs)) and os.environ.get("INIX_VIRAPTOR_ACTOOL") and os.environ.get("INIX_ACTOOL_STRICT") != "1":
        import watchcar
        try:
            guard_catalogues(docs)
            g = Gate(platform)
            for d in docs: g.walk(d)
        except watchcar.SecurityError as e:
            print(e, file=sys.stderr); return 1
        if not (g.single or g.mac or g.dark or g.errors):
            print(f"{docs[0]}: warning: {said.strip().splitlines()[-1]}; falling back to viraptor/actool, whose Assets.car is not byte-equal to actool's", file=sys.stderr)
            try: return viraptor_car(o, docs, platform, one, g, s_files, s_partial, s_notes, all_docs)
            except watchcar.SecurityError as e: print(e, file=sys.stderr); return 1
    sys.stderr.write(said); return 1 if rc is None else rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
