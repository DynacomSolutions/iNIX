package internal

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
)

// Each planner maps one request document (schemas/<stage>-request-v1.schema.json) to the existing scripts that do the work.

type sdkReq struct {
	common
	Op           string `json:"op"` // cltools | xip | inspect
	Work         string `json:"work"`
	Xip          string `json:"xip"`
	ExpectSHA256 string `json:"expect_sha256"`
	Root         string `json:"root"`
}

func planSDK(raw []byte, base string) (*plan, error) {
	var r sdkReq
	if err := strict(raw, &r); err != nil {
		return nil, err
	}
	s := []string{"python3", "scripts/sdk/sdkextract.py", r.Op}
	switch r.Op {
	case "cltools", "xip":
		if err := need("work", r.Work); err != nil {
			return nil, err
		}
		if r.Op == "xip" {
			if err := need("xip", r.Xip); err != nil {
				return nil, err
			}
			s = append(s, "--xip", resolve(base, r.Xip))
		}
		s = append(s, "--work", resolve(base, r.Work))
		if r.ExpectSHA256 != "" {
			s = append(s, "--expect-sha256", r.ExpectSHA256)
		}
		return &plan{steps: [][]string{s}, outputs: map[string]string{"provenance": filepath.Join(resolve(base, r.Work), "provenance.json")}}, nil
	case "inspect":
		if err := need("root", r.Root); err != nil {
			return nil, err
		}
		return &plan{steps: [][]string{append(s, "--root", resolve(base, r.Root))}}, nil
	}
	return nil, usagef("op must be cltools, xip or inspect, got %q", r.Op)
}

type ingestReq struct {
	common
	Project string   `json:"project"`
	Out     string   `json:"out"`
	SDKs    []string `json:"sdks"` // NAME=PATH, as ingest.py --sdk
}

func planIngest(raw []byte, base string) (*plan, error) {
	var r ingestReq
	if err := strict(raw, &r); err != nil {
		return nil, err
	}
	if err := need("project", r.Project, "out", r.Out); err != nil {
		return nil, err
	}
	s := []string{"python3", "scripts/xcodeproj-ingest/ingest.py", resolve(base, r.Project), "--out", resolve(base, r.Out)}
	for _, k := range r.SDKs {
		s = append(s, "--sdk", k)
	}
	return &plan{steps: [][]string{s}, outputs: map[string]string{"plan": resolve(base, r.Out)}}, nil
}

type buildReq struct {
	common
	Project        string   `json:"project"`
	Platform       string   `json:"platform"`
	Scheme         string   `json:"scheme"`        // .xcodeproj or .xcworkspace only (3.INIX-555): one of scheme and target
	Target         string   `json:"target"`        //
	Configuration  string   `json:"configuration"` // default: the scheme's LaunchAction configuration, else Debug
	SrcRoot        string   `json:"src_root"`      // default: the container's directory; bound read only in the sandbox
	SwiftSDKs      string   `json:"swift_sdks"`    // default $INIX_SWIFT_SDKS: the directory holding darwin.artifactbundle (make_swift_sdk.py)
	DeveloperDir   string   `json:"developer_dir"` // default $INIX_DEVELOPER_DIR (make_developer_dir.py --standins)
	Swbuild        string   `json:"swbuild"`       // default $INIX_SWBUILD: the patched swbuild
	SwiftBuild     string   `json:"swift_build"`   // default $INIX_SWIFT_BUILD: the patched SwiftPM driver (package PIF)
	HostSwiftBin   string   `json:"host_swift_bin"`
	BitcodeStrip   string   `json:"bitcode_strip"`
	XcodeVersion   string   `json:"xcode_version_plist"`
	PackagesDir    string   `json:"packages_dir"` // default <work>/pkgs: remote package pins, fetched with git only
	ReadOnly       []string `json:"read_only"`    // more directories the sandboxed build may read (what the SDK bundle's symlinks point at)
	P12File        string   `json:"p12_file"`     // sign stage pass-through (ipa_dir); absent: ad hoc
	P12Password    string   `json:"p12_password_file"`
	Profile        string   `json:"provisioning_profile"`
	Entitlements   string   `json:"entitlements"`
	Downloads      string   `json:"downloads"`       // default $INIX_DOWNLOADS
	Work           string   `json:"work"`            // default $INIX_WORK
	ViraptorActool string   `json:"viraptor_actool"` // default $INIX_VIRAPTOR_ACTOOL
	Rcodesign      string   `json:"rcodesign"`       // default $INIX_RCODESIGN; used when ipa_dir is set
	IPADir         string   `json:"ipa_dir"`         // set: also run package and sign, leaving a signed .ipa here
	Method         string   `json:"method"`
	LaunchCheck    string   `json:"launch_check"`   // INIX-607: warn (default), strict or off: scripts/launch-static/check.py verdict on the product and the signed .ipa
	LaunchHostOS   string   `json:"launch_host_os"` // INIX-610: the host OS version the launch check judges against; default the SDK version
	HarnessPart    string   `json:"harness_part"`   // 13.INIX-905, ios-ipados-lab only: K/2 builds only the targets of part K of scripts/ios-lab/run.py (default every target)
}

