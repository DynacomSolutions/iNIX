package internal

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// fakeRepo builds a scripts/ tree whose scripts write the files the real ones leave, and fail when the request says FAIL (an argument or a marker file).
func fakeRepo(t *testing.T) string {
	t.Helper()
	repo := t.TempDir()
	put := func(rel, body string) {
		p := filepath.Join(repo, rel)
		os.MkdirAll(filepath.Dir(p), 0o755)
		os.WriteFile(p, []byte(body), 0o644)
	}
	// every fake: exit 1 with a message when ./FAIL exists in the repo, else touch what the real script leaves
	pre := "import os,sys,json\nif os.path.exists('FAIL'): print('boom from fake'); sys.exit(1)\n"
	put("scripts/runner/run.py", "")
	put("scripts/sdk/sdkextract.py", pre+"a=sys.argv; w=a[a.index('--work')+1] if '--work' in a else None\nif w: os.makedirs(w,exist_ok=True); open(w+'/provenance.json','w').write('{}')\n")
	put("scripts/xcodeproj-ingest/ingest.py", pre+"open(sys.argv[sys.argv.index('--out')+1],'w').write('{}')\n")
	put("scripts/ios-lab/run.py", pre+"a=sys.argv; w=a[a.index('--work')+1]; t=['device','simulator'][int(a[a.index('--part')+1][0])-1] if '--part' in a else 'device'; os.makedirs(w+'/out/'+t,exist_ok=True)\njson.dump({'kind':'app','name':'IOSLab','argv':a[1:]},open(w+'/out/'+t+'/spec.json','w'))\nopen(a[a.index('--out')+1],'w').write('{}')\n"+
		"open(w+'/IOSLab.app','w').write(os.environ.get('FAKE_APP','ok')); json.dump({'product':w+'/IOSLab.app'},open(w+'/product.json','w'))\n")
	put("scripts/xcodeproj-ingest/build_project.py", pre+"a=sys.argv; o=lambda n: a[a.index(n)+1] if n in a else None; w=o('--work'); os.makedirs(w,exist_ok=True)\n"+
		"for f in ('plan.json','signature.json') + (('launch-static.json',) if o('--launch-check')!='off' else ()): open(w+'/'+f,'w').write('{}')\nr={'status':'built','argv':a[1:]}\n"+
		"if o('--ipa-dir'): os.makedirs(o('--ipa-dir')+'/unsigned',exist_ok=True); r['unsigned_ipa']=o('--ipa-dir')+'/unsigned/MultiApp.ipa'; open(r['unsigned_ipa'],'w').write('unsigned')\n"+
		"json.dump(r,open(o('--out'),'w'))\n")
	put("scripts/bundle/dist.py", pre+"a=sys.argv; o=a[3]\nif a[1]=='xcarchive': os.makedirs(o+'/IOSLab.xcarchive',exist_ok=True)\nelse: open(a[3]+'/IOSLab.ipa','w').write('unsigned')\n")
	put("scripts/signing/sign_ipa.py", pre+"open(sys.argv[-1],'w').write('signed:'+open(sys.argv[-2]).read())\n")
	// INIX-607: check.py verdict writes --out; with --strict it fails when the IPA's content says STATIC-FAIL
	put("scripts/launch-static/check.py", pre+"a=sys.argv; o=a[a.index('--out')+1]; json.dump({'argv':a[1:]},open(o,'w'))\n"+
		"t=json.load(open(a[a.index('--product-json')+1]))['product'] if '--product-json' in a else a[2]\n"+
		"if '--strict' in a and 'STATIC-FAIL' in open(t).read(): print('launch-static FAIL: fake'); sys.exit(1)\n")
	put("scripts/asc-upload/owner_upload.py", pre+"open(sys.argv[sys.argv.index('--out')+1]+'/results.json','w').write('{}')\n")
	t.Setenv("INIX_REPO", repo)
	t.Setenv("INIX_DOWNLOADS", "")
	t.Setenv("INIX_WORK", "")
	t.Setenv("INIX_VIRAPTOR_ACTOOL", "")
	t.Setenv("INIX_RCODESIGN", "")
	return repo
}

func request(t *testing.T, doc map[string]any) string {
	t.Helper()
	p := filepath.Join(t.TempDir(), "req.json")
	b, _ := json.Marshal(doc)
	os.WriteFile(p, b, 0o644)
	return p
}

type m = map[string]any

