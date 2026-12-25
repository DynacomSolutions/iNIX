#!/usr/bin/env python3
"""10.INIX-396: pack the watchOS and visionOS simulator probe bundles built by run.py into one deterministic zip for the apple-runtime cells.

  python3 -I scripts/watch-vision-probes/pack_sim.py --work WORK --results shared-probes-results.json --out examples/runtime-artefacts/WatchVisionProbes-sim.zip

Layout: probes/<build id>/Probe.app and probes/manifest.json (build id, probe id, platform, inventory rows). Nothing inside a bundle is changed; run.py built them
with INIX_DEPLOYMENT_TARGET=26.0 so the 26.0 simulator runtimes accept them. Standard library only.
"""
import argparse, json, os, shutil, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "runner"))
import pack_artefact  # noqa: E402

PLATFORM = {"watch-sim": "watchos", "vision-sim": "visionos"}


def main():
    ap = argparse.ArgumentParser()
    for n in ("work", "results", "out"):
        ap.add_argument("--" + n, required=True)
    a = ap.parse_args()
    items = [r for r in json.load(open(a.results)) if r["target"] in PLATFORM and r["status"] == "pass"]
    tmp = tempfile.mkdtemp(prefix="inix-396-pack-")
    try:
        root = os.path.join(tmp, "probes")
        for r in items:
            shutil.copytree(os.path.join(a.work, "out", "bundles", r["id"], "Probe.app"), os.path.join(root, r["id"], "Probe.app"))
        man = [{"id": r["id"], "probe": r["probe"], "platform": PLATFORM[r["target"]], "rows": r["rows"]} for r in sorted(items, key=lambda r: r["id"])]
        json.dump(man, open(os.path.join(root, "manifest.json"), "w"), indent=1, sort_keys=True)
        print(pack_artefact.pack(root, a.out), "files,", len(man), "bundles")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