var hostOSPattern = regexp.MustCompile(`^[0-9]+(\.[0-9]+){0,2}$`)

// launchHostOS validates launch_host_os (INIX-610): empty, or a version such as 26.5.
func launchHostOS(v string) error {
	if v != "" && !hostOSPattern.MatchString(v) {
		return usagef("launch_host_os must be a version such as 26.5, got %q", v)
	}
	return nil
}

// launchArgs adds the mode and host OS options of check.py verdict (INIX-610).
func launchArgs(v []string, lc, hostOS string) []string {
	if lc == "strict" {
		v = append(v, "--strict")
	}
	if hostOS != "" {
		v = append(v, "--os", hostOS)
	}
	return v
}

// launchCheck validates the launch_check field of a build or sign request (INIX-607); empty means warn.
func launchCheck(v string) (string, error) {
	switch v {
	case "":
		return "warn", nil
	case "warn", "strict", "off":
		return v, nil
	}
	return "", usagef("launch_check must be warn, strict or off, got %q", v)
}

// labPartFirst names, for each part of scripts/ios-lab/run.py (its PARTS), the target whose spec.json the part leaves. It must match PARTS there: scripts/ci/selftest_heavy_split.py checks it.
var labPartFirst = []string{"device", "simulator"}

// labPart validates harness_part (13.INIX-905) and returns the target of its spec.json: "device" when the request names no part, so that a build without a part is as before.
func labPart(v string) (string, error) {
	if v == "" {
		return "device", nil
	}
	m := regexp.MustCompile(`^([0-9]+)/([0-9]+)$`).FindStringSubmatch(v)
	if m == nil || m[2] != strconv.Itoa(len(labPartFirst)) {
		return "", usagef("harness_part must be K/%d, got %q", len(labPartFirst), v)
	}
	k, _ := strconv.Atoi(m[1])
	if k < 1 || k > len(labPartFirst) {
		return "", usagef("harness_part must be K/%d with 1 <= K <= %d, got %q", len(labPartFirst), len(labPartFirst), v)
	}
	return labPartFirst[k-1], nil
}

// buildRecipes names the Linux build script of each project it knows. Any other project, including a generic .xcodeproj, is refused (gap G5).
var buildRecipes = map[string]func(r *buildReq, work, evidence string) ([]string, string){
	"ios-ipados-lab": func(r *buildReq, work, evidence string) ([]string, string) {
		argv := []string{"python3", "scripts/ios-lab/run.py", "--downloads", r.Downloads, "--work", work, "--repo", ".", "--out", evidence}
		if r.ViraptorActool != "" {
			argv = append(argv, "--viraptor-actool", r.ViraptorActool)
		}
		if r.Rcodesign != "" { // the harness signs ad hoc as part of the build record (11.INIX-548); without it the harness takes $INIX_RCODESIGN or rcodesign on PATH
			argv = append(argv, "--rcodesign", r.Rcodesign)
		}
		first, _ := labPart(r.HarnessPart) // planBuild checked it
		if r.HarnessPart != "" {
			argv = append(argv, "--part", r.HarnessPart)
		}
		return argv, filepath.Join(work, "out", first, "spec.json")
	},
}

// xcodePlatforms are the platforms of the generic .xcodeproj and .xcworkspace recipe (build_project.py PLATFORMS); ipaPlatforms may set ipa_dir.
var xcodePlatforms = []string{"ios", "ios-simulator", "macos", "tvos", "tvos-simulator", "watchos", "watchos-simulator", "visionos", "visionos-simulator"}
var ipaPlatforms = map[string]bool{"ios": true, "tvos": true}

