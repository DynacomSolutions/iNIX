#!/usr/bin/env python3 -I
"""Linux `momc` stand-in for Swift Build (4.INIX-608): Core Data model compile and Swift code generation, equal to Xcode 26.0 and 27.0 momc for what it accepts.

Invocations Swift Build 6.4.1 makes (SWBApplePlatform/CoreDataCompiler.swift, CoreData.xcspec):
  momc --dry-run --action generate [--swift-version V] [--sdkroot SDK] [--<platform>-deployment-target T] [--module M] MODEL OUTDIR
      prints the files the generate action writes, one absolute path per line (nothing when no entity has code generation); writes nothing.
      Swift Build runs it at task construction, for every target that is not a package resource target.
  momc --action generate ... MODEL OUTDIR      writes those files (Swift Build: OUTDIR = DERIVED_FILE_DIR/CoreDataGenerated/<model>)
  momc [--sdkroot SDK] [--<platform>-deployment-target T] [--module M] MODEL RESOURCES/
      compiles MODEL.xcdatamodeld into RESOURCES/MODEL.momd (scripts/appletools/coredata.py: every .mom, VersionInfo.plist, the .omo of the current
      version) or MODEL.xcdatamodel into RESOURCES/MODEL.mom. Swift Build skips it for a package's regular target (the resource target compiles).
What the oracle (examples/coredata-codegen, apple-tools-oracle.yml mode momcgen) shows of code generation, Xcode 26.0 and 27.0:
  - per entity of the current version, in model file order: codeGenerationType="class" writes <Class>+CoreDataClass.swift and <Class>+CoreDataProperties.swift,
    "category" only the properties file, none nothing; then <Model>+CoreDataModel.swift when any file was written. <Class> is representedClassName without
    a module prefix (`.Name`, `Module.Name`); a prefixed class gets no @objc(...) line, and `Module.Name` an `import Module` in its properties file.
  - --swift-version (5, 6, none) and --module (given or not) change no byte. Xcode 27 writes `@NSManaged nonisolated public`, Xcode 26 `@NSManaged public`
    (INIX_COREDATA_XCODE=26|27, as coredata.py; the default is 26).
  - line 5 of every file is `//  Created by <full user name> on <date>.`: the Mac's user and day (the runner wrote `admin` and `30/10/2026`). It is the only
    host-dependent text: INIX_MOMC_CREATED_BY and INIX_MOMC_DATE set it, otherwise the passwd full name (or login) and the local day as dd/MM/yyyy
    (SOURCE_DATE_EPOCH is honoured). shortcut: the day format of the Mac's locale is not modelled; the oracle runner's is dd/MM/yyyy.
  - Apple's files carry the xattr com.apple.TextEncoding; this writes none (Swift Build and swiftc do not read it).
A model whose current version has no entity with code generation lists and writes nothing, as momc does, without being parsed further.
Refused with the reason (exit 1, `MODEL: error: ...`, the form CoreData.xcspec's CommandOutputParser reads): Objective-C code generation, a relationship
before an attribute in an entity, a property name that is not lower camel case ASCII, a numeric or Date attribute without usesScalarValueType, a parent entity
whose class has a module prefix, code generation for several versions without a current version, and everything coredata.py refuses.
"""
import os, pwd, sys, time
import xml.etree.ElementTree as ET
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "../../appletools")]
from common import die
import coredata

PLATFORMS = ("appletvos", "driverkit", "iphoneos", "macosx", "watchos", "xros", "iphonesimulator", "appletvsimulator", "watchsimulator", "xrsimulator")
VALUED = {"--sdkroot", "--action", "--module", "--swift-version"} | {f"--{p}-deployment-target" for p in PLATFORMS}
FLAGS = {"--dry-run", "--no-warnings", "--no-inverse-relationship-warnings", "--no-max-property-count-warnings", "--no-delete-rule-warnings", "--suppress-inverse-transient-error"}
SCALAR = {"Integer 16": "Int16", "Integer 32": "Int32", "Integer 64": "Int64", "Double": "Double", "Float": "Float", "Boolean": "Bool", "Date": "TimeInterval"}
OBJECT = {"Integer 16": "NSNumber", "Integer 32": "NSNumber", "Integer 64": "NSNumber", "Double": "NSNumber", "Float": "NSNumber", "Boolean": "NSNumber", "Date": "Date",
          "Decimal": "NSDecimalNumber", "String": "String", "Binary": "Data", "UUID": "UUID", "URI": "URL", "Transformable": "NSObject", "Undefined": "NSObject"}


def parse(argv):
    """Like common.parse_args, with `--opt=value` for every valued option (momc's usage shows --sdkroot=<path>)."""
    opts, pos, i = {}, [], 0
    while i < len(argv):
        a = argv[i]; k = a.split("=", 1)[0]
        if a.startswith("--") and "=" in a and k in VALUED: opts.setdefault(k, []).append(a.split("=", 1)[1])
        elif a in VALUED:
            if i + 1 >= len(argv): die("momc", f"missing value for {a}")
            opts.setdefault(a, []).append(argv[i + 1]); i += 1
        elif a in FLAGS: opts.setdefault(a, []).append(True)
        elif a.startswith("-") and len(a) > 1: die("momc", f"unsupported option {a} (4.INIX-608 stand-in)")
        else: pos.append(a)
        i += 1
    return opts, pos