func TestStageContracts(t *testing.T) {
	cases := []struct {
		name  string
		stage string
		req   func(dir string) m
		setup func(t *testing.T, repo, dir string)
		code  int
		msg   string // substring of Message
	}{
		{"sdk ok", "sdk", func(d string) m { return m{"schema": "sdk-request-v1", "op": "cltools", "work": d + "/w"} }, nil, 0, ""},
		{"sdk bad op", "sdk", func(d string) m { return m{"schema": "sdk-request-v1", "op": "rm"} }, nil, 2, "op must be"},
		{"sdk stage failure", "sdk", func(d string) m { return m{"schema": "sdk-request-v1", "op": "cltools", "work": d + "/w"} }, markFail, 1, "boom from fake"},
		{"ingest ok", "ingest", func(d string) m {
			return m{"schema": "ingest-request-v1", "project": "A.xcodeproj", "out": "plan.json"}
		}, nil, 0, ""},
		{"ingest missing out", "ingest", func(d string) m { return m{"schema": "ingest-request-v1", "project": "A.xcodeproj"} }, nil, 2, "out is required"},
		{"ingest stage failure", "ingest", func(d string) m {
			return m{"schema": "ingest-request-v1", "project": "A.xcodeproj", "out": "plan.json"}
		}, markFail, 1, "boom from fake"},
		{"build ok", "build", buildReqOf(false), nil, 0, ""},
		{"build to signed ipa", "build", buildReqOf(true), nil, 0, ""},
		{"build unknown project", "build", func(d string) m {
			return m{"schema": "build-request-v1", "project": "examples/nope", "platform": "ios"}
		}, nil, 2, "no Linux build recipe"},
		{"build macos platform", "build", func(d string) m {
			return m{"schema": "build-request-v1", "project": "examples/ios-ipados-lab", "platform": "macos"}
		}, nil, 2, "ios only"},
		{"build missing inputs", "build", func(d string) m {
			return m{"schema": "build-request-v1", "project": "examples/ios-ipados-lab", "platform": "ios"}
		}, nil, 2, "downloads"},
		{"build stage failure", "build", buildReqOf(true), markFail, 1, "boom from fake"},
		{"build part 1 to signed ipa", "build", func(d string) m { r := buildReqOf(true)(d); r["harness_part"] = "1/2"; return r }, nil, 0, ""},
		{"build part 2 without launch check", "build", func(d string) m {
			r := buildReqOf(false)(d)
			r["harness_part"] = "2/2"
			r["launch_check"] = "off"
			return r
		}, nil, 0, ""},
		{"build part 2 with launch check", "build", func(d string) m { r := buildReqOf(false)(d); r["harness_part"] = "2/2"; return r }, nil, 2, "builds no device product"},
		{"build part 2 with ipa", "build", func(d string) m {
			r := buildReqOf(true)(d)
			r["harness_part"] = "2/2"
			r["launch_check"] = "off"
			return r
		}, nil, 2, "builds no device product"},
		{"build part 3", "build", func(d string) m { r := buildReqOf(false)(d); r["harness_part"] = "3/2"; return r }, nil, 2, "harness_part must be K/2"},
		{"build part of 3", "build", func(d string) m { r := buildReqOf(false)(d); r["harness_part"] = "1/3"; return r }, nil, 2, "harness_part must be K/2"},
		{"build part text", "build", func(d string) m { r := buildReqOf(false)(d); r["harness_part"] = "device"; return r }, nil, 2, "harness_part must be K/2"},
		{"xcodeproj part", "build", xcodeReqOf(m{"harness_part": "1/2"}), nil, 2, "harness_part is for the ios-ipados-lab recipe"},
		{"xcodeproj target ok", "build", xcodeReqOf(nil), nil, 0, ""},
		{"xcworkspace scheme to signed ipa", "build", xcodeReqOf(m{"project": "examples/xcodeproj-fixtures/Fixture.xcworkspace", "target": nil, "scheme": "App", "platform": "ios", "ipa_dir": "ipa"}), nil, 0, ""},
		{"xcodeproj scheme and target", "build", xcodeReqOf(m{"scheme": "S"}), nil, 2, "exactly one of scheme and target"},
		{"xcodeproj neither scheme nor target", "build", xcodeReqOf(m{"target": nil}), nil, 2, "exactly one of scheme and target"},
		{"xcodeproj unknown platform", "build", xcodeReqOf(m{"platform": "android"}), nil, 2, "is not one of"},
		{"xcodeproj ipa on simulator", "build", xcodeReqOf(m{"ipa_dir": "ipa"}), nil, 2, "ipa_dir is for device builds"},
		{"xcodeproj missing tool", "build", xcodeReqOf(m{"swbuild": nil}), nil, 2, "swbuild (or INIX_SWBUILD) is required"},
		{"xcodeproj stage failure", "build", xcodeReqOf(nil), markFail, 1, "boom from fake"},
		{"scheme on a recipe project", "build", func(d string) m {
			return m{"schema": "build-request-v1", "project": "examples/ios-ipados-lab", "platform": "ios", "scheme": "S"}
		}, nil, 2, "are for an .xcodeproj"},
		{"package ok", "package", pkgRq, specFile, 0, ""},
		{"package no spec", "package", pkgRq, nil, 2, "no such file"},
		{"package stage failure", "package", pkgRq, func(t *testing.T, r, d string) { specFile(t, r, d); markFail(t, r, d) }, 1, "boom from fake"},
		{"sign ok", "sign", signRq, ipaFile, 0, ""},
		{"sign no ipa", "sign", signRq, nil, 2, "no such file"},
		{"sign no rcodesign", "sign", func(d string) m { return m{"schema": "sign-request-v1", "ipa": d + "/in.ipa", "out": d + "/o.ipa"} }, ipaFile, 2, "rcodesign"},
		{"sign launch check strict fails", "sign", func(d string) m { r := signRq(d); r["launch_check"] = "strict"; return r }, func(t *testing.T, r, d string) {
			os.WriteFile(d+"/in.ipa", []byte("STATIC-FAIL"), 0o644)
		}, 1, "launch-static FAIL"},
		{"sign launch check warn passes", "sign", signRq, func(t *testing.T, r, d string) { os.WriteFile(d+"/in.ipa", []byte("STATIC-FAIL"), 0o644) }, 0, ""},
		{"sign launch check bad value", "sign", func(d string) m { r := signRq(d); r["launch_check"] = "loud"; return r }, ipaFile, 2, "launch_check must be"},
		{"xcodeproj launch check bad value", "build", xcodeReqOf(m{"launch_check": "loud"}), nil, 2, "launch_check must be"},
		{"xcodeproj launch check off", "build", xcodeReqOf(m{"launch_check": "off"}), nil, 0, ""},
		{"xcodeproj launch host os bad", "build", xcodeReqOf(m{"launch_host_os": "latest"}), nil, 2, "launch_host_os must be a version"},
		{"sign launch host os bad", "sign", func(d string) m { r := signRq(d); r["launch_host_os"] = "26.x"; return r }, ipaFile, 2, "launch_host_os must be a version"},
		{"lab build strict fails on its product", "build", func(d string) m { r := buildReqOf(false)(d); r["launch_check"] = "strict"; return r },
			func(t *testing.T, r, d string) { t.Setenv("FAKE_APP", "STATIC-FAIL") }, 1, "launch-static FAIL"},
		{"lab build warn passes", "build", buildReqOf(false), func(t *testing.T, r, d string) { t.Setenv("FAKE_APP", "STATIC-FAIL") }, 0, ""},
		{"sign stage failure", "sign", signRq, func(t *testing.T, r, d string) { ipaFile(t, r, d); markFail(t, r, d) }, 1, "boom from fake"},
		{"distribute ok", "distribute", distRq, manifest, 0, ""},
		{"distribute no manifest", "distribute", distRq, nil, 2, "manifest.json"},
		{"distribute stage failure", "distribute", distRq, func(t *testing.T, r, d string) { manifest(t, r, d); markFail(t, r, d) }, 1, "boom from fake"},
		{"macos-ssh backend", "sdk", func(d string) m {
			return m{"schema": "sdk-request-v1", "backend": "macos-ssh", "op": "inspect", "root": "r"}
		}, nil, 2, "macos-ssh"},
		{"unknown backend", "ingest", func(d string) m {
			return m{"schema": "ingest-request-v1", "backend": "qemu", "project": "a", "out": "b"}
		}, nil, 2, "unknown backend"},
		{"wrong schema tag", "ingest", func(d string) m { return m{"schema": "sign-request-v1", "project": "a", "out": "b"} }, nil, 2, "schema must be"},
		{"unknown field", "ingest", func(d string) m { return m{"schema": "ingest-request-v1", "project": "a", "out": "b", "x": 1} }, nil, 2, "unknown field"},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			repo := fakeRepo(t)
			dir := t.TempDir()
			t.Setenv("INIX_DOWNLOADS", dir)
			t.Setenv("INIX_WORK", dir+"/work")
			t.Setenv("INIX_VIRAPTOR_ACTOOL", dir+"/actool")
			t.Setenv("INIX_RCODESIGN", "rcodesign")
			if c.name == "build missing inputs" {
				t.Setenv("INIX_DOWNLOADS", "")
			}
			if c.name == "sign no rcodesign" {
				t.Setenv("INIX_RCODESIGN", "")
			}
			if c.setup != nil {
				c.setup(t, repo, dir)
			}
			res := RunStage(c.stage, request(t, c.req(dir)))
			if res.Code != c.code || !strings.Contains(res.Message, c.msg) {
				t.Fatalf("code %d message %q, want code %d containing %q", res.Code, res.Message, c.code, c.msg)
			}
			if res.Stage != c.stage || len(res.InputSHA256) != 64 {
				t.Errorf("result lacks stage or input sha: %+v", res)
			}
			if c.code == 0 {
				for k, p := range res.Outputs {
					if _, err := os.Stat(p); err != nil {
						t.Errorf("output %s: %v", k, err)
					}
				}
				if len(res.Outputs) == 0 && c.stage != "sdk" {
					t.Error("no outputs reported")
				}
			}
			b, _ := json.Marshal(res) // the failure document has exactly the contract keys
			if c.code != 0 && !strings.Contains(string(b), `"message"`) {
				t.Errorf("failure JSON lacks message: %s", b)
			}
		})
	}
}