func isXcodeContainer(p string) bool {
	ext := filepath.Ext(strings.TrimRight(p, "/"))
	return ext == ".xcodeproj" || ext == ".xcworkspace"
}

func planBuild(raw []byte, base string) (*plan, error) {
	var r buildReq
	if err := strict(raw, &r); err != nil {
		return nil, err
	}
	if err := need("project", r.Project, "platform", r.Platform); err != nil {
		return nil, err
	}
	if err := r.checkSigning(); err != nil {
		return nil, err
	}
	if isXcodeContainer(r.Project) {
		return planXcodeBuild(&r, base)
	}
	if r.Scheme != "" || r.Target != "" || r.Configuration != "" {
		return nil, usagef("scheme, target and configuration are for an .xcodeproj or .xcworkspace project, not %q", r.Project)
	}
	if r.Platform != "ios" {
		return nil, usagef("platform %q has no build recipe yet (ios only)", r.Platform)
	}
	recipe, ok := buildRecipes[filepath.Base(resolve(base, r.Project))]
	if !ok {
		return nil, usagef("no Linux build recipe for project %q (known: ios-ipados-lab, or any .xcodeproj or .xcworkspace)", r.Project)
	}
	r.Downloads = resolve(base, orEnv(r.Downloads, "INIX_DOWNLOADS"))
	r.Work = resolve(base, orEnv(r.Work, "INIX_WORK"))
	r.ViraptorActool = resolve(base, orEnv(r.ViraptorActool, "INIX_VIRAPTOR_ACTOOL"))
	if err := need("downloads (or INIX_DOWNLOADS)", r.Downloads, "work (or INIX_WORK)", r.Work); err != nil {
		return nil, err
	}
	lc, err := launchCheck(r.LaunchCheck)
	if err != nil {
		return nil, err
	}
	if err := launchHostOS(r.LaunchHostOS); err != nil {
		return nil, err
	}
	first, err := labPart(r.HarnessPart)
	if err != nil {
		return nil, err
	}
	if first != "device" && (lc != "off" || r.IPADir != "") { // the launch check reads the device product and the .ipa is the device bundle
		return nil, usagef("harness_part %q builds no device product: set launch_check to off and give no ipa_dir", r.HarnessPart)
	}
	name := "inix-build" // run.py deletes its work directory first, so two parts that run in one job each get their own
	if r.HarnessPart != "" {
		name += "-" + first
	}
	work := filepath.Join(r.Work, name)
	argv, spec := recipe(&r, work, work+".json")
	p := &plan{steps: [][]string{argv}, outputs: map[string]string{"spec": spec, "evidence": work + ".json"}}
	if lc != "off" {
		// INIX-610: run.py reports its signed products in product.json; the check reads the device product against the SDKs the recipe built with
		ls := filepath.Join(work, "launch-static.json")
		v := []string{"python3", "scripts/launch-static/check.py", "verdict", "--product-json", filepath.Join(work, "product.json"),
			"--xcode-sdks", filepath.Join(r.Downloads, "xcode-27-cirrus", "sdks"), "--out", ls}
		p.steps = append(p.steps, launchArgs(v, lc, r.LaunchHostOS))
		p.outputs["launch_static"] = ls
		p.outputs["product"] = filepath.Join(work, "product.json")
	}
	if r.IPADir != "" {
		rc := orEnv(r.Rcodesign, "INIX_RCODESIGN")
		if err := need("rcodesign (or INIX_RCODESIGN)", rc); err != nil {
			return nil, err
		}
		ipaDir := resolve(base, r.IPADir)
		unsigned := filepath.Join(ipaDir, "unsigned")
		sign := map[string]any{"schema": "sign-request-v1", "ipa": filepath.Join(unsigned, "IOSLab.ipa"), "out": filepath.Join(ipaDir, "IOSLab.ipa"), "rcodesign": rc, "launch_check": lc, "launch_host_os": r.LaunchHostOS}
		r.addSigning(sign, base)
		p.then = []followUp{
			{stage: "package", req: map[string]any{"schema": "package-request-v1", "spec": spec, "out_dir": unsigned, "method": r.Method}},
			{stage: "sign", req: sign},
		}
	}
	return p, nil
}

// signing maps the sign stage fields of the request to their values.
func (r *buildReq) signing() map[string]string {
	return map[string]string{"p12_file": r.P12File, "p12_password_file": r.P12Password, "provisioning_profile": r.Profile, "entitlements": r.Entitlements}
}

