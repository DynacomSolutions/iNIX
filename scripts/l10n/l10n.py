#!/usr/bin/env python3
"""INIX-020: Linux stand-in for the localisation and privacy resource steps of an Xcode build (stdlib only).

  l10n.py xcstrings CATALOGUE OUTDIR [--table Localizable] [--encoding binary|UTF-8|UTF-16]
  l10n.py strings   SRC DST [--encoding ...]            parse a .strings file and rewrite it (Xcode copystrings)
  l10n.py stringsdict FILE --locale ar [--out F]        validate structure and plural categories, optionally convert
  l10n.py privacy   OUT FILE...                         validate and aggregate PrivacyInfo.xcprivacy files
  l10n.py usage     INFO.plist SRCDIR...                every used privacy-sensitive API needs its NS*UsageDescription

Every failure prints "error: ..." and exits 1. Details marked GUESS are not confirmed by Apple documentation or open source and need a
real Xcode output to confirm (see docs/research/inix-020-l10n-privacy.md; INIX-086 resolved most of them in docs/research/inix-086-xcstrings-compare.md).
"""
import argparse, json, os, plistlib, re, sys

class L10nError(Exception): pass

# ---------------------------------------------------------------- .strings
# Old-style property list text: "key" = "value"; (or the shortcut key;) with /* */ and // comments. Escapes follow swift-corelibs-foundation
# CFOldStylePList.c getSlashedChar (INIX-086): \n \t \r \a \b \f \v \" , \Uxxxx (capital U only), octal \NNN, backslash-newline is a newline,
# and any other escaped character stands for itself (\q is q, \u is u). Unquoted tokens may hold [A-Za-z0-9_$./:-].
_ESC = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v", '"': '"', "\n": "\n"}

def parse_strings(text):
    """Return a list of (key, value) pairs in file order; duplicates are kept so callers can reject them."""
    i, n, out = 0, len(text), []
    def skip():
        nonlocal i
        while i < n:
            if text[i].isspace(): i += 1
            elif text.startswith("//", i):
                j = text.find("\n", i); i = n if j < 0 else j
            elif text.startswith("/*", i):
                j = text.find("*/", i + 2)
                if j < 0: raise L10nError("unterminated /* comment")
                i = j + 2
            else: break
    def token():
        nonlocal i
        skip()
        if i >= n: raise L10nError("unexpected end of file")
        if text[i] == '"':
            i += 1; buf = []
            while True:
                if i >= n: raise L10nError("unterminated string")
                c = text[i]
                if c == '"': i += 1; return "".join(buf)
                if c == "\\":
                    i += 1; e = text[i] if i < n else ""
                    if not e: raise L10nError("unterminated string")
                    if e == "U":
                        h = text[i + 1:i + 5]
                        if not re.fullmatch(r"[0-9a-fA-F]{4}", h): raise L10nError(f"bad \\{e} escape")
                        buf.append(chr(int(h, 16))); i += 5
                    elif e in "01234567":
                        m = re.match(r"[0-7]{1,3}", text[i:]); buf.append(chr(int(m[0], 8))); i += len(m[0])
                    elif e in _ESC: buf.append(_ESC[e]); i += 1
                    else: buf.append(e); i += 1  # an unknown escape keeps the character (CFOldStylePList.c)
                else: buf.append(c); i += 1
        m = re.compile(r"[A-Za-z0-9_$./:-]+").match(text, i)
        if not m: raise L10nError(f"unexpected character {text[i]!r}")
        i = m.end(); return m[0]
    while True:
        skip()
        if i >= n: return out
        k = token(); skip()
        if i < n and text[i] == ";": i += 1; out.append((k, k)); continue  # CF shortcut form: key; means key = key;
        if i >= n or text[i] != "=": raise L10nError(f"expected '=' after key {k!r}")
        i += 1; v = token(); skip()
        if i >= n or text[i] != ";": raise L10nError(f"expected ';' after value of {k!r}")
        i += 1; out.append((k, v))

def read_text(path):
    b = open(path, "rb").read()
    if b[:8] == b"bplist00": return None
    if b[:2] in (b"\xff\xfe", b"\xfe\xff"): return b.decode("utf-16")
    return b.decode("utf-8-sig")