func markFail(t *testing.T, repo, dir string) { os.WriteFile(filepath.Join(repo, "FAIL"), nil, 0o644) }

func specFile(t *testing.T, repo, dir string) {
	os.WriteFile(dir+"/spec.json", []byte(`{"kind":"app","name":"IOSLab"}`), 0o644)
}
func ipaFile(t *testing.T, repo, dir string) { os.WriteFile(dir+"/in.ipa", []byte("x"), 0o644) }
func manifest(t *testing.T, repo, dir string) {
	os.WriteFile(dir+"/manifest.json", []byte("[]"), 0o644)
}

func buildReqOf(ipa bool) func(string) m {
	return func(d string) m {
		r := m{"schema": "build-request-v1", "project": "examples/ios-ipados-lab", "platform": "ios"}
		if ipa {
			r["ipa_dir"] = d + "/ipa"
		}
		return r
	}
}

// xcodeReqOf is a generic .xcodeproj build request (3.INIX-555) with every tool path set; a nil value in over deletes the key.
func xcodeReqOf(over m) func(string) m {
	return func(d string) m {
		r := m{"schema": "build-request-v1", "project": "examples/xcodeproj-multi/Multi.xcodeproj", "target": "MultiApp", "platform": "ios-simulator", "work": d + "/w",
			"swift_sdks": "sdks", "developer_dir": "dev", "swbuild": "swbuild", "swift_build": "swift-build", "host_swift_bin": "bin", "bitcode_strip": "bs",
			"xcode_version_plist": "v.plist", "read_only": []string{"ro"}}
		for k, v := range over {
			if v == nil {
				delete(r, k)
			} else {
				r[k] = v
			}
		}
		return r
	}
}

