"""Shared loaders for the 5.INIX-024 scripts: the probe resources as the bundle would carry them (stdlib only)."""
import json, os, plistlib

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EX = os.path.join(REPO, "examples", "persist-net")
APIS = ("urlsession", "network", "filemanager", "sqlite", "coredata", "swiftdata", "keychain", "cryptokit")


def probe_source(api):
    return os.path.join(EX, "probes", api + ".swift")


def info_extra():
    """Info-extra.json with $(AppIdentifierPrefix) replaced as Xcode does: the signing team and a dot (11.INIX-602, INIX_SIGN_TEAM), or the placeholder team of an ad hoc build."""
    d = json.load(open(os.path.join(EX, "resources", "Info-extra.json")))
    d["AppIdentifierPrefix"] = (os.environ.get("INIX_SIGN_TEAM") or "TEAMID0000") + "."
    return d


def entitlements(platform, api=None):
    """The probe entitlements of a platform. With `api`, only the ones its sources need (check.requirements) plus the macOS App Sandbox, as Xcode signs a
    target with only its own capabilities (11.INIX-602): every probe used to carry keychain-access-groups, which macOS AMFI kills without a provisioning
    profile ("No matching profile found", SIGKILL) even in probes that never touch the keychain."""
    e = json.load(open(os.path.join(EX, "resources", "probe.entitlements.json")))
    ents = {**e["common"], **(e["macos"] if platform == "macos" else {})}
    if api is None: return ents
    import importlib.util  # by path: another check.py (scripts/signing, scripts/bundle) may come first on sys.path
    spec = importlib.util.spec_from_file_location("persist_net_check", os.path.join(os.path.dirname(os.path.abspath(__file__)), "check.py")); check = importlib.util.module_from_spec(spec); spec.loader.exec_module(check)
    text = "".join(open(f).read() for f in (probe_source(api), probe_source("Main")))
    need = {key for kind, key, _ in check.requirements(text, platform) if kind == "ent"} | ({"com.apple.security.app-sandbox"} if platform == "macos" else set())
    return {k: v for k, v in ents.items() if k in need}


def privacy():
    return plistlib.load(open(os.path.join(EX, "resources", "PrivacyInfo.xcprivacy"), "rb"))
