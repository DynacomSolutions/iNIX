"""INIX-593: the dylibs and exported symbols of an SDK, read from its .tbd stubs (TAPI v4 YAML and v5 JSON). Standard library only.

Sdk(root).lookup(install_name, target) -> Lib(present, reexports, exports) or None. Install names map to files the way the SDK lays them out
(/usr/lib/libX.dylib -> usr/lib/libX.tbd, /System/Library/Frameworks/F.framework/Versions/A/F -> .../F.framework/Versions/A/F.tbd or F.framework/F.tbd);
documents inlined in an umbrella stub (libSystem's /usr/lib/system/*) are indexed when their file is read. A target is "<platform>" as LC_BUILD_VERSION names it;
every arm64 flavour of that platform counts (a macOS stub lists arm64e-macos only, and an arm64 process binds to it).
Slice: the same answers written to JSON for the dylibs and symbols a set of apps needs, so the rules can run offline without the SDK.
"""
import json, os, re

ARCH_FAMILY = {"arm64": ("arm64", "arm64e", "arm64e.x1"), "arm64e": ("arm64e", "arm64", "arm64e.x1"), "x86_64": ("x86_64", "x86_64h"), "arm64_32": ("arm64_32",)}
SYMBOL_KEYS = ("symbols", "weak-symbols", "thread-local-symbols")
OBJC = {"objc-classes": ("_OBJC_CLASS_$_", "_OBJC_METACLASS_$_"), "objc-eh-types": ("_OBJC_EHTYPE_$_",), "objc-ivars": ("_OBJC_IVAR_$_",)}


def flow_list(s):
    """Items of a YAML flow list body (between the brackets); single-quoted items keep their content."""
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c in " ,\n\t": i += 1; continue
        if c == "'":
            j, buf = i + 1, []
            while True:
                if s[j] == "'" and s[j + 1:j + 2] == "'": buf.append("'"); j += 2; continue
                if s[j] == "'": break
                buf.append(s[j]); j += 1
            out.append("".join(buf)); i = j + 1
        elif c == '"':
            j = s.index('"', i + 1); out.append(s[i + 1:j]); i = j + 1
        else:
            j = i
            while j < len(s) and s[j] not in ",\n": j += 1
            out.append(s[i:j].strip()); i = j
    return out


def scalar(v):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"": return v[1:-1].replace("''", "'") if v[0] == "'" else v[1:-1]
    return v


def parse_v4(doc):
    """One `--- !tapi-tbd` document -> {key: scalar | list | [ {key: value} ]}. Only the shapes TAPI writes are handled."""
    out, cur_list, item = {}, None, None
    lines = doc.split("\n"); k = 0
    while k < len(lines):
        line = lines[k]; k += 1
        if not line.strip() or line.startswith(("---", "...")): continue
        ind = len(line) - len(line.lstrip(" ")); body = line.strip()
        dash = body.startswith("- ")
        if dash: body = body[2:]; ind += 2
        m = re.match(r"([A-Za-z0-9_.-]+):\s*(.*)$", body)
        if not m: continue
        key, val = m.group(1), m.group(2)
        if val.startswith("["):
            buf = val
            while "]" not in buf and k < len(lines): buf += "\n" + lines[k]; k += 1
            val = flow_list(buf[buf.index("[") + 1:buf.rindex("]")])
        elif val == "": val = None
        else: val = scalar(val)
        if ind == 0:
            if val is None: cur_list = out.setdefault(key, []); item = None
            else: out[key] = val; cur_list = None
        elif cur_list is not None:
            if dash or item is None: item = {}; cur_list.append(item)
            item[key] = val
    return out


def documents(text):
    if text.lstrip().startswith("{"):
        j = json.loads(text); return [("v5", j)] + [("v5", x) for x in j.get("libraries", [])]
    parts = re.split(r"^--- !tapi-tbd[^\n]*\n", text, flags=re.M)
    return [("v4", parse_v4(p)) for p in parts if "install-name" in p]


class Lib:
    def __init__(self, name, reexports, exports, present=True):
        self.name, self.reexports, self.exports, self.present = name, reexports, exports, present


def matches(targets, target, arch):
    fam = ARCH_FAMILY.get(arch, (arch,))
    return any("-" in t and t.split("-", 1)[1] == target and t.split("-", 1)[0] in fam for t in targets)