func pkgRq(d string) m {
	return m{"schema": "package-request-v1", "spec": d + "/spec.json", "out_dir": d + "/o"}
}
func signRq(d string) m {
	return m{"schema": "sign-request-v1", "ipa": d + "/in.ipa", "out": d + "/o/out.ipa", "rcodesign": "rcodesign"}
}
func distRq(d string) m { return m{"schema": "distribute-request-v1", "dir": d} }

func TestBuildChainsToSignedIPA(t *testing.T) {
	fakeRepo(t)
	dir := t.TempDir()
	t.Setenv("INIX_DOWNLOADS", dir)
	t.Setenv("INIX_WORK", dir)
	t.Setenv("INIX_VIRAPTOR_ACTOOL", dir)
	t.Setenv("INIX_RCODESIGN", "rcodesign")
	res := RunStage("build", request(t, buildReqOf(true)(dir)))
	if res.Code != 0 {
		t.Fatal(res.Message)
	}
	b, err := os.ReadFile(res.Outputs["sign.ipa"])
	if err != nil || string(b) != "signed:unsigned" {
		t.Fatalf("signed ipa = %q, %v", b, err)
	}
}

// The lab recipe signs with the files of the request, and refuses them when no .ipa is made.
func TestLabBuildPassesSigningInputs(t *testing.T) {
	dir := t.TempDir()
	want := map[string]string{"p12_file": dir + "/id.p12", "p12_password_file": dir + "/pw", "provisioning_profile": dir + "/p.mobileprovision", "entitlements": dir + "/e.plist"}
	req := m{"schema": "build-request-v1", "project": "examples/ios-ipados-lab", "platform": "ios", "downloads": dir, "work": dir, "rcodesign": "rcodesign", "ipa_dir": dir + "/ipa"}
	for k, v := range want {
		req[k] = v
	}
	raw, err := json.Marshal(req)
	if err != nil {
		t.Fatal(err)
	}
	p, err := planBuild(raw, dir)
	if err != nil {
		t.Fatal(err)
	}
	sign := p.then[len(p.then)-1]
	for k, v := range want {
		if sign.stage != "sign" || sign.req[k] != v {
			t.Errorf("sign request %s = %v, want %s", k, sign.req[k], v)
		}
	}
	delete(req, "ipa_dir")
	raw, _ = json.Marshal(req)
	if _, err := planBuild(raw, dir); err == nil || !strings.Contains(err.Error(), "needs ipa_dir") {
		t.Errorf("signing files without ipa_dir: %v", err)
	}
}

