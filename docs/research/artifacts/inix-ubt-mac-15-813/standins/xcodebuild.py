"""15.813 xcodebuild stand-in. Builds the run-only .app project that UBT generates (ApplePostBuildSync).
It reads the real .xcworkspace / .xcodeproj / .xcconfig files and does what Xcode does for that project:
  1. resolve build settings (project, target, xcconfig chain, command-line overrides),
  2. run the build phases in order: Resources copy, shell scripts (skips runOnlyForDeploymentPostprocessing on build),
  3. write Contents/Info.plist and PkgInfo,
  4. ad-hoc code sign with rcodesign (entitlements from CODE_SIGN_ENTITLEMENTS).
Deviation from Apple: asset catalogues are copied, not compiled (no actool).
"""
import os, re, sys, shutil, subprocess, plistlib, glob

RCODESIGN = os.environ.get("RCODESIGN", "<data-dir>/roots/inix-866-home/xcode-inputs/downloads/rcodesign-0.29.0/rcodesign")

# ---- OpenStep plist parser (pbxproj) ----
def parse_openstep(s):
    pos = [0]
    n = len(s)
    def skip():
        while pos[0] < n:
            c = s[pos[0]]
            if c in " \t\r\n": pos[0] += 1
            elif s.startswith("//", pos[0]):
                e = s.find("\n", pos[0]); pos[0] = n if e < 0 else e
            elif s.startswith("/*", pos[0]):
                e = s.find("*/", pos[0]); pos[0] = n if e < 0 else e + 2
            else: break
    def string():
        skip()
        if s[pos[0]] == '"':
            pos[0] += 1; out = []
            while s[pos[0]] != '"':
                c = s[pos[0]]
                if c == "\\":
                    pos[0] += 1; d = s[pos[0]]
                    out.append({"n": "\n", "t": "\t", "r": "\r"}.get(d, d))
                else: out.append(c)
                pos[0] += 1
            pos[0] += 1; return "".join(out)
        m = re.compile(r"[A-Za-z0-9_$./:\-+@*]+").match(s, pos[0])
        pos[0] = m.end(); return m.group(0)
    def value():
        skip(); c = s[pos[0]]
        if c == "{":
            pos[0] += 1; d = {}
            while True:
                skip()
                if s[pos[0]] == "}": pos[0] += 1; return d
                k = string(); skip(); assert s[pos[0]] == "="; pos[0] += 1
                d[k] = value(); skip()
                if s[pos[0]] == ";": pos[0] += 1
        if c == "(":
            pos[0] += 1; a = []
            while True:
                skip()
                if s[pos[0]] == ")": pos[0] += 1; return a
                a.append(value()); skip()
                if s[pos[0]] == ",": pos[0] += 1
        return string()
    return value()

# ---- build settings ----
def read_xcconfig(path, out, seen=None):
    seen = seen or set()
    if path in seen or not os.path.isfile(path): return
    seen.add(path)
    for line in open(path, encoding="utf-8"):
        line = line.split("//")[0].strip() if not line.strip().startswith("#include") else line.strip()
        if not line: continue
        m = re.match(r'#include(\?)?\s+"(.*)"', line)
        if m:
            p = m.group(2)
            if not os.path.isabs(p): p = os.path.join(os.path.dirname(path), p)
            read_xcconfig(p, out, seen); continue
        m = re.match(r"([A-Za-z0-9_\[\]=*\-]+?)\s*=\s*(.*)$", line)
        if m: out[m.group(1)] = m.group(2).strip()

def expand(v, env, depth=0):
    if depth > 20 or "$" not in v: return v
    def repl(m):
        name = expand(m.group(1), env, depth + 1)
        return expand(env.get(name, ""), env, depth + 1)
    prev = None
    # innermost $(NAME) first, so $(PRODUCT_NAME_$(ACTION)) works
    while prev != v and "$(" in v:
        prev = v
        v = re.sub(r"\$\(([A-Za-z0-9_]*)\)|\$\{([A-Za-z0-9_]*)\}", lambda m: expand(env.get(m.group(1) or m.group(2), ""), env, depth + 1), v)
    return v