def load_strings(path):
    """dict for a .strings file in any encoding Xcode produces (text UTF-8/UTF-16 or binary plist)."""
    t = read_text(path)
    if t is None: return dict(plistlib.load(open(path, "rb")))
    if t.lstrip().startswith("<?xml"): return dict(plistlib.loads(t.encode("utf-8")))  # XML plist form, as Xcode wrote for macOS (INIX-086)
    try: pairs = parse_strings(t)
    except L10nError as e: raise L10nError(f"{path}: {e}")
    d = {}
    for k, v in pairs:
        if k in d: raise L10nError(f"{path}: duplicate key {k!r}")  # CF runtime: the last duplicate wins; copystrings is closed source (unverified), so this stays a lint error
        d[k] = v
    return d

def _esc(s): return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r")

def dump_strings(d, encoding="binary"):
    """Bytes for STRINGS_FILE_OUTPUT_ENCODING. Xcode's default is binary (a bplist00 dictionary), which is what iOS bundles hold."""
    if encoding == "binary": return plistlib.dumps(d, fmt=plistlib.FMT_BINARY)
    if encoding == "xml16": return dump_plist(d, encoding)  # UTF-16 XML plist, as xcstringstool output observed for macOS apps (INIX-086)
    text = "".join(f'"{_esc(k)}" = "{_esc(v)}";\n' for k, v in d.items())
    if encoding == "UTF-8": return text.encode("utf-8")
    if encoding == "UTF-16": return b"\xff\xfe" + text.encode("utf-16-le")
    raise L10nError(f"unknown encoding {encoding}")

# ---------------------------------------------------------------- .stringsdict
# Categories per CLDR (plural rules chapter). fr gained "many" in CLDR 38+; ja has only "other".
CLDR = {"en": {"one", "other"}, "fr": {"one", "many", "other"}, "ar": {"zero", "one", "two", "few", "many", "other"}, "ja": {"other"}}
PLURAL_KEYS = {"zero", "one", "two", "few", "many", "other"}
DEVICE_KEYS = {"iphone", "ipad", "ipod", "mac", "appletv", "applewatch", "applevision", "other"}
SPEC = re.compile(r"%(?:\d+\$)?[-+ 0#']*(?:\d+|\*)?(?:\.(?:\d+|\*))?(hh|h|ll|l|q|z|t|j|L)?([diuoxXfFeEgGaAcCsSp@])")
VALUE_TYPE = re.compile(r"(hh|h|ll|l|q|z|t|j|L)?[diuoxXfFeEgGaA]")
VARS = re.compile(r"%(?:\d+\$)?#@([A-Za-z_][A-Za-z0-9_]*)@")

def validate_stringsdict(d, locale=None, strict_other=True):
    """Return (errors, warnings). Structure follows Apple's 'Localizing strings that contain plurals' and the NSBundle.h width note.
    strict_other=False accepts plural dictionaries without 'other' (Xcode 26.3 emitted such substitution dictionaries, INIX-086)."""
    errs, warns = [], []
    if not isinstance(d, dict): return ["root is not a dictionary"], warns
    expected = CLDR.get(locale.split("-")[0]) if locale else None
    for key, e in d.items(): _entry(f"{key!r}", e, expected, locale, strict_other, errs, warns)
    return errs, warns