// The generic recipe passes the request to build_project.py and chains the sign stage on the unsigned .ipa it reports (3.INIX-555).
func TestXcodeBuildArgvAndSignChain(t *testing.T) {
	fakeRepo(t)
	dir := t.TempDir()
	t.Setenv("INIX_RCODESIGN", dir+"/rcodesign")
	t.Setenv("INIX_VIRAPTOR_ACTOOL", dir+"/actool")
	res := RunStage("build", request(t, xcodeReqOf(m{"platform": "ios", "configuration": "Release", "ipa_dir": dir + "/ipa", "p12_file": "id.p12", "read_only": []string{dir + "/ro"}})(dir)))
	if res.Code != 0 {
		t.Fatal(res.Message)
	}
	var out struct{ Argv []string }
	b, _ := os.ReadFile(res.Outputs["result"])
	json.Unmarshal(b, &out)
	got := strings.Join(out.Argv, " ")
	for _, want := range []string{"--target MultiApp", "--platform ios ", "--configuration Release", "--ro " + dir + "/ro", "--rcodesign " + dir + "/rcodesign", "--viraptor-actool " + dir + "/actool", "--ipa-dir " + dir + "/ipa", "--launch-check warn"} {
		if !strings.Contains(got+" ", want) {
			t.Errorf("argv %q lacks %q", got, want)
		}
	}
	if res.Outputs["sign.ipa"] != dir+"/ipa/MultiApp.ipa" {
		t.Errorf("sign output %v", res.Outputs)
	}
	if b, _ := os.ReadFile(dir + "/ipa/MultiApp.ipa"); string(b) != "signed:unsigned" {
		t.Errorf("signed ipa %q", b)
	}
	// INIX-607: the chained sign stage runs the launch check on the signed .ipa with the build's Swift SDKs
	var ls struct{ Argv []string }
	b, _ = os.ReadFile(res.Outputs["sign.launch_static"])
	json.Unmarshal(b, &ls)
	if g := strings.Join(ls.Argv, " "); !strings.Contains(g, "verdict "+dir+"/ipa/MultiApp.ipa") || !strings.Contains(g, "--swift-sdks ") || strings.Contains(g, "--strict") {
		t.Errorf("launch check argv %q", g)
	}
}