def lib_from(kind, d, target, arch):
    if kind == "v4":
        name = d["install-name"]; tg = d.get("targets") or []
        if not matches(tg, target, arch): return name, None
        rex, exp = [], set()
        for sec in d.get("reexported-libraries") or []:
            if matches(sec.get("targets") or [], target, arch): rex += sec.get("libraries") or []
        for key in ("exports", "reexports"):
            for sec in d.get(key) or []:
                if not matches(sec.get("targets") or [], target, arch): continue
                for s in SYMBOL_KEYS: exp.update(sec.get(s) or [])
                for s, prefixes in OBJC.items():
                    for n in sec.get(s) or []: exp.update(p + n for p in prefixes)
        return name, Lib(name, rex, exp)
    # TAPI v5 JSON: {"install_names": [{"name"}], "target_info": [{"target"}], "exported_symbols": [{"targets"?, "data"/"text": {"global": [], "objc_class": [], ...}}], "reexported_libraries": [...]}
    name = d["install_names"][0]["name"]; tg = [t["target"] for t in d.get("target_info", [])]
    if not matches(tg, target, arch): return name, None
    ok = lambda sec: "targets" not in sec or matches(sec["targets"], target, arch)
    rex = [n for sec in d.get("reexported_libraries", []) if ok(sec) for n in sec.get("names", [])]
    exp = set()
    for key in ("exported_symbols", "reexported_symbols"):
        for sec in d.get(key, []):
            if not ok(sec): continue
            for part in ("data", "text"):
                p = sec.get(part, {}); exp.update(p.get("global", [])); exp.update(p.get("weak", [])); exp.update(p.get("thread_local", []))
                for n in p.get("objc_class", []): exp.update(("_OBJC_CLASS_$_" + n, "_OBJC_METACLASS_$_" + n))
                for n in p.get("objc_eh_type", []): exp.add("_OBJC_EHTYPE_$_" + n)
                for n in p.get("objc_ivar", []): exp.add("_OBJC_IVAR_$_" + n)
    return name, Lib(name, rex, exp)


def candidates(root, name):
    p = name.lstrip("/"); base = p[:-6] if p.endswith(".dylib") else p
    out = [base + ".tbd", p + ".tbd"]
    m = re.match(r"(.*\.framework)/Versions/[^/]+/([^/]+)$", p)
    if m: out.append(f"{m.group(1)}/{m.group(2)}.tbd")
    return [os.path.join(root, x) for x in out]


class Sdk:
    def __init__(self, root):
        self.root, self.cache, self.docs, self.read, self.first = root, {}, {}, set(), {}

    def _load(self, path):
        if path in self.read: return
        self.read.add(path)
        for kind, d in documents(open(path, encoding="utf-8", errors="replace").read()):
            n = d["install-name"] if kind == "v4" else d["install_names"][0]["name"]
            self.docs.setdefault(n, (kind, d)); self.first.setdefault(path, n)

    def lookup(self, name, target, arch):
        key = (name, target, arch)
        if key in self.cache: return self.cache[key]
        doc = name if name in self.docs else None
        if doc is None:
            for c in candidates(self.root, name):
                if os.path.isfile(c):
                    self._load(c)
                    # dyld opens the path, not the install name: F.framework/F is a link to Versions/Current/F, whose stub names Versions/A/F
                    doc = name if name in self.docs else self.first.get(c)
                if doc: break
        if doc is None and name.startswith("/usr/lib/system/"):  # inlined in the libSystem umbrella stub
            c = os.path.join(self.root, "usr/lib/libSystem.B.tbd")
            if os.path.isfile(c): self._load(c)
            doc = name if name in self.docs else None
        lib = None
        if doc:
            _, lib = lib_from(*self.docs[doc], target, arch)
        self.cache[key] = lib
        return lib


class Slice:
    """An Sdk's answers kept for the queried dylibs and symbols (JSON: {"sdk": label, "libs": {"target|arch|name": null | {"reexports": [], "exports": []}}})."""
    def __init__(self, data): self.data = data

    def lookup(self, name, target, arch):
        k = f"{target}|{arch}|{name}"
        if k not in self.data["libs"]: raise KeyError(f"slice {self.data.get('sdk')} has no answer for {k}; regenerate it")
        v = self.data["libs"][k]
        return None if v is None else Lib(name, v["reexports"], set(v["exports"]))


class Recorder:
    """Wraps an Sdk and remembers every answer, filtered to the symbols the apps import."""
    def __init__(self, sdk, label, wanted):
        self.sdk, self.label, self.wanted, self.libs = sdk, label, wanted, {}

    def lookup(self, name, target, arch):
        lib = self.sdk.lookup(name, target, arch)
        self.libs[f"{target}|{arch}|{name}"] = None if lib is None else {"reexports": lib.reexports, "exports": sorted(lib.exports & self.wanted)}
        return lib

    def dump(self):
        return {"schema": "inix-593-sdk-slice-v1", "sdk": self.label, "libs": dict(sorted(self.libs.items()))}