def _entry(p, e, expected, locale, strict_other, errs, warns):
    if not isinstance(e, dict): errs.append(f"{p}: entry is not a dictionary"); return
    fmt = e.get("NSStringLocalizedFormatKey")
    rules = [r for r in ("NSStringDeviceSpecificRuleType", "NSStringVariableWidthRuleType") if r in e]
    if fmt is None and not rules: errs.append(f"{p}: needs NSStringLocalizedFormatKey or a width/device rule"); return
    if fmt is not None and not isinstance(fmt, str): errs.append(f"{p}: NSStringLocalizedFormatKey is not a string"); return
    for r in rules:
        if not isinstance(e[r], dict): errs.append(f"{p}: {r} must be a dictionary"); continue
        if r == "NSStringVariableWidthRuleType" and "other" not in e[r]: errs.append(f"{p}: {r} must be a dictionary with an 'other' key")
        if r == "NSStringDeviceSpecificRuleType":  # Xcode 15.4/26.3 omit 'other' here: it becomes the plain .strings value
            bad = set(e[r]) - DEVICE_KEYS
            if bad: errs.append(f"{p}: unknown device key(s) {sorted(bad)}")
            for k, v in e[r].items():
                if isinstance(v, dict): _entry(f"{p}.{k}", v, expected, locale, strict_other, errs, warns)  # nested device plus plural
                elif not isinstance(v, str): errs.append(f"{p}.{k}: device form is neither a string nor an entry")
    used = set(VARS.findall(fmt or ""))
    for var in used:
        v = e.get(var)
        if not isinstance(v, dict): errs.append(f"{p}: variable {var!r} in format key is not defined as a dictionary"); continue
        if v.get("NSStringFormatSpecTypeKey") != "NSStringPluralRuleType": errs.append(f"{p}.{var}: NSStringFormatSpecTypeKey must be NSStringPluralRuleType"); continue
        vt = v.get("NSStringFormatValueTypeKey")
        if not isinstance(vt, str) or not VALUE_TYPE.fullmatch(vt): errs.append(f"{p}.{var}: NSStringFormatValueTypeKey {vt!r} is not a numeric format specifier")
        cats = {k for k in v if not k.startswith("NSStringFormat")}
        bad = cats - PLURAL_KEYS
        if bad: errs.append(f"{p}.{var}: invalid plural key(s) {sorted(bad)}; allowed {sorted(PLURAL_KEYS)}")
        if strict_other and "other" not in cats: errs.append(f"{p}.{var}: required plural key 'other' is missing")
        for c in cats & PLURAL_KEYS:
            if not isinstance(v[c], str): errs.append(f"{p}.{var}.{c}: plural form is not a string")
        if expected and not bad:
            if cats - expected: warns.append(f"{p}.{var}: categories {sorted(cats - expected)} never selected for {locale} (CLDR)")
            if expected - cats: warns.append(f"{p}.{var}: CLDR categories {sorted(expected - cats)} for {locale} have no form")
    for k, v in e.items():
        if isinstance(v, dict) and k not in used and k not in rules: warns.append(f"{p}: dictionary {k!r} is not referenced by the format key")

def load_plist(path):
    try:
        with open(path, "rb") as f: return plistlib.load(f)
    except Exception as e: raise L10nError(f"{path}: not a property list ({e.__class__.__name__}: {e})")

# ---------------------------------------------------------------- .xcstrings
def _unit(u, where):
    if not isinstance(u, dict) or not isinstance(u.get("stringUnit"), dict): raise L10nError(f"{where}: expected a stringUnit")
    su = u["stringUnit"]
    if not isinstance(su.get("value"), str): raise L10nError(f"{where}: stringUnit.value missing")
    return su["value"], su.get("state")

def _numeric_spec(forms, key=""):
    """Value type of a plural variable: the first numeric specifier of the catalogue key, else of the forms ('other' first), else 'd'.
    Verified: Ksign's key "%lld Days" with forms lacking any specifier compiled to lld. Which of several specifiers wins is unverified."""
    for f in [key, forms.get("other", ""), *forms.values()]:
        m = next((m for m in SPEC.finditer(f) if m[2] in "diuoxXfFeEgGaA"), None)
        if m: return (m[1] or "") + m[2]
    return "d"

def _plural(var, w, spec=None, need_other=True, key=""):
    forms = {}
    for c, u in var.items():
        if c not in PLURAL_KEYS: raise L10nError(f"{w}: invalid plural key {c!r}")
        forms[c] = _unit(u, f"{w}/{c}")[0]
        if spec: forms[c] = forms[c].replace("%arg", "%" + spec)  # verified: "%arg file" with formatSpecifier ld compiled to "%ld file"
    if need_other and "other" not in forms: raise L10nError(f"{w}: plural variation needs 'other'")
    return {"NSStringFormatSpecTypeKey": "NSStringPluralRuleType", "NSStringFormatValueTypeKey": spec or _numeric_spec(forms, key), **forms}