def main(argv):
    a = list(argv)
    if a and a[0] in ("-version", "--version"):
        print("Xcode 27.1\nBuild version 27A9275"); return 0
    if a and a[0] == "-showsdks":
        print("macOS SDKs:\n\tmacOS 27.0\t-sdk macosx27.0"); return 0
    action, ws, scheme, config, overrides, extra = "build", None, None, "Development", {}, []
    i = 0
    while i < len(a):
        x = a[i]
        if x == "-workspace": ws = a[i+1]; i += 2
        elif x == "-scheme": scheme = a[i+1]; i += 2
        elif x == "-configuration": config = a[i+1]; i += 2
        elif x == "-destination": i += 2
        elif x in ("-allowProvisioningUpdates", "-hideShellScriptEnvironment"): i += 1
        elif "=" in x and not x.startswith("-"): k, v = x.split("=", 1); overrides[k] = v; i += 1
        elif x in ("build", "archive", "clean", "install"): action = x; i += 1
        else: extra.append(x); i += 1
    if not ws or not scheme:
        print("xcodebuild: error: missing -workspace or -scheme", file=sys.stderr); return 64
    wsdata = open(os.path.join(ws, "contents.xcworkspacedata")).read()
    projs = [m for m in re.findall(r'location = "group:([^"]+\.xcodeproj)"', wsdata)]
    proj = None
    for p in projs:
        cand = os.path.normpath(os.path.join(os.path.dirname(ws), p))
        if os.path.isfile(os.path.join(cand, "project.pbxproj")): proj = cand
    if not proj:
        print("xcodebuild: error: no project in workspace " + ws, file=sys.stderr); return 65
    srcroot = os.path.dirname(proj)
    objs = parse_openstep(open(os.path.join(proj, "project.pbxproj"), encoding="utf-8").read())["objects"]
    target = next((o for o in objs.values() if o.get("isa") == "PBXNativeTarget" and o.get("name") == scheme), None)
    if not target:
        print("xcodebuild: error: scheme %s not found" % scheme, file=sys.stderr); return 65
    # settings: project config, then target config (xcconfig base first), then overrides
    S = {"SRCROOT": srcroot, "PROJECT_DIR": srcroot, "ACTION": action, "CONFIGURATION": config, "SDKROOT": "macosx",
         "SDK_NAME": "macosx27.0", "PLATFORM_NAME": "macosx", "NATIVE_ARCH": "arm64", "arch": "arm64", "CURRENT_ARCH": "arm64", "ARCHS": "arm64"}
    def apply_cfg(listid):
        cl = objs[listid.split()[0]]
        for cid in cl["buildConfigurations"]:
            c = objs[cid.split()[0]]
            if c.get("name") != config: continue
            if "baseConfigurationReference" in c:
                ref = objs[c["baseConfigurationReference"].split()[0]]
                p = ref["path"]
                if not os.path.isabs(p): p = os.path.join(srcroot, p)
                read_xcconfig(p, S)
            for k, v in c.get("buildSettings", {}).items():
                S[re.sub(r"\[.*\]", "", k)] = v
    proj_obj = next(o for o in objs.values() if o.get("isa") == "PBXProject")
    apply_cfg(proj_obj["buildConfigurationList"]); apply_cfg(target["buildConfigurationList"])
    S.update(overrides)
    S["TARGET_NAME"] = scheme
    def get(k, d=""): return expand(S.get(k, d), S)
    S.setdefault("PRODUCT_NAME", scheme)
    S["PRODUCT_NAME"] = get("PRODUCT_NAME") or scheme
    S.setdefault("SYMROOT", os.path.join(srcroot, "build"))
    S["BUILD_DIR"] = get("SYMROOT")
    S.setdefault("CONFIGURATION_BUILD_DIR", "$(BUILD_DIR)/$(CONFIGURATION)$(EFFECTIVE_PLATFORM_NAME)")
    S["FULL_PRODUCT_NAME"] = get("PRODUCT_NAME") + ".app"
    S["WRAPPER_NAME"] = S["FULL_PRODUCT_NAME"]
    S["CONTENTS_FOLDER_PATH"] = S["FULL_PRODUCT_NAME"] + "/Contents"
    S["EXECUTABLE_NAME"] = get("PRODUCT_NAME")
    S["EXECUTABLE_FOLDER_PATH"] = S["CONTENTS_FOLDER_PATH"] + "/MacOS"
    S["EXECUTABLE_PATH"] = S["EXECUTABLE_FOLDER_PATH"] + "/" + S["EXECUTABLE_NAME"]
    S["UNLOCALIZED_RESOURCES_FOLDER_PATH"] = S["CONTENTS_FOLDER_PATH"] + "/Resources"
    S["DWARF_DSYM_FOLDER_PATH"] = "$(CONFIGURATION_BUILD_DIR)"
    S["DWARF_DSYM_FILE_NAME"] = S["FULL_PRODUCT_NAME"] + ".dSYM"
    env = {k: get(k) for k in S}
    cbd = env["CONFIGURATION_BUILD_DIR"]
    app = os.path.join(cbd, env["FULL_PRODUCT_NAME"]); contents = os.path.join(cbd, env["CONTENTS_FOLDER_PATH"])
    res = os.path.join(cbd, env["UNLOCALIZED_RESOURCES_FOLDER_PATH"])
    print("Build settings from command line:" + "".join("\n    %s = %s" % kv for kv in overrides.items()))
    print("\n=== BUILD TARGET %s OF PROJECT %s WITH CONFIGURATION %s ===\n" % (scheme, os.path.basename(proj)[:-10], config))
    os.makedirs(res, exist_ok=True)
    # phases
    for pid in target["buildPhases"]:
        ph = objs[pid.split()[0]]; isa = ph["isa"]; name = ph.get("name", isa)
        if isa == "PBXResourcesBuildPhase":
            print("CopyResources %s" % res)
            for fid in ph["files"]:
                ref = objs[objs[fid.split()[0]]["fileRef"]]
                p = expand(ref["path"], env)
                if not os.path.isabs(p): p = os.path.join(srcroot, p)
                dst = os.path.join(res, os.path.basename(p))
                if not os.path.exists(p):
                    print("warning: missing resource " + p); continue
                if os.path.isdir(p):
                    shutil.copytree(p, dst, dirs_exist_ok=True, symlinks=True)
                else: shutil.copy2(p, dst)
        elif isa == "PBXShellScriptBuildPhase":
            if str(ph.get("runOnlyForDeploymentPostprocessing", "0")) == "1" and action not in ("install", "archive"):
                print("PhaseScriptExecution %s (skipped: runOnlyForDeploymentPostprocessing)" % name); continue
            print("PhaseScriptExecution %s" % name)
            e = dict(os.environ); e.update(env)
            sh = ph.get("shellPath", "/bin/sh")
            if os.path.basename(sh) == "sh": sh = shutil.which("bash") or sh   # Apple sh is bash in sh mode
            r = subprocess.run([sh, "-c", ph["shellScript"]], env=e, cwd=srcroot)
            if r.returncode != 0:
                print("error: script phase %s failed rc=%d" % (name, r.returncode), file=sys.stderr)
                print("** BUILD FAILED **"); return 65
    # Info.plist and PkgInfo
    info = {}
    tp = env.get("INFOPLIST_FILE")
    if tp:
        tp = tp if os.path.isabs(tp) else os.path.join(srcroot, tp)
        if os.path.isfile(tp):
            with open(tp, "rb") as f: info = plistlib.load(f)
    if env.get("GENERATE_INFOPLIST_FILE") == "YES":
        gen = {"CFBundleDevelopmentRegion": "en", "CFBundleExecutable": env["EXECUTABLE_NAME"], "CFBundleIdentifier": env.get("PRODUCT_BUNDLE_IDENTIFIER", ""),
               "CFBundleInfoDictionaryVersion": "6.0", "CFBundleName": env["PRODUCT_NAME"], "CFBundlePackageType": "APPL",
               "CFBundleShortVersionString": env.get("MARKETING_VERSION", "1.0"), "CFBundleVersion": env.get("CURRENT_PROJECT_VERSION", "1"),
               "CFBundleSupportedPlatforms": ["MacOSX"], "LSMinimumSystemVersion": env.get("MACOSX_DEPLOYMENT_TARGET", "14.0")}
        for k, v in env.items():
            if k.startswith("INFOPLIST_KEY_") and v: gen[k[14:]] = v
        for k, v in gen.items(): info.setdefault(k, v)
    print("ProcessInfoPlistFile %s" % os.path.join(contents, "Info.plist"))
    with open(os.path.join(contents, "Info.plist"), "wb") as f: plistlib.dump(info, f)
    with open(os.path.join(contents, "PkgInfo"), "w") as f: f.write("APPL????")
    # code signing (ad hoc, like "Sign to Run Locally")
    if not os.path.isfile(os.path.join(cbd, env["EXECUTABLE_PATH"])):
        print("error: executable missing: " + os.path.join(cbd, env["EXECUTABLE_PATH"]), file=sys.stderr); print("** BUILD FAILED **"); return 65
    cmd = [RCODESIGN, "sign"]
    ent = env.get("CODE_SIGN_ENTITLEMENTS")
    if ent:
        ent = ent if os.path.isabs(ent) else os.path.join(srcroot, ent)
        if os.path.isfile(ent): cmd += ["--entitlements-xml-file", ent]
    cmd.append(app)
    print("CodeSign %s (ad hoc)" % app)
    r = subprocess.run(cmd)
    if r.returncode != 0:
        print("error: code signing failed", file=sys.stderr); print("** BUILD FAILED **"); return 65
    print("\n** BUILD SUCCEEDED **")
    return 0

sys.exit(main(sys.argv[1:]))
