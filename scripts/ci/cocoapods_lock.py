#!/usr/bin/env python3
"""10.INIX-794: the pinned gem closure of CocoaPods for scripts/ci/cocoapods-inputs.sh.

  cocoapods_lock.py resolve --cache DIR        print GEM lines for cocoapods COCOAPODS (rubygems.org API; approved in 10.INIX-886)
  cocoapods_lock.py check [INPUTS_SH]          offline: the GEM lines of cocoapods-inputs.sh are one closed, consistent set (exit 1 if not)
  cocoapods_lock.py urls [INPUTS_SH]           print "URL SHA256 FILE" for each pinned download (the Ruby tarball and every .gem)
  cocoapods_lock.py --self-test

A pin line is `# RUBY VERSION URL SHA256` or `# GEM NAME VERSION SHA256 DEPS` (a shell comment), where DEPS is `-` or `dep|req,req;dep|req` with no spaces (`claide|>=1.0.2,<2.0`).
Only the plain `ruby` platform is pinned (native extensions are built from source in the inputs job), and no prereleases.
Versions compare as RubyGems compares them (Gem::Version); requirements take =, !=, >, <, >=, <= and ~> (Gem::Requirement).
"""
import functools, json, os, re, sys, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
INPUTS = os.path.join(HERE, "cocoapods-inputs.sh")
GEM_URL = "https://rubygems.org/downloads/{n}-{v}.gem"


def segs(v):
    return [int(x) if x.isdigit() else x for x in re.findall(r"[0-9]+|[A-Za-z]+", v)]


def prerelease(v): return any(isinstance(x, str) for x in segs(v))


def vcmp(a, b):
    """Gem::Version#<=> for release versions (trailing zeros do not count)."""
    x, y = segs(a), segs(b)
    while x and x[-1] == 0: x.pop()
    while y and y[-1] == 0: y.pop()
    for i in range(max(len(x), len(y))):
        p, q = (x[i] if i < len(x) else 0), (y[i] if i < len(y) else 0)
        if p == q: continue
        if isinstance(p, str) != isinstance(q, str): return -1 if isinstance(p, str) else 1
        return -1 if p < q else 1
    return 0


def bump(v):
    """Gem::Version#bump: drop the last segment (unless there is one only), then add 1 to the new last segment."""
    s = [x for x in segs(v) if isinstance(x, int)]
    if len(s) > 1: s.pop()
    s[-1] += 1
    return ".".join(map(str, s))


def satisfies(v, reqs):
    """True when version v meets every requirement of the comma list reqs (`>= 1.0, < 2`)."""
    for r in [x.strip() for x in reqs.split(",") if x.strip()]:
        m = re.match(r"^(~>|>=|<=|!=|=|>|<)?\s*([0-9A-Za-z.]+)$", r)
        if not m: raise ValueError(f"requirement {r!r}")
        op, w = m.group(1) or "=", m.group(2); c = vcmp(v, w)
        ok = {"=": c == 0, "!=": c != 0, ">": c > 0, "<": c < 0, ">=": c >= 0, "<=": c <= 0,
              "~>": c >= 0 and vcmp(v, bump(w)) < 0}[op]
        if not ok: return False
    return True


def read_inputs(path=INPUTS):
    """(ruby, gems): ruby = {version, url, sha256}; gems = {name: (version, sha256, {dep: reqs})}."""
    ruby, gems = {}, {}
    for line in open(path, encoding="utf-8"):
        w = line.split()
        if w[:1] == ["#"]: w = w[1:]
        if w[:1] == ["RUBY"] and len(w) == 4: ruby = {"version": w[1], "url": w[2], "sha256": w[3]}
        if w[:1] == ["GEM"]:
            if len(w) != 5: raise ValueError(f"GEM line needs 4 fields: {line.strip()}")
            deps = {} if w[4] == "-" else {d.split("|")[0]: d.split("|")[1] for d in w[4].split(";")}
            if w[1] in gems: raise ValueError(f"{w[1]} pinned twice")
            gems[w[1]] = (w[2], w[3], deps)
    return ruby, gems


