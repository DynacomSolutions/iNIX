#!/usr/bin/env python3
"""10.INIX-825: simroot_trim.py and simroot-cache.sh pull against a synthetic runtime and a local fake registry (python3 -I selftest_simroot_cache.py).

The runtime is a few folders shaped like the real one: localised bundles with en, en_GB, Base, English and non-English .lproj folders, a bundle with
only non-English ones, a symlink, a file in each layer's subtree, .inix-simroot with the simroot key. The pack is done as simroot-cache.sh pack does it
(the lists of simroot_trim.py, tar --no-recursion, zstd), the 4 layers are served under the registry API, and a fake oras (ROOT/bin/oras) answers the
manifest fetch. Cases:
  trim      non-English .lproj gone where an English one stays; kept where none is English; en_GB/Base/English kept; symlink kept
  pull      simroot-cache.sh pull (root-unpack.sh simroot-trim): 4 layers fetched in parallel, unpacked, files read-only, the path printed; a
            second pull is a cache hit
  badtag    layers whose marker names another tag (digests correct) are refused, nothing marked ready
  fallback  no trimmed artefact: the full runtime's pull (simroot-inputs.sh pull) is used; its node cache is preset, so no network
  all       INIX_SIM_LOCALES=all goes to the full runtime as well; an unknown value exits 2
"""
import hashlib, http.server, json, os, shutil, socket, stat, subprocess, sys, tempfile, threading

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
CS = os.path.join(HERE, "simroot-cache.sh")
bad = []


def case(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (": " + detail if detail else ""), flush=True)
    if not cond:
        bad.append(name)


def sh(*a, env=None, check=True):
    r = subprocess.run(list(a), capture_output=True, text=True, env=env, timeout=300)
    if check and r.returncode:
        sys.exit(f"{a}: rc {r.returncode}\n{r.stdout}\n{r.stderr}")
    return r


def write(p, text="x"):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)


