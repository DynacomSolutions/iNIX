#!/usr/bin/env python3 -I
"""Nested macOS code for examples/macos-lab (INIX-032): XPC service, login item and plug-in bundle, laid out by the INIX-022 assembler kinds `xpc`, `loginitem`
and `bundle` (INIX-165) through the app spec keys xpc_services, login_items and bundles. Standard library only.
"""
import os, shutil, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bundle"))
from assemble import assemble

APP_ID = "uk.co.dynacom.inix.macoslab"


def _spec(kind, name, bundle_id, exe, sdk, min_os, info):
    return {"kind": kind, "platform": "macosx", "name": name, "bundle_id": bundle_id, "min_os": min_os, "sdk": {"canonical": f"macosx{sdk}", "version": sdk}, "executable": exe, "info": info}


def nested_specs(exes, sdk="27.0", min_os=os.environ.get("INIX_DEPLOYMENT_TARGET", "26.0")):
    """exes maps xpc, loginitem and plugin to a fat executable. Returns the app spec keys holding one nested bundle each."""
    return {"xpc_services": [_spec("xpc", "LabXPCService", APP_ID + ".xpc", exes["xpc"], sdk, min_os, {"XPCService": {"ServiceType": "Application"}, "CFBundleDisplayName": "Lab XPC service"})],
            "login_items": [_spec("loginitem", "LabLoginItem", APP_ID + ".loginitem", exes["loginitem"], sdk, min_os, {"LSUIElement": True, "LSBackgroundOnly": False})],
            "bundles": [_spec("bundle", "LabPlugIn", APP_ID + ".plugin", exes["plugin"], sdk, min_os, {"NSPrincipalClass": "LabPlugIn"})]}


def build_app(spec, work, exes, where=None):
    """Assemble the app with its nested bundles in the right folders. `where` (tests only) is the destination folder of xpc, loginitem, plugin: the bundles are
    assembled on their own and copied there, to make a wrongly placed one."""
    n = nested_specs(exes, spec.get("sdk", {}).get("version", "27.0"), spec.get("min_os") or os.environ.get("INIX_DEPLOYMENT_TARGET", "26.0"))  # the nested bundles share the app's targets
    if where is None: return assemble(dict(spec, **n), work)
    app = assemble(spec, work)
    d = os.path.join(work, "nested"); shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
    for key, rel in zip(("xpc_services", "login_items", "bundles"), where):
        os.makedirs(os.path.join(app, rel), exist_ok=True)
        b = assemble(n[key][0], d)
        shutil.copytree(b, os.path.join(app, rel, os.path.basename(b)), symlinks=True)
    return app