def _substitutions(loc, w):
    """Entry for a localisation with 'substitutions': the stringUnit is the format key, each substitution a plural variable of the same name."""
    fmt = _unit(loc, w)[0]; subs = loc["substitutions"]
    if not isinstance(subs, dict) or not subs: raise L10nError(f"{w}: substitutions must be a non-empty object")
    ent = {"NSStringLocalizedFormatKey": fmt}
    for name, sv in subs.items():
        sw = f"{w}/substitutions/{name}"
        if f"%#@{name}@" not in fmt + json.dumps(subs): raise L10nError(f"{sw}: not referenced as %#@{name}@ in the format or another substitution")  # a variable may be used inside another one's forms (verified)
        if set(sv.get("variations", {})) != {"plural"} or not isinstance(sv.get("formatSpecifier"), str): raise L10nError(f"{sw}: needs formatSpecifier and variations.plural")
        spec = sv["formatSpecifier"]
        if not VALUE_TYPE.fullmatch(spec): raise L10nError(f"{sw}: formatSpecifier {spec!r} is not numeric")
        if "argNumber" in sv: spec_arg = f"{sv['argNumber']}$" + spec  # GUESS: %arg becomes %N$spec when argNumber is set (no sample uses it)
        else: spec_arg = spec
        p = _plural(sv["variations"]["plural"], sw, spec_arg, need_other=False)  # verified: Xcode 26.3 kept substitution dictionaries without 'other'
        p["NSStringFormatValueTypeKey"] = spec
        ent[name] = p
    return ent

def _plural_entry(var, w, key): return {"NSStringLocalizedFormatKey": "%#@value@", "value": _plural(var, w, key=key)}  # verified: variable is always named "value"

def compile_xcstrings(cat):
    """{lang: {"strings": {...}, "stringsdict": {...}}}. Shapes were compared with Xcode 15.4 and 26.3 output (docs/research/inix-086-xcstrings-compare.md);
    items still marked GUESS have no ground truth."""
    if not isinstance(cat, dict) or not isinstance(cat.get("strings"), dict) or not isinstance(cat.get("sourceLanguage"), str):
        raise L10nError("catalogue needs sourceLanguage and strings")
    if cat.get("version") not in ("1.0", "1.1"): raise L10nError(f"unsupported catalogue version {cat.get('version')!r}")
    src, out = cat["sourceLanguage"], {}
    slot = lambda lang: out.setdefault(lang, {"strings": {}, "stringsdict": {}})
    for key, ent in cat["strings"].items():
        # verified: an entry without localisations emits nothing (no key = key line, no source lproj)
        if ent.get("extractionState") == "manual" and src not in ent.get("localizations", {}) and ent.get("localizations"):
            slot(src)["strings"].setdefault(key, key)  # verified (Xcode 27.0 beta): a manual entry with only other languages still gets key = key in the source language
        for lang, loc in ent.get("localizations", {}).items():
            w = f"{key}/{lang}"; s = slot(lang)
            var = loc.get("variations")
            if "substitutions" in loc:
                if var is not None: raise L10nError(f"{w}: substitutions combined with variations are not implemented")
                s["stringsdict"][key] = _substitutions(loc, w)
            elif var is None:
                v, st = _unit(loc, w)
                if st == "new" and lang == src and ent.get("extractionState") != "manual": continue  # verified (26.3, 27.0 beta): source-language 'new' units are not emitted, unless the entry is manual (Ksign)
                if st in ("new", None) and not v: continue  # GUESS: empty untranslated placeholders are dropped (non-empty 'new' is kept, verified in 15.4)
                s["strings"][key] = v
            elif set(var) == {"plural"}: s["stringsdict"][key] = _plural_entry(var["plural"], w, key)
            elif set(var) == {"device"}:
                dev = {}
                for k, u in var["device"].items():
                    if k not in DEVICE_KEYS: raise L10nError(f"{w}: invalid device key {k!r}")
                    uv = u.get("variations")
                    if uv is None: val = _unit(u, f"{w}/{k}")[0]
                    elif set(uv) == {"plural"}: val = _plural_entry(uv["plural"], f"{w}/{k}", key)  # verified: nested device plus plural
                    else: raise L10nError(f"{w}/{k}: unsupported nested variation kinds {sorted(uv)}")
                    dev[k] = val
                if "other" not in dev: raise L10nError(f"{w}: device variation needs 'other'")
                other = dev.pop("other")  # verified: 'other' leaves the rule and becomes the plain .strings value
                if isinstance(other, str): s["strings"][key] = other
                else: dev["other"] = other  # GUESS: a plural 'other' cannot be a .strings value, so it stays in the rule
                if dev: s["stringsdict"][key] = {"NSStringDeviceSpecificRuleType": dev}
            else: raise L10nError(f"{w}: unsupported variation kinds {sorted(var)}")
    return out

