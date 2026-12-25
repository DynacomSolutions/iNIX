"""Assemble one media/hardware probe bundle with scripts/bundle/assemble.py (shared by run.py and selftest.py)."""
import os, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "scripts", "bundle"))
import assemble  # noqa: E402
from assert_probe import PLAT  # noqa: E402

ORACLE = os.path.join(REPO, "docs/research/artifacts/inix-021/oracle")


def info_for(api, platform, usage=True):
    """Usage strings, background modes and device capabilities for one API on one platform (iOS-family keys only where they exist)."""
    info = dict(api["usage"]) if usage else {}
    if platform in ("ios", "iossimulator"):
        if api["background_modes"]: info["UIBackgroundModes"] = list(api["background_modes"])
    if platform != "macos": info["UIRequiredDeviceCapabilities"] = ["arm64"] + (api["device_caps"] if platform != "tvos" else [])
    return info


def build(api, platform, exe, out, resources):
    """resources: {name: path} for the files in api["resources"] that ship on this platform. Returns the .app path."""
    stage = os.path.join(out, "_stage")  # the assembler keeps basenames, so stage each resource under its bundle name
    for n, p in resources.items():
        if platform in api["resources"].get(n, []):
            shutil.copytree(p, os.path.join(stage, n)) if os.path.isdir(p) else (os.makedirs(stage, exist_ok=True), shutil.copy(p, os.path.join(stage, n)))
    spec = {"kind": "app", "platform": PLAT[platform], "name": api["name"], "bundle_id": f"uk.co.dynacom.inix.mhw.{api['id']}", "executable": exe,
            "min_os": "14.0" if platform == "macos" else "17.0", "sdk": {"canonical": PLAT[platform] + "27.0", "version": "27.0"}, "info": info_for(api, platform),
            "resources": [os.path.join(stage, n) for n in api["resources"] if platform in api["resources"][n]]}
    app = assemble.assemble(spec, out)
    shutil.rmtree(stage, ignore_errors=True)
    return app