// addSigning passes the signing files of the build request to a sign request.
func (r *buildReq) addSigning(sign map[string]any, base string) {
	for k, v := range r.signing() {
		if v != "" {
			sign[k] = resolve(base, v)
		}
	}
}

// checkSigning refuses signing files that no stage would read: only the .ipa is signed with them.
func (r *buildReq) checkSigning() error {
	if r.IPADir != "" {
		return nil
	}
	for _, k := range []string{"p12_file", "p12_password_file", "provisioning_profile", "entitlements"} {
		if r.signing()[k] != "" {
			return usagef("%s needs ipa_dir: only the .ipa is signed with it", k)
		}
	}
	return nil
}

// planXcodeBuild is the generic recipe (3.INIX-555): ingest, plan, to_pif.py, swbuild in sandbox.sh and the ad hoc signature check, all in
// build_project.py; with ipa_dir (device iOS or tvOS) the unsigned .ipa it leaves goes to the sign stage.
func planXcodeBuild(r *buildReq, base string) (*plan, error) {
	if r.HarnessPart != "" {
		return nil, usagef("harness_part is for the ios-ipados-lab recipe, not an .xcodeproj or .xcworkspace project")
	}
	if (r.Scheme == "") == (r.Target == "") {
		return nil, usagef("an .xcodeproj or .xcworkspace build needs exactly one of scheme and target")
	}
	known := false
	for _, p := range xcodePlatforms {
		known = known || p == r.Platform
	}
	if !known {
		return nil, usagef("platform %q is not one of %s", r.Platform, strings.Join(xcodePlatforms, ", "))
	}
	if r.IPADir != "" && !ipaPlatforms[r.Platform] {
		return nil, usagef("ipa_dir is for device builds (ios, tvos), not %s", r.Platform)
	}
	lc, err := launchCheck(r.LaunchCheck)
	if err != nil {
		return nil, err
	}
	if err := launchHostOS(r.LaunchHostOS); err != nil {
		return nil, err
	}
	tools := []struct {
		flag string
		v    *string
		env  string
	}{
		{"swift_sdks", &r.SwiftSDKs, "INIX_SWIFT_SDKS"}, {"developer_dir", &r.DeveloperDir, "INIX_DEVELOPER_DIR"}, {"swbuild", &r.Swbuild, "INIX_SWBUILD"},
		{"swift_build", &r.SwiftBuild, "INIX_SWIFT_BUILD"}, {"host_swift_bin", &r.HostSwiftBin, "INIX_HOST_SWIFT_BIN"}, {"rcodesign", &r.Rcodesign, "INIX_RCODESIGN"},
		{"bitcode_strip", &r.BitcodeStrip, "INIX_BITCODE_STRIP"},
		{"xcode_version_plist", &r.XcodeVersion, "INIX_XCODE_VERSION_PLIST"}, {"work", &r.Work, "INIX_WORK"},
	}
	for _, t := range tools {
		*t.v = resolve(base, orEnv(*t.v, t.env))
		if *t.v == "" {
			return nil, usagef("%s (or %s) is required", t.flag, t.env)
		}
	}
	r.ViraptorActool = resolve(base, orEnv(r.ViraptorActool, "INIX_VIRAPTOR_ACTOOL"))
	work := filepath.Join(r.Work, "xcode-build")
	if r.PackagesDir == "" {
		r.PackagesDir = filepath.Join(r.Work, "pkgs")
	}
	result := filepath.Join(work, "result.json")
	s := []string{"python3", "scripts/xcodeproj-ingest/build_project.py", "--project", resolve(base, r.Project), "--platform", r.Platform,
		"--work", work, "--sdks", r.SwiftSDKs, "--pkgs", resolve(base, r.PackagesDir), "--out", result,
		"--swbuild", r.Swbuild, "--developer-dir", r.DeveloperDir, "--host-swift-bin", r.HostSwiftBin, "--swift-build", r.SwiftBuild,
		"--rcodesign", r.Rcodesign, "--bitcode-strip", r.BitcodeStrip, "--xcode-version-plist", r.XcodeVersion,
		"--launch-check", lc}
	if r.LaunchHostOS != "" {
		s = append(s, "--launch-host-os", r.LaunchHostOS)
	}
	if r.ViraptorActool != "" {
		s = append(s, "--viraptor-actool", r.ViraptorActool)
	}
	for _, o := range [][2]string{{"--scheme", r.Scheme}, {"--target", r.Target}, {"--configuration", r.Configuration}, {"--src-root", resolve(base, r.SrcRoot)}} {
		if o[1] != "" {
			s = append(s, o[0], o[1])
		}
	}
	for _, d := range r.ReadOnly {
		s = append(s, "--ro", resolve(base, d))
	}
	p := &plan{steps: [][]string{s}, outputs: map[string]string{"result": result, "plan": filepath.Join(work, "plan.json"), "signature": filepath.Join(work, "signature.json")}}
	if lc != "off" {
		p.outputs["launch_static"] = filepath.Join(work, "launch-static.json")
	}
	if r.IPADir != "" {
		ipaDir := resolve(base, r.IPADir)
		p.steps[0] = append(p.steps[0], "--ipa-dir", ipaDir)
		rq := map[string]any{"schema": "sign-request-v1", "rcodesign": r.Rcodesign, "launch_check": lc, "swift_sdks": r.SwiftSDKs, "launch_host_os": r.LaunchHostOS}
		r.addSigning(rq, base)
		p.then = []followUp{{stage: "sign", reqFn: func() (map[string]any, error) {
			var res struct {
				UnsignedIPA string `json:"unsigned_ipa"`
			}
			b, err := os.ReadFile(result)
			if err == nil {
				err = json.Unmarshal(b, &res)
			}
			if err != nil || res.UnsignedIPA == "" {
				return nil, fmt.Errorf("build_project.py left no unsigned_ipa in %s", result)
			}
			rq["ipa"], rq["out"] = res.UnsignedIPA, filepath.Join(ipaDir, filepath.Base(res.UnsignedIPA))
			return rq, nil
		}}}
	}
	return p, nil
}