def write_catalogue(cat_path, outdir, table="Localizable", encoding="binary"):
    res = compile_xcstrings(json.load(open(cat_path, encoding="utf-8")))
    written = []
    for lang, parts in res.items():
        d = os.path.join(outdir, f"{lang}.lproj")
        for ext, kind in (("strings", "strings"), ("stringsdict", "stringsdict")):
            if not parts[kind]: continue
            os.makedirs(d, exist_ok=True)
            if kind == "stringsdict":
                errs, _ = validate_stringsdict(parts[kind], lang, strict_other=False)
                if errs: raise L10nError(f"{lang}: generated stringsdict invalid: {errs}")
            data = dump_strings(parts[kind], encoding) if kind == "strings" else dump_plist(parts[kind], encoding)
            open(f"{d}/{table}.{ext}", "wb").write(data); written.append(f"{d}/{table}.{ext}")
    return written

def dump_plist(d, encoding="binary"):
    """Keys are sorted at every level (verified byte for byte in 5 Xcode-built apps). Binary matched plistlib's bplist00 writer exactly (iOS 26.2 and 27.0 beta);
    "xml16" is what Xcode 15.4 and 26.3 wrote for macOS apps. A binary .stringsdict is still unverified."""
    if encoding == "xml16": return b"\xff\xfe" + plistlib.dumps(d, fmt=plistlib.FMT_XML).decode("utf-8").encode("utf-16-le")
    return plistlib.dumps(d, fmt=plistlib.FMT_BINARY if encoding == "binary" else plistlib.FMT_XML)

# ---------------------------------------------------------------- PrivacyInfo.xcprivacy
API_REASONS = {  # Apple, "Describing use of required reason API"
    "NSPrivacyAccessedAPICategoryFileTimestamp": {"DDA9.1", "C617.1", "3B52.1", "0A2A.1"},
    "NSPrivacyAccessedAPICategorySystemBootTime": {"35F9.1", "8FFB.1", "3D61.1"},
    "NSPrivacyAccessedAPICategoryDiskSpace": {"E174.1", "85F4.1", "7D9E.1", "B728.1"},
    "NSPrivacyAccessedAPICategoryActiveKeyboards": {"3EC4.1", "54BF.1"},
    "NSPrivacyAccessedAPICategoryUserDefaults": {"CA92.1", "1C8F.1", "C56D.7", "AC6B.1"}}
DATA_TYPES = {"NSPrivacyCollectedDataType" + x for x in (
    "Name EmailAddress PhoneNumber PhysicalAddress OtherUserContactInfo Health Fitness PaymentInfo CreditInfo OtherFinancialInfo PreciseLocation "
    "CoarseLocation SensitiveInfo Contacts EmailsOrTextMessages PhotosorVideos AudioData GameplayContent CustomerSupport OtherUserContent "
    "BrowsingHistory SearchHistory UserID DeviceID PurchaseHistory ProductInteraction AdvertisingData OtherUsageData CrashData PerformanceData "
    "OtherDiagnosticData EnvironmentScanning Hands Head OtherDataTypes").split()}
PURPOSES = {"NSPrivacyCollectedDataTypePurpose" + x for x in "ThirdPartyAdvertising DeveloperAdvertising Analytics ProductPersonalization AppFunctionality Other".split()}
TOP = {"NSPrivacyTracking", "NSPrivacyTrackingDomains", "NSPrivacyCollectedDataTypes", "NSPrivacyAccessedAPITypes"}
HOST = re.compile(r"^(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,}$")