def current_contents(src):
    """(model name, path of the contents file of the version that code generation reads)."""
    name = os.path.splitext(os.path.basename(src.rstrip("/")))[0]
    if src.rstrip("/").endswith(".xcdatamodel"): return name, os.path.join(src, "contents")
    versions = sorted(d for d in os.listdir(src) if d.endswith(".xcdatamodel"))
    cur = None
    if os.path.exists(os.path.join(src, ".xccurrentversion")):
        import plistlib
        with open(os.path.join(src, ".xccurrentversion"), "rb") as f: cur = plistlib.load(f).get("_XCCurrentVersionName")
    if cur is None and len(versions) == 1: cur = versions[0]   # Imports of the oracle: one version, no .xccurrentversion, generated
    if cur is None and not any("codeGenerationType" in open(os.path.join(src, v, "contents"), encoding="utf-8").read() for v in versions): return name, None   # no version generates anything (Older of the oracle)
    if cur is None: raise coredata.Unsupported("code generation for several model versions without a current version is not verified")
    if not cur.endswith(".xcdatamodel"): cur += ".xcdatamodel"
    if cur not in versions: raise coredata.Unsupported(f"current version {cur!r} is not one of the model versions")
    return name, os.path.join(src, cur, "contents")


def split_class(cls):
    """representedClassName -> (module prefix or None, class name, prefixed)."""
    if "." not in cls: return None, cls, False
    mod, _, name = cls.rpartition(".")
    if not name or "." in mod: raise coredata.Unsupported(f"class name {cls!r} not verified")
    return mod or None, name, True


def header(fname, who, day):
    return f"//\n//  {fname}\n//  \n//\n//  Created by {who} on {day}.\n//\n//  This file was automatically generated and should not be edited.\n//\n\n"


def plan(src, x27):
    """[(file name, text)] in the order momc lists them."""
    name, contents = current_contents(src)
    if contents is None: return []
    if not any(e.get("codeGenerationType") for e in ET.parse(contents).getroot().iter("entity")): return []   # nothing to generate: momc lists nothing, whatever the compiler would refuse (IndexB)
    coredata.parse_model(contents)   # what the compiler refuses is refused here too
    r = ET.parse(contents).getroot()
    ents = {e.get("name"): e for e in r.findall("entity")}
    if any(e.get("codeGenerationType") for e in ents.values()) and r.get("sourceLanguage", "Objective_C") != "Swift":
        raise coredata.Unsupported(f"sourceLanguage {r.get('sourceLanguage')!r}: only Swift code generation is verified")
    who = os.environ.get("INIX_MOMC_CREATED_BY") or created_by()
    day = os.environ.get("INIX_MOMC_DATE") or time.strftime("%d/%m/%Y", time.localtime(int(os.environ["SOURCE_DATE_EPOCH"])) if os.environ.get("SOURCE_DATE_EPOCH") else time.localtime())
    nm = "@NSManaged nonisolated public" if x27 else "@NSManaged public"
    out = []
    for en, e in ents.items():
        cg = e.get("codeGenerationType")
        if not cg: continue
        mod, cls, prefixed = split_class(e.get("representedClassName"))
        props, seen_rel = [], False
        for c in e:
            if c.tag not in ("attribute", "relationship"): continue
            n = c.get("name")
            if not (n[:1].islower() and n.isascii() and n.replace("_", "a").isalnum()): raise coredata.Unsupported(f"entity {en}: property name {n!r} not verified for code generation")
            if c.tag == "attribute":
                if seen_rel: raise coredata.Unsupported(f"entity {en}: attribute {n} after a relationship: the order of generated properties is not verified")
                t = c.get("attributeType"); s = c.get("usesScalarValueType")
                if t in SCALAR and s is None: raise coredata.Unsupported(f"entity {en}: attribute {n} ({t}) without usesScalarValueType: the generated type is not verified")
                swift = SCALAR[t] if s == "YES" and t in SCALAR else (c.get("customClassName") if t == "Transformable" and c.get("customClassName") else OBJECT[t]) + "?"
                props.append((n, swift, None))
            else:
                seen_rel = True
                d = split_class(ents[c.get("destinationEntity")].get("representedClassName"))[1]
                many, ordered = c.get("toMany") == "YES", c.get("ordered") == "YES"
                props.append((n, ("NSOrderedSet?" if ordered else "NSSet?") if many else d + "?", (d, ordered) if many else None))
        if cg == "class":
            parent = e.get("parentEntity")
            sup = "NSManagedObject"
            if parent:
                pm, sup, pp = split_class(ents[parent].get("representedClassName"))
                if pp: raise coredata.Unsupported(f"entity {en}: parent {parent} has a module prefixed class: not verified")
            out.append((f"{cls}+CoreDataClass.swift", header(f"{cls}+CoreDataClass.swift", who, day) + "public import Foundation\npublic import CoreData\n\n"
                        f"public typealias {cls}CoreDataClassSet = NSSet\n\n{'' if prefixed else f'@objc({cls})'}\npublic class {cls}: {sup} {{\n\n}}\n"))
        f = f"{cls}+CoreDataProperties.swift"
        t = header(f, who, day) + "public import Foundation\npublic import CoreData\n" + (f"import {mod}" if mod else "") + "\n\n"
        t += f"public typealias {cls}CoreDataPropertiesSet = NSSet\n\nextension {cls} {{\n\n    @nonobjc public class func fetchRequest() -> NSFetchRequest<{cls}> {{\n"
        t += f"        return NSFetchRequest<{cls}>(entityName: \"{en}\")\n    }}\n\n" + "".join(f"    {nm} var {n}: {s}\n" for n, s, _ in props) + "\n}\n"
        for n, _, many in props:
            if not many: continue
            d, ordered = many; R = n[0].upper() + n[1:]
            acc = []
            if ordered:
                acc += [(f"insertObject:in{R}AtIndex:", f"insertInto{R}(_ value: {d}, at idx: Int)"), (f"removeObjectFrom{R}AtIndex:", f"removeFrom{R}(at idx: Int)"),
                        (f"insert{R}:atIndexes:", f"insertInto{R}(_ values: [{d}], at indexes: NSIndexSet)"), (f"remove{R}AtIndexes:", f"removeFrom{R}(at indexes: NSIndexSet)"),
                        (f"replaceObjectIn{R}AtIndex:withObject:", f"replace{R}(at idx: Int, with value: {d})"), (f"replace{R}AtIndexes:with{R}:", f"replace{R}(at indexes: NSIndexSet, with values: [{d}])")]
            coll = "NSOrderedSet" if ordered else "NSSet"
            acc += [(f"add{R}Object:", f"addTo{R}(_ value: {d})"), (f"remove{R}Object:", f"removeFrom{R}(_ value: {d})"),
                    (f"add{R}:", f"addTo{R}(_ values: {coll})"), (f"remove{R}:", f"removeFrom{R}(_ values: {coll})")]
            t += f"\n// MARK: Generated accessors for {n}\nextension {cls} {{\n\n" + "".join(f"    @objc({sel})\n    {nm} func {sig}\n\n" for sel, sig in acc) + "}\n"
        if not e.get("parentEntity"): t += f"\nextension {cls} : Identifiable {{\n\n}}\n"   # a sub-entity inherits the conformance (Child of the oracle)
        out.append((f, t))
    if out:
        f = f"{name}+CoreDataModel.swift"
        out.append((f, header(f, who, day) + f"public import Foundation\npublic import CoreData\n\npublic typealias {name}FoundationFrameworkSet = NSSet\n"
                    f"public typealias {name}CoreDataFrameworkManagedObject = NSManagedObject\n\n\n"))
    return out