// INIX-610: launch_host_os reaches build_project.py and the chained sign stage's check.py verdict; the lab recipe checks its reported product.
func TestLaunchHostOSAndLabProduct(t *testing.T) {
	fakeRepo(t)
	dir := t.TempDir()
	t.Setenv("INIX_RCODESIGN", dir+"/rcodesign")
	t.Setenv("INIX_VIRAPTOR_ACTOOL", dir+"/actool")
	res := RunStage("build", request(t, xcodeReqOf(m{"platform": "ios", "ipa_dir": dir + "/ipa", "launch_host_os": "26.5", "launch_check": "strict"})(dir)))
	if res.Code != 0 {
		t.Fatal(res.Message)
	}
	var out, ls struct{ Argv []string }
	b, _ := os.ReadFile(res.Outputs["result"])
	json.Unmarshal(b, &out)
	if g := strings.Join(out.Argv, " "); !strings.Contains(g, "--launch-check strict --launch-host-os 26.5") {
		t.Errorf("build argv %q", g)
	}
	b, _ = os.ReadFile(res.Outputs["sign.launch_static"])
	json.Unmarshal(b, &ls)
	if g := strings.Join(ls.Argv, " "); !strings.Contains(g, "--strict --os 26.5") {
		t.Errorf("sign check argv %q", g)
	}
	t.Setenv("INIX_DOWNLOADS", dir)
	t.Setenv("INIX_WORK", dir+"/lab")
	res = RunStage("build", request(t, m{"schema": "build-request-v1", "project": "examples/ios-ipados-lab", "platform": "ios", "launch_host_os": "27.0"}))
	if res.Code != 0 {
		t.Fatal(res.Message)
	}
	b, _ = os.ReadFile(res.Outputs["launch_static"])
	json.Unmarshal(b, &ls)
	if g := strings.Join(ls.Argv, " "); !strings.Contains(g, "--product-json "+dir+"/lab/inix-build/product.json --xcode-sdks "+dir+"/xcode-27-cirrus/sdks") || !strings.Contains(g, "--os 27.0") {
		t.Errorf("lab check argv %q", g)
	}
}

func TestMissingRequestAndOutput(t *testing.T) {
	fakeRepo(t)
	if res := RunStage("sdk", "/nonexistent.json"); res.Code != ExitUsage {
		t.Errorf("missing request file: code %d", res.Code)
	}
	// a script that exits 0 but leaves no output is a stage failure, not success
	repo := os.Getenv("INIX_REPO")
	os.WriteFile(filepath.Join(repo, "scripts/xcodeproj-ingest/ingest.py"), []byte("pass\n"), 0o644)
	res := RunStage("ingest", request(t, m{"schema": "ingest-request-v1", "project": "a", "out": t.TempDir() + "/plan.json"}))
	if res.Code != ExitFail || !strings.Contains(res.Message, "missing") {
		t.Errorf("silent script: %+v", res)
	}
}

// Build recipes work without INIX_VIRAPTOR_ACTOOL (using the native actool.py stand-in).
func TestBuildWithoutViraptorActool(t *testing.T) {
	fakeRepo(t)
	dir := t.TempDir()
	t.Setenv("INIX_DOWNLOADS", dir)
	t.Setenv("INIX_WORK", dir+"/work")
	t.Setenv("INIX_VIRAPTOR_ACTOOL", "")
	t.Setenv("INIX_RCODESIGN", dir+"/rcodesign")

	res := RunStage("build", request(t, buildReqOf(false)(dir)))
	if res.Code != 0 {
		t.Fatalf("ios-ipados-lab without INIX_VIRAPTOR_ACTOOL failed: %s", res.Message)
	}
	var spec struct{ Argv []string }
	b, err := os.ReadFile(res.Outputs["spec"])
	if err != nil {
		t.Fatal(err)
	}
	json.Unmarshal(b, &spec)
	if got := strings.Join(spec.Argv, " "); strings.Contains(got, "--viraptor-actool") {
		t.Errorf("ios-ipados-lab argv must omit --viraptor-actool when unset, got %q", got)
	}

	res = RunStage("build", request(t, xcodeReqOf(nil)(dir)))
	if res.Code != 0 {
		t.Fatalf("xcodeproj build without INIX_VIRAPTOR_ACTOOL failed: %s", res.Message)
	}
	var out struct{ Argv []string }
	b, err = os.ReadFile(res.Outputs["result"])
	if err != nil {
		t.Fatal(err)
	}
	json.Unmarshal(b, &out)
	if got := strings.Join(out.Argv, " "); strings.Contains(got, "--viraptor-actool") {
		t.Errorf("xcodeproj argv must omit --viraptor-actool when unset, got %q", got)
	}
}

// The examples that schemas/stage_test.go validates must also pass the Go planners (any error may only be a missing input file).
func TestExamplesMatchPlanners(t *testing.T) {
	for _, st := range StageNames {
		raw, err := os.ReadFile("../schemas/examples/" + st + "-request-v1.json")
		if err != nil {
			t.Fatal(err)
		}
		t.Setenv("INIX_DOWNLOADS", "d")
		t.Setenv("INIX_WORK", "w")
		t.Setenv("INIX_VIRAPTOR_ACTOOL", "a")
		t.Setenv("INIX_RCODESIGN", "r")
		if _, err := stagePlanners[st](raw, t.TempDir()); err != nil && !strings.Contains(err.Error(), "no such file") {
			t.Errorf("%s: %v", st, err)
		}
	}
}