def check(ruby, gems, root="cocoapods", root_version=None):
    """The problems of a pin set: a missing dependency, an unmet requirement, a bad SHA-256, a prerelease, a gem nothing needs."""
    bad = []
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", ruby.get("version", "")) or not re.fullmatch(r"[0-9a-f]{64}", ruby.get("sha256", "")):
        bad.append(f"RUBY pin: {ruby}")
    elif not ruby["url"].startswith("https://cache.ruby-lang.org/pub/ruby/") or not ruby["url"].endswith(f"/ruby-{ruby['version']}.tar.gz"):
        bad.append(f"RUBY url: {ruby['url']}")
    if root not in gems: bad.append(f"{root} is not pinned")
    elif root_version and gems[root][0] != root_version: bad.append(f"{root} is {gems[root][0]}, not {root_version}")
    for n, (v, sha, deps) in sorted(gems.items()):
        if not re.fullmatch(r"[0-9a-f]{64}", sha): bad.append(f"{n} {v}: SHA-256 {sha!r}")
        if prerelease(v): bad.append(f"{n} {v}: prerelease")
        for d, r in deps.items():
            if d not in gems: bad.append(f"{n} {v} needs {d} ({r}), not pinned")
            elif not satisfies(gems[d][0], r): bad.append(f"{n} {v} needs {d} {r}, pinned {gems[d][0]}")
    seen, todo = set(), [root] if root in gems else []
    while todo:
        n = todo.pop()
        if n in seen or n not in gems: continue
        seen.add(n); todo += list(gems[n][2])
    for n in sorted(set(gems) - seen): bad.append(f"{n}: pinned, but {root} does not need it")
    return bad


def fetch_json(url, cache):
    f = os.path.join(cache, re.sub(r"[^A-Za-z0-9._-]", "_", url.split("://", 1)[1]))
    if not os.path.isfile(f):
        with urllib.request.urlopen(url, timeout=60) as r: data = r.read()
        with open(f + ".new", "wb") as o: o.write(data)
        os.replace(f + ".new", f)
    return json.load(open(f))


def resolve(root, root_version, ruby_version, rubygems_version, cache):
    """Newest release `ruby`-platform versions that meet every requirement, the Ruby and the RubyGems version; repeats until stable."""
    os.makedirs(cache, exist_ok=True)
    vers = lambda n: fetch_json(f"https://rubygems.org/api/v1/versions/{n}.json", cache)
    info = lambda n, v: fetch_json(f"https://rubygems.org/api/v2/rubygems/{n}/versions/{v}.json?platform=ruby", cache)
    pick, deps = {}, {}
    for _ in range(50):
        reqs = {root: f"= {root_version}"}
        for n in list(pick):
            for d, r in deps[n].items(): reqs[d] = (reqs[d] + ", " + r) if d in reqs else r
        changed = False
        for n, r in sorted(reqs.items()):
            if n in pick and satisfies(pick[n], r): continue
            ok = [x for x in vers(n) if x.get("platform") == "ruby" and not x.get("prerelease") and satisfies(x["number"], r)
                  and satisfies(ruby_version, x.get("ruby_version") or ">= 0") and satisfies(rubygems_version, x.get("rubygems_version") or ">= 0")]
            if not ok: raise SystemExit(f"no version of {n} meets {r}")
            best = max((x["number"] for x in ok), key=functools.cmp_to_key(vcmp))
            pick[n] = best; changed = True
            deps[n] = {d["name"]: d["requirements"] for d in info(n, best)["dependencies"]["runtime"]}
        for n in [n for n in pick if n not in reqs]: del pick[n]; del deps[n]; changed = True
        if not changed: break
    else:
        raise SystemExit("resolution did not settle")
    out = []
    for n in sorted(pick):
        sha = info(n, pick[n])["sha"]
        d = ";".join(f"{k}|{v.replace(' ', '')}" for k, v in sorted(deps[n].items())) or "-"
        out.append(f"GEM {n} {pick[n]} {sha} {d}")
    return out