def main():
    t = tempfile.mkdtemp(prefix="selftest-simroot-cache-")
    key = sh("sh", os.path.join(REPO, "scripts/ci/simroot-inputs.sh"), "key").stdout.strip()
    tag = sh("sh", CS, "tag").stdout.strip()
    src = os.path.join(t, "src")
    rr = os.path.join(src, "RuntimeRoot/System/Library")
    write(os.path.join(src, ".inix-simroot"), f"key {key}\nruntime iOS test\n")
    write(os.path.join(rr, "Caches/com.apple.dyld/dyld_sim_shared_cache_arm64"), "cache")
    for fw, locs in {"PrivateFrameworks/Alpha.framework": ["en", "fr", "de", "en_GB"],
                     "PrivateFrameworks/Zulu.framework": ["Base", "ja", "zh_CN"],
                     "PrivateFrameworks/OnlyForeign.framework": ["fr", "de"],
                     "Frameworks/Foundation.framework": ["en", "fr", "English"]}.items():
        for l in locs:
            write(os.path.join(rr, fw, l + ".lproj", "Localizable.strings"), l)
        write(os.path.join(rr, fw, "Info.plist"), fw)
    os.symlink("Foundation.framework", os.path.join(rr, "Frameworks/FoundationLink.framework"))
    write(os.path.join(src, "Developer/Library/Frameworks/XCTest.framework/XCTest"), "xctest")

    # pack, as simroot-cache.sh pack does
    lists = os.path.join(t, "lists"); os.makedirs(os.path.join(lists, "meta"))
    sh("python3", "-I", os.path.join(HERE, "simroot_trim.py"), src, lists)
    write(os.path.join(lists, "meta", ".inix-simroot-trim"), f"tag {tag}\nlocales en\n")
    blobs = {}
    for n in range(4):
        out = os.path.join(t, f"layer-{n}.tar.zst")
        pre = f"tar -C {lists}/meta -cf - .inix-simroot-trim -C {src}" if n == 3 else f"tar -C {src} -cf -"
        sh("sh", "-c", f"{pre} --null --no-recursion -T {lists}/layer-{n}.list | zstd -q -3 > {out}")
        d = "sha256:" + hashlib.sha256(open(out, "rb").read()).hexdigest(); blobs[d] = out
    manifest = json.dumps({"schemaVersion": 2, "layers": [{"digest": d, "size": os.path.getsize(p)} for d, p in blobs.items()]})

    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_GET(self):
            d = self.path.rsplit("/", 1)[-1]
            if "/v2/ci/inix-simroot-trim/blobs/" in self.path and d in blobs:
                body = open(blobs[d], "rb").read(); self.send_response(200)
            else:
                body = b""; self.send_response(404)
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), H); srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    # root-unpack.sh simroot-trim runs oras from INIX_SIMROOT_ROOT/bin (common.sh's ROOT)
    root = os.path.join(t, "simroot-inputs"); os.makedirs(os.path.join(root, "bin"))
    mf = os.path.join(t, "manifest.json")
    with open(os.path.join(root, "bin", "oras"), "w") as f:   # common.sh's oras() runs ROOT/bin/oras; only manifest fetch of the trim tag answers
        f.write(f'#!/bin/sh\ncase "$*" in *"manifest fetch"*"ci/inix-simroot-trim:0.0.0-{tag}"*) [ -f {mf} ] && cat {mf} ;; *) exit 1 ;; esac\n')
    os.chmod(os.path.join(root, "bin", "oras"), 0o755)
    open(os.path.join(root, ".logged-in"), "w").close()
    env = {**{k: v for k, v in os.environ.items() if k != "INIX_CI_PR_PREFIX"}, "ROOT": root, "INIX_CI_REGISTRY": f"127.0.0.1:{port}", "INIX_CI_REGISTRY_READ": "", "REGISTRY_USER": "",
           "INIX_SIMROOT_TRIM_CACHE": os.path.join(t, "trimcache"), "INIX_SIMROOT_CACHE": os.path.join(t, "fullcache"),
           "INIX_SIMROOT_ROOT": root, "INIX_FETCH_STALL": "5", "INIX_UNPACK_EVERY": "1"}
    env.pop("INIX_SIM_LOCALES", None)

    # trim
    ex = lambda p: os.path.lexists(os.path.join(src, p))
    open(mf, "w").write(manifest)
    r = sh("sh", CS, "pull", env=env, check=False)
    got = r.stdout.strip()
    has = lambda p: os.path.lexists(os.path.join(got, p))
    fw = "RuntimeRoot/System/Library/"
    case("pull", r.returncode == 0 and got.endswith("/root") and has(".inix-simroot"), f"rc {r.returncode} -> {got}; {r.stderr.strip()[-200:]}")
    if r.returncode == 0:
        case("trim", all(has(fw + p) for p in ["PrivateFrameworks/Alpha.framework/en.lproj", "PrivateFrameworks/Alpha.framework/en_GB.lproj",
                                                "PrivateFrameworks/Zulu.framework/Base.lproj", "Frameworks/Foundation.framework/English.lproj",
                                                "PrivateFrameworks/OnlyForeign.framework/fr.lproj", "PrivateFrameworks/OnlyForeign.framework/de.lproj",
                                                "Caches/com.apple.dyld/dyld_sim_shared_cache_arm64", "PrivateFrameworks/Alpha.framework/Info.plist"])
             and not any(has(fw + p) for p in ["PrivateFrameworks/Alpha.framework/fr.lproj", "PrivateFrameworks/Alpha.framework/de.lproj",
                                               "PrivateFrameworks/Zulu.framework/ja.lproj", "Frameworks/Foundation.framework/fr.lproj"])
             and os.path.islink(os.path.join(got, fw + "Frameworks/FoundationLink.framework")) and has("Developer/Library/Frameworks/XCTest.framework/XCTest"),
             "English, Base and only-foreign localisations kept; the rest gone; symlink and Developer kept")
        case("layout", os.path.isdir(os.path.join(got, "Runtime.simruntime/Contents/Resources/RuntimeRoot")) and os.path.islink(os.path.join(got, "RuntimeRoot"))
             and os.readlink(os.path.join(got, "RuntimeRoot")) == "Runtime.simruntime/Contents/Resources/RuntimeRoot",
             "14.INIX-809: a fresh trimmed unpack is in the .simruntime layout, RuntimeRoot a relative symlink")
        ro = not (os.stat(os.path.join(got, fw + "PrivateFrameworks/Alpha.framework/Info.plist")).st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
        r2 = sh("sh", CS, "pull", env=env, check=False)
        case("pull-cache", ro and r2.returncode == 0 and r2.stdout.strip() == got and "unpacking" not in r2.stderr, "read-only files; second pull is a hit")

    # badtag: the marker of another tag; a fresh cache
    shutil.rmtree(os.path.join(t, "trimcache"), ignore_errors=True)
    write(os.path.join(lists, "meta", ".inix-simroot-trim"), "tag other\n")
    sh("sh", "-c", f"tar -C {lists}/meta -cf - .inix-simroot-trim -C {src} --null --no-recursion -T {lists}/layer-3.list | zstd -q -3 > {t}/layer-3.bad")
    d3 = [d for d, p in blobs.items() if p.endswith("layer-3.tar.zst")][0]
    db = "sha256:" + hashlib.sha256(open(os.path.join(t, "layer-3.bad"), "rb").read()).hexdigest(); blobs[db] = os.path.join(t, "layer-3.bad")
    open(mf, "w").write(json.dumps({"schemaVersion": 2, "layers": [{"digest": (db if d == d3 else d), "size": os.path.getsize(blobs[db if d == d3 else d])} for d in blobs if d != db]}))
    r = sh("sh", CS, "pull", env=env, check=False)
    open(mf, "w").write(manifest)
    case("badtag", r.returncode != 0 and not os.path.exists(os.path.join(t, "trimcache", tag, ".ready")), f"rc {r.returncode}")

    # fallback: no manifest of the trimmed artefact; the full runtime's node cache is preset, so simroot-inputs.sh pull needs no registry
    os.remove(mf)
    full = os.path.join(t, "fullcache", key); os.makedirs(os.path.join(full, "root", "RuntimeRoot"))  # 14.INIX-809: a real root has RuntimeRoot (root-unpack.sh moves it)
    open(os.path.join(full, ".ready"), "w").close()
    r = sh("sh", CS, "pull", env=env, check=False)
    case("fallback", r.returncode == 0 and r.stdout.strip() == os.path.join(full, "root") and "pulling the full simulator runtime" in r.stderr, r.stdout.strip())
    open(mf, "w").write(manifest)
    r = sh("sh", CS, "pull", env={**env, "INIX_SIM_LOCALES": "all"}, check=False)
    r9 = sh("sh", CS, "pull", env={**env, "INIX_SIM_LOCALES": "fr"}, check=False)
    case("all", r.returncode == 0 and r.stdout.strip() == os.path.join(full, "root") and r9.returncode == 2, f"all -> {r.stdout.strip()}; fr -> rc {r9.returncode}")

    srv.shutdown()
    subprocess.run(["chmod", "-R", "u+w", t]); shutil.rmtree(t, ignore_errors=True)
    print("selftest_simroot_cache: " + ("FAIL " + ", ".join(bad) if bad else "PASS"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
