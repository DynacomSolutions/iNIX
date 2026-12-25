#!/usr/bin/env python3
"""Build an evidence-v1 record (schemas/evidence-v1.schema.json) for INIX-006 from sdkextract.py provenance files.

  python3 -I make_evidence.py --cltools W/cltools --negative W/cltools-negative --selftest W/selftest \
      [--xip W/xip] --repo REPO --out evidence.json [--schema schemas/evidence-v1.schema.json]
Paths in the record are relative to the work directory root, never absolute.
"""
import argparse, hashlib, json, os, platform, subprocess, sys

def sha(p):
    h = hashlib.sha256(); h.update(open(p, "rb").read()); return h.hexdigest()
def utc(s): return s.replace(" ", "T").split(".")[0] + "Z" if "T" not in s else s
def tool(name, ver_argv):
    p = subprocess.run(ver_argv, capture_output=True, text=True); path = subprocess.run(["which", name], capture_output=True, text=True).stdout.strip()
    return {"name": name, "version": (p.stdout or p.stderr).splitlines()[0].strip(), "sha256": sha(os.path.realpath(path))}

def main():
    a = argparse.ArgumentParser()
    for n in ("cltools", "negative", "selftest", "repo", "out"): a.add_argument("--" + n, required=True)
    a.add_argument("--xip"); a.add_argument("--schema"); a = a.parse_args()
    P = lambda d, f="provenance.json": json.load(open(f"{d}/{f}"))
    c, neg, st = P(a.cltools), P(a.negative, "provenance.partial.json"), P(a.selftest)
    root = os.path.commonpath([a.cltools, a.negative, a.selftest])
    rel = lambda p: os.path.relpath(p, root)
    scrub = lambda x: dict(x, argv=[v.replace(root, "$WORK") for v in x["argv"]])
    cmds = [scrub(dict(x, id="cltools-" + x["id"])) for x in c["commands"]] + [scrub(dict(x, id="neg-" + x["id"])) for x in neg["commands"]] \
         + [scrub(dict(x, id="selftest-" + x["id"])) for x in st["commands"]]
    outs = [{"id": "o-cltools-provenance", "path": rel(a.cltools) + "/provenance.json", "sha256": sha(a.cltools + "/provenance.json")},
            {"id": "o-selftest-provenance", "path": rel(a.selftest) + "/provenance.json", "sha256": sha(a.selftest + "/provenance.json")}]
    inputs = [{"id": "macos-sdk-27.0", "kind": "sdk", "sha256": c["sdks"][0]["tree_sha256"], "produced_on": "linux-x86_64",
               "provenance": {"origin": f"{c['source_url']} (Apple software update catalogue product {c['catalogue_product']}, published {c['published']} UTC); sha256 field is the extracted SDK tree hash",
                              "retrieved_utc": c["retrieved_utc"], "authenticated": False, "archive_sha256": c["archive_sha256"]}},
              {"id": "sucatalog", "kind": "dependency", "sha256": c["catalogue_sha256"], "produced_on": "upstream-download",
               "provenance": {"origin": c["catalogue_url"], "retrieved_utc": c["retrieved_utc"], "authenticated": False}},
              {"id": "synthetic-xip", "kind": "fixture", "sha256": sha(a.selftest + "/synthetic.xip"), "produced_on": "linux-x86_64",
               "provenance": {"origin": "built by sdkextract.py selftest from Xcode 26.0 SDKSettings files; not an Apple archive", "retrieved_utc": st["generated_utc"], "authenticated": False}}]
    if a.xip:
        x = P(a.xip)
        inputs.append({"id": "xcode-xip", "kind": "sdk", "sha256": x["sdks"][0]["tree_sha256"], "produced_on": "upstream-download",
                       "provenance": {"origin": x["source_url"], "retrieved_utc": x["retrieved_utc"], "authenticated": True, "archive_sha256": x["archive_sha256"]}})
    ids = lambda pre: [x["id"] for x in cmds if x["id"].startswith(pre)]
    nr = "extraction only (INIX-006); no build performed"
    stage = lambda s, r: {"status": s, "command_ids": [], "output_ids": [], "reason": r}
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-006",
          "created_utc": subprocess.run(["date", "-u", "+%Y-%m-%dT%H:%M:%SZ"], capture_output=True, text=True).stdout.strip(),
          "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX",
                     "revision": subprocess.run(["git", "-C", a.repo, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
                     "dirty": bool(subprocess.run(["git", "-C", a.repo, "status", "--porcelain"], capture_output=True, text=True).stdout.strip())},
          "tools": [tool("bsdtar", ["bsdtar", "--version"]), tool("python3", ["python3", "--version"])],
          "inputs": inputs, "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": {"status": "pass", "command_ids": ids("cltools-x1"), "output_ids": ["o-cltools-provenance"],
                                           "reason": "SDKSettings.json of the extracted macOS 27.0 SDK read; not a build"},
                     "compile": stage("not_run", nr), "link": stage("not_run", nr), "resource_processing": stage("not_run", nr),
                     "packaging": stage("not_run", nr), "signing": stage("not_run", nr),
                     "runtime": stage("unverified", "no Apple device used"), "distribution": stage("unverified", "no distribution identity")},
          "negative_tests": [
              {"id": "neg-hash", "stage": "source_inspection", "description": "Wrong expected archive sha256 must abort before extraction",
               "command_id": "neg-n1-hash-mismatch", "expected_failure": "sha256 mismatch", "result": "pass" if neg["commands"][0]["exit_code"] == 1 else "fail"},
              {"id": "neg-corrupt-xip", "stage": "source_inspection", "description": "Corrupted Content member of an Xcode-format xip must not extract",
               "command_id": "selftest-n2-corrupt-content", "expected_failure": "non-zero exit, no SDKs", "result": "pass" if st["negative_corrupt_exit"] else "fail"}],
          "coverage": [],
          "conclusion": {"result": "partial", "statement": "macOS 27.0 SDK extracted on Linux from Apple's public catalogue with hashes recorded. iOS, tvOS, watchOS and visionOS 27.x SDKs not obtained: the Xcode xip needs an Apple Developer login. The xip extractor is only tested on a synthetic Xcode-format fixture. No compile, link, package, sign or run is demonstrated."}}
    if a.xip: ev["conclusion"]["statement"] = "Extraction records for macOS 27.0 SDK and the supplied Xcode xip; see inputs. No compile, link, package, sign or run is demonstrated."
    json.dump(ev, open(a.out, "w"), indent=1); open(a.out, "a").write("\n")
    if a.schema:
        import jsonschema; jsonschema.Draft202012Validator(json.load(open(a.schema))).validate(ev); print("schema ok")

if __name__ == "__main__": main()