def validate_privacy(d):
    errs, warns = [], []
    if not isinstance(d, dict): return ["root is not a dictionary"], warns
    for k in set(d) - TOP: errs.append(f"unknown top-level key {k}")
    tr = d.get("NSPrivacyTracking", False)
    if not isinstance(tr, bool): errs.append("NSPrivacyTracking must be a boolean")
    doms = d.get("NSPrivacyTrackingDomains", [])
    if not isinstance(doms, list) or not all(isinstance(x, str) for x in doms): errs.append("NSPrivacyTrackingDomains must be an array of strings")
    else:
        for x in doms:
            if not HOST.match(x): errs.append(f"tracking domain {x!r} is not a bare host name")
        if tr is True and not doms: warns.append("NSPrivacyTracking is true but no tracking domains are listed")  # GUESS: Apple only recommends it
        if doms and tr is not True: warns.append("tracking domains listed while NSPrivacyTracking is not true")
    seen = set()
    apis = d.get("NSPrivacyAccessedAPITypes", [])
    if not isinstance(apis, list): errs.append("NSPrivacyAccessedAPITypes must be an array"); apis = []
    for i, a in enumerate(apis):
        if not isinstance(a, dict) or not isinstance(a.get("NSPrivacyAccessedAPIType"), str): errs.append(f"API entry {i}: needs NSPrivacyAccessedAPIType"); continue
        c = a["NSPrivacyAccessedAPIType"]
        if c not in API_REASONS: errs.append(f"API entry {i}: unknown category {c}"); continue
        r = a.get("NSPrivacyAccessedAPITypeReasons")
        if not isinstance(r, list) or not r or not all(isinstance(x, str) for x in r): errs.append(f"{c}: NSPrivacyAccessedAPITypeReasons must be a non-empty array of strings"); continue
        for x in set(r) - API_REASONS[c]: errs.append(f"{c}: reason {x} is not valid for this category")
        if c in seen: warns.append(f"{c} listed twice in one file")
        seen.add(c)
    cts = d.get("NSPrivacyCollectedDataTypes", [])
    if not isinstance(cts, list): errs.append("NSPrivacyCollectedDataTypes must be an array"); cts = []
    for i, t in enumerate(cts):
        if not isinstance(t, dict): errs.append(f"data type {i}: not a dictionary"); continue
        n = t.get("NSPrivacyCollectedDataType")
        if n not in DATA_TYPES: errs.append(f"data type {i}: unknown type {n!r}")
        for b in ("NSPrivacyCollectedDataTypeLinked", "NSPrivacyCollectedDataTypeTracking"):
            if not isinstance(t.get(b), bool): errs.append(f"data type {n}: {b} must be a boolean")
        p = t.get("NSPrivacyCollectedDataTypePurposes")
        if not isinstance(p, list) or not p: errs.append(f"data type {n}: purposes must be a non-empty array")
        else:
            for x in p:
                if x not in PURPOSES: errs.append(f"data type {n}: unknown purpose {x!r}")
    return errs, warns

def aggregate_privacy(dicts):
    """Union, as Xcode's 'Generate Privacy Report' presents: tracking is true if any file says so; domains, API reasons and purposes are unioned
    by key; a data type is linked/tracking if any file says so. The merged file is a report, not something Xcode ships in the bundle."""
    tr, doms, apis, cts = False, set(), {}, {}
    for d in dicts:
        tr |= bool(d.get("NSPrivacyTracking", False)); doms |= set(d.get("NSPrivacyTrackingDomains", []))
        for a in d.get("NSPrivacyAccessedAPITypes", []): apis.setdefault(a["NSPrivacyAccessedAPIType"], set()).update(a["NSPrivacyAccessedAPITypeReasons"])
        for t in d.get("NSPrivacyCollectedDataTypes", []):
            m = cts.setdefault(t["NSPrivacyCollectedDataType"], {"l": False, "t": False, "p": set()})
            m["l"] |= t["NSPrivacyCollectedDataTypeLinked"]; m["t"] |= t["NSPrivacyCollectedDataTypeTracking"]; m["p"].update(t["NSPrivacyCollectedDataTypePurposes"])
    return {"NSPrivacyTracking": tr, "NSPrivacyTrackingDomains": sorted(doms),
            "NSPrivacyCollectedDataTypes": [{"NSPrivacyCollectedDataType": k, "NSPrivacyCollectedDataTypeLinked": m["l"], "NSPrivacyCollectedDataTypeTracking": m["t"],
                                             "NSPrivacyCollectedDataTypePurposes": sorted(m["p"])} for k, m in sorted(cts.items())],
            "NSPrivacyAccessedAPITypes": [{"NSPrivacyAccessedAPIType": k, "NSPrivacyAccessedAPITypeReasons": sorted(r)} for k, r in sorted(apis.items())]}