def self_test():
    fails = []
    def t(name, cond):
        if not cond: fails.append(name)
    t("1.10 > 1.9", vcmp("1.10", "1.9") > 0); t("1.0 == 1", vcmp("1.0", "1") == 0); t("pre < rel", vcmp("2.0.a", "2.0") < 0)
    t("~> 2.8 has 2.8.7", satisfies("2.8.7", "~> 2.8")); t("~> 2.8 lacks 3.0", not satisfies("3.0", "~> 2.8"))
    t("~> 0.0.4 has 0.0.4", satisfies("0.0.4", "~> 0.0.4")); t("~> 0.0.4 lacks 0.1", not satisfies("0.1.0", "~> 0.0.4"))
    t("~> 3 lacks 4", not satisfies("4.0", "~> 3")); t("range", satisfies("1.5", ">= 1.0.2, < 2.0") and not satisfies("2.0", ">= 1.0.2, < 2.0"))
    t("!=", not satisfies("1.2", "!= 1.2.0"))
    rb = {"version": "3.3.6", "url": "https://cache.ruby-lang.org/pub/ruby/3.3/ruby-3.3.6.tar.gz", "sha256": "0" * 64}
    good = {"cocoapods": ("1.16.2", "a" * 64, {"claide": ">=1.0.2,<2.0"}), "claide": ("1.1.0", "b" * 64, {})}
    t("good set", check(rb, good, root_version="1.16.2") == [])
    t("missing dep", any("not pinned" in x for x in check(rb, {"cocoapods": good["cocoapods"]})))
    t("unmet req", any("needs claide" in x for x in check(rb, {**good, "claide": ("2.0.0", "b" * 64, {})})))
    t("extra gem", any("does not need" in x for x in check(rb, {**good, "x": ("1.0", "c" * 64, {})})))
    t("bad sha", any("SHA-256" in x for x in check(rb, {**good, "claide": ("1.1.0", "xyz", {})})))
    t("bad ruby url", any("RUBY url" in x for x in check({**rb, "url": "https://example.org/ruby-3.3.6.tar.gz"}, good)))
    t("wrong root version", any("not 1.16.2" in x for x in check(rb, {**good, "cocoapods": ("1.16.1",) + good["cocoapods"][1:]}, root_version="1.16.2")))
    ruby, gems = read_inputs()
    probs = check(ruby, gems, root_version=pin_var("COCOAPODS"))
    t("cocoapods-inputs.sh pins: " + "; ".join(probs), probs == [])
    t("cocoapods-inputs.sh RUBY is RUBY_VERSION", ruby.get("version") == pin_var("RUBY_VERSION"))
    print("cocoapods_lock self-test: " + ("FAIL " + " | ".join(fails) if fails else f"ok ({len(gems)} gems)"))
    return 1 if fails else 0


def pin_var(name, path=INPUTS):
    for line in open(path, encoding="utf-8"):
        m = re.match(rf"^{name}=(\S+)$", line.strip())
        if m: return m.group(1)
    raise SystemExit(f"{path}: no {name}=")


def main(a):
    if a[:1] == ["--self-test"]: return self_test()
    if a[:1] == ["resolve"] and len(a) == 3 and a[1] == "--cache":
        print("\n".join(resolve("cocoapods", pin_var("COCOAPODS"), pin_var("RUBY_VERSION"), pin_var("RUBYGEMS_VERSION"), a[2]))); return 0
    if a[:1] == ["check"]:
        ruby, gems = read_inputs(*(a[1:2] or [INPUTS])); probs = check(ruby, gems, root_version=pin_var("COCOAPODS", *(a[1:2] or [INPUTS])))
        for p in probs: print(p, file=sys.stderr)
        return 1 if probs else 0
    if a[:1] == ["urls"]:
        ruby, gems = read_inputs(*(a[1:2] or [INPUTS]))
        print(f"{ruby['url']} {ruby['sha256']} ruby-{ruby['version']}.tar.gz")
        for n, (v, sha, _) in sorted(gems.items()): print(f"{GEM_URL.format(n=n, v=v)} {sha} {n}-{v}.gem")
        return 0
    print(__doc__, file=sys.stderr); return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