type packageReq struct {
	common
	Spec             string `json:"spec"` // assemble.py app spec
	OutDir           string `json:"out_dir"`
	Method           string `json:"method"`
	WatchStub        string `json:"watch_stub"`
	IOSSDK           string `json:"ios_sdk"`
	WatchIcon        string `json:"watch_icon"`
	WatchContainerID string `json:"watch_container_id"`
	WatchBundleID    string `json:"watch_bundle_id"`
}

func planPackage(raw []byte, base string) (*plan, error) {
	var r packageReq
	if err := strict(raw, &r); err != nil {
		return nil, err
	}
	if err := need("spec", r.Spec, "out_dir", r.OutDir); err != nil {
		return nil, err
	}
	spec, out := resolve(base, r.Spec), resolve(base, r.OutDir)
	b, err := os.ReadFile(spec)
	if err != nil {
		return nil, usagef("%v", err)
	}
	var s struct{ Kind, Name, Platform string }
	if json.Unmarshal(b, &s) != nil || s.Kind != "app" || s.Name == "" {
		return nil, usagef("%s is not an app spec (kind app, with a name)", spec)
	}
	if r.Method == "" {
		r.Method = "development"
	}
	ipa := filepath.Join(out, s.Name+".ipa")
	export := []string{"python3", "scripts/bundle/dist.py", "export-ipa", filepath.Join(out, s.Name+".xcarchive"), out, "--method", r.Method}
	for _, opt := range [][2]string{
		{"--watch-stub", resolve(base, r.WatchStub)}, {"--ios-sdk", resolve(base, r.IOSSDK)},
		{"--watch-icon", resolve(base, r.WatchIcon)}, {"--watch-container-id", r.WatchContainerID}, {"--watch-bundle-id", r.WatchBundleID},
	} {
		if opt[1] == "" {
			continue
		}
		if s.Platform != "watchos" || (r.Method != "app-store" && r.Method != "app-store-connect" && r.Method != "validation") {
			return nil, usagef("%s requires a watchos app and an App Store Connect or validation method", opt[0])
		}
		export = append(export, opt[0], opt[1])
	}
	return &plan{
		steps: [][]string{
			{"python3", "scripts/bundle/dist.py", "xcarchive", spec, out},
			export,
		},
		outputs: map[string]string{"ipa": ipa},
	}, nil
}