def load_privacy(path):
    d = load_plist(path); errs, warns = validate_privacy(d)
    if errs: raise L10nError(f"{path}: " + "; ".join(errs))
    return d, warns

# ---------------------------------------------------------------- usage descriptions
USAGE_APIS = [  # (source regex, any-of Info.plist keys). Subset of Apple's 'Requesting access to protected resources'.
    (r"\bAVCaptureDevice\b|\bAVCaptureSession\b", ["NSCameraUsageDescription"]),
    (r"\bCLLocationManager\b", ["NSLocationWhenInUseUsageDescription", "NSLocationAlwaysAndWhenInUseUsageDescription"]),
    (r"\bCBCentralManager\b|\bCBPeripheralManager\b", ["NSBluetoothAlwaysUsageDescription"]),
    (r"\bCMMotionManager\b", ["NSMotionUsageDescription"]),
    (r"\bPHPhotoLibrary\b|\bPHPickerViewController\b", ["NSPhotoLibraryUsageDescription"]),
    (r"\bCNContactStore\b", ["NSContactsUsageDescription"]),
    (r"\bLAContext\b", ["NSFaceIDUsageDescription"]),
    (r"\bAVAudioRecorder\b|\brequestRecordPermission\b", ["NSMicrophoneUsageDescription"])]

def used_apis(srcdirs):
    found = {}
    for sd in srcdirs:
        for r, _, fs in os.walk(sd):
            for f in fs:
                if f.endswith((".swift", ".m", ".mm", ".h")):
                    with open(os.path.join(r, f), encoding="utf-8", errors="replace") as fh: t = fh.read()
                    for rx, keys in USAGE_APIS:
                        m = re.search(rx, t)
                        if m: found.setdefault(m[0], keys)
    return found

def check_usage(info, srcdirs):
    errs = []
    for api, keys in sorted(used_apis(srcdirs).items()):
        if not any(isinstance(info.get(k), str) and info[k].strip() for k in keys): errs.append(f"{api} is used but Info.plist has none of {keys} (non-empty)")
    return errs

# ---------------------------------------------------------------- CLI
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); sub = ap.add_subparsers(dest="cmd", required=True)
    enc = lambda p: p.add_argument("--encoding", default="binary", choices=["binary", "xml16", "UTF-8", "UTF-16"], help="STRINGS_FILE_OUTPUT_ENCODING (Xcode default binary); xml16 is the UTF-16 XML plist seen in macOS builds")
    p = sub.add_parser("xcstrings"); p.add_argument("catalogue"); p.add_argument("outdir"); p.add_argument("--table", default="Localizable"); enc(p)
    p = sub.add_parser("strings"); p.add_argument("src"); p.add_argument("dst"); enc(p)
    p = sub.add_parser("stringsdict"); p.add_argument("file"); p.add_argument("--locale"); p.add_argument("--out", help="also write the converted file"); enc(p)
    p = sub.add_parser("privacy"); p.add_argument("out"); p.add_argument("files", nargs="+")
    p = sub.add_parser("usage"); p.add_argument("info"); p.add_argument("srcdirs", nargs="+")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "xcstrings":
            for w in write_catalogue(a.catalogue, a.outdir, a.table, a.encoding): print("wrote", w)
        elif a.cmd == "strings": open(a.dst, "wb").write(dump_strings(load_strings(a.src), a.encoding))
        elif a.cmd == "stringsdict":
            errs, warns = validate_stringsdict(load_plist(a.file), a.locale)
            for w in warns: print("warning:", w)
            if errs: raise L10nError("; ".join(errs))
            if a.out: open(a.out, "wb").write(dump_plist(load_plist(a.file), a.encoding))
            print("stringsdict ok")
        elif a.cmd == "privacy":
            ds = []
            for f in a.files:
                d, w = load_privacy(f); ds.append(d)
                for x in w: print(f"warning: {f}: {x}")
            open(a.out, "wb").write(plistlib.dumps(aggregate_privacy(ds))); print("wrote", a.out)
        else:
            errs = check_usage(load_plist(a.info), a.srcdirs)
            if errs: raise L10nError("; ".join(errs))
            print("usage descriptions ok")
    except (L10nError, OSError, json.JSONDecodeError) as e:
        print(f"error: {e}", file=sys.stderr); return 1
    return 0

if __name__ == "__main__": sys.exit(main())