def created_by():
    try:
        p = pwd.getpwuid(os.getuid())
        return p.pw_gecos.split(",")[0] or p.pw_name
    except KeyError:
        return os.environ.get("USER") or "unknown"


def main(argv):
    o, pos = parse(argv)
    if len(pos) != 2: die("momc", "usage: momc [--action compile|generate] [--dry-run] [options] MODEL DESTINATION (4.INIX-608 stand-in)")
    src, dest = pos[0].rstrip("/") or pos[0], pos[1]
    if not src.endswith((".xcdatamodeld", ".xcdatamodel")) or not os.path.isdir(src): die(src, "not a .xcdatamodeld or .xcdatamodel directory")
    x27 = os.environ.get("INIX_COREDATA_XCODE") == "27"
    action = (o.get("--action") or ["compile"])[-1]
    module = (o.get("--module") or [None])[-1]
    try:
        if action == "generate":
            files = plan(src, x27)
            outdir = os.path.abspath(dest)
            if o.get("--dry-run"):
                sys.stdout.write("".join(os.path.join(outdir, f) + "\n" for f, _ in files)); return 0
            os.makedirs(outdir, exist_ok=True)
            for f, text in files:
                with open(os.path.join(outdir, f), "w", encoding="utf-8", newline="") as fh: fh.write(text)
            return 0
        if action != "compile": die(src, f"--action {action}: only compile and generate exist")
        if o.get("--dry-run"): die(src, "--dry-run of the compile action is not verified (4.INIX-608 stand-in)")
        base = os.path.splitext(os.path.basename(src))[0]
        if src.endswith(".xcdatamodeld"):
            coredata.compile_xcdatamodeld(src, os.path.join(dest, base + ".momd"), source_dir=os.path.abspath(src), strict_omo=True, module=module)  # a missing .omo would be a wrong output: refuse
        else:
            data, _ = coredata.compile_model(os.path.join(src, "contents"), module)
            os.makedirs(dest, exist_ok=True)
            with open(os.path.join(dest, base + ".mom"), "wb") as fh: fh.write(data)
    except coredata.Unsupported as e:
        die(src, f"{e} (4.INIX-608 momc stand-in)")
    except (OSError, ET.ParseError) as e:
        die(src, str(e))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