type signReq struct {
	common
	IPA           string `json:"ipa"`
	Out           string `json:"out"`
	WatchProfiles string `json:"watch_profiles"`
	Rcodesign     string `json:"rcodesign"`
	P12File       string `json:"p12_file"` // absent: ad hoc signature
	P12Password   string `json:"p12_password_file"`
	Profile       string `json:"provisioning_profile"`
	Entitlements  string `json:"entitlements"`
	LaunchCheck   string `json:"launch_check"`   // INIX-607: warn (default), strict or off
	SwiftSDKs     string `json:"swift_sdks"`     // default $INIX_SWIFT_SDKS: the SDK of the launch check; absent, the check reports unchecked
	LaunchHostOS  string `json:"launch_host_os"` // INIX-610: host OS version to judge against; default the SDK version
}

func planSign(raw []byte, base string) (*plan, error) {
	var r signReq
	if err := strict(raw, &r); err != nil {
		return nil, err
	}
	r.Rcodesign = orEnv(r.Rcodesign, "INIX_RCODESIGN")
	if err := need("ipa", r.IPA, "out", r.Out); err != nil {
		return nil, err
	}
	if r.WatchProfiles != "" {
		if err := need("p12_file", r.P12File, "p12_password_file", r.P12Password); err != nil {
			return nil, err
		}
		if r.Profile != "" || r.Entitlements != "" {
			return nil, usagef("watch_profiles supplies the store profiles for all bundles and cannot be combined with provisioning_profile or entitlements")
		}
	} else if err := need("rcodesign (or INIX_RCODESIGN)", r.Rcodesign); err != nil {
		return nil, err
	}
	if _, err := os.Stat(resolve(base, r.IPA)); err != nil {
		return nil, usagef("%v", err)
	}
	out := resolve(base, r.Out)
	if err := os.MkdirAll(filepath.Dir(out), 0o755); err != nil {
		return nil, usagef("%v", err)
	}
	s := []string{"python3", "scripts/signing/sign_ipa.py"}
	if r.Rcodesign != "" {
		s = append(s, "--rcodesign", resolve(base, r.Rcodesign))
	}
	if r.WatchProfiles != "" {
		s = append(s, "--watch-profiles", resolve(base, r.WatchProfiles))
	}
	for _, o := range [][2]string{{"--p12-file", r.P12File}, {"--p12-password-file", r.P12Password}, {"--profile", r.Profile}, {"--entitlements", r.Entitlements}} {
		if o[1] != "" {
			s = append(s, o[0], resolve(base, o[1]))
		}
	}
	lc, err := launchCheck(r.LaunchCheck)
	if err != nil {
		return nil, err
	}
	if err := launchHostOS(r.LaunchHostOS); err != nil {
		return nil, err
	}
	p := &plan{steps: [][]string{append(s, resolve(base, r.IPA), out)}, outputs: map[string]string{"ipa": out}}
	if lc != "off" {
		// INIX-607: the static launch check of the signed .ipa (profile, team and entitlements are only final here); a static result, never a runtime pass
		ls := out + ".launch-static.json"
		v := []string{"python3", "scripts/launch-static/check.py", "verdict", out, "--out", ls}
		if sdks := resolve(base, orEnv(r.SwiftSDKs, "INIX_SWIFT_SDKS")); sdks != "" {
			v = append(v, "--swift-sdks", sdks)
		}
		p.steps = append(p.steps, launchArgs(v, lc, r.LaunchHostOS))
		p.outputs["launch_static"] = ls
	}
	return p, nil
}

type distributeReq struct {
	common
	Dir      string `json:"dir"` // build_artefacts.py output: manifest.json and the artefacts
	BundleID string `json:"bundle_id"`
	Timeout  int    `json:"timeout_s"`
	Interval int    `json:"interval_s"`
}

func planDistribute(raw []byte, base string) (*plan, error) {
	var r distributeReq
	if err := strict(raw, &r); err != nil {
		return nil, err
	}
	if err := need("dir", r.Dir); err != nil {
		return nil, err
	}
	dir := resolve(base, r.Dir)
	if _, err := os.Stat(filepath.Join(dir, "manifest.json")); err != nil {
		return nil, usagef("%v", err)
	}
	s := []string{"python3", "scripts/asc-upload/owner_upload.py", "--out", dir}
	if r.BundleID != "" {
		s = append(s, "--bundle-id", r.BundleID)
	}
	if r.Timeout > 0 {
		s = append(s, "--timeout", strconv.Itoa(r.Timeout))
	}
	if r.Interval > 0 {
		s = append(s, "--interval", strconv.Itoa(r.Interval))
	}
	return &plan{steps: [][]string{s}, outputs: map[string]string{"results": filepath.Join(dir, "results.json")}}, nil
}
