package internal

import (
	"encoding/json"
	"fmt"
	"inix/inix/internal/container"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"text/tabwriter"
)

const (
	DoctorStatusOK              = "ok"
	DoctorStatusMissing         = "missing"
	DoctorStatusOptionalMissing = "optional-missing"
	DoctorStatusContainer       = "in-container"

	DoctorModeAuto      = "auto"
	DoctorModeContainer = "container"
	DoctorModeNative    = "native"
)

// ValidDoctorComponents lists the accepted values for `inix doctor --component`.
var ValidDoctorComponents = []string{"all", "swift", "dxrun", "launchd", "metal"}

// ValidDoctorModes lists the accepted values for `inix doctor --mode`.
var ValidDoctorModes = []string{DoctorModeAuto, DoctorModeContainer, DoctorModeNative}

// DoctorOptions configures a `inix doctor` inspection run.
type DoctorOptions struct {
	Root      string
	Component string
	Mode      string
	Getenv    func(string) string
	LookPath  func(string) (string, error)
}

// DoctorCheck represents a single inspected dependency or runtime artefact.
type DoctorCheck struct {
	Name     string `json:"name"`
	Group    string `json:"group"`
	Status   string `json:"status"`
	Required bool   `json:"required"`
	Path     string `json:"path,omitempty"`
	Detail   string `json:"detail,omitempty"`
	Hint     string `json:"hint,omitempty"`
}

// DoctorReport is the full structured result of `inix doctor`.
type DoctorReport struct {
	Root      string        `json:"root"`
	Component string        `json:"component"`
	Mode      string        `json:"mode"`
	OK        bool          `json:"ok"`
	Checks    []DoctorCheck `json:"checks"`
	Hints     []string      `json:"hints,omitempty"`
}

// IsValidDoctorComponent reports whether c is a supported --component value.
func IsValidDoctorComponent(c string) bool {
	for _, v := range ValidDoctorComponents {
		if c == v {
			return true
		}
	}
	return false
}

// IsValidDoctorMode reports whether m is a supported --mode value.
func IsValidDoctorMode(m string) bool {
	for _, v := range ValidDoctorModes {
		if m == v {
			return true
		}
	}
	return false
}

// RunDoctor inspects the local iNIX installation and environment variables.
func RunDoctor(opts DoctorOptions) (DoctorReport, error) {
	return runDoctor(opts, runtime.GOOS, runtime.GOARCH)
}

func runDoctor(opts DoctorOptions, goos, goarch string) (DoctorReport, error) {
	comp := strings.TrimSpace(opts.Component)
	if comp == "" {
		comp = "all"
	}
	if !IsValidDoctorComponent(comp) {
		return DoctorReport{}, fmt.Errorf("unknown component %q (expected one of: %s)", comp, strings.Join(ValidDoctorComponents, ", "))
	}

	rawMode := strings.TrimSpace(opts.Mode)
	if rawMode == "" {
		rawMode = DoctorModeAuto
	}
	if !IsValidDoctorMode(rawMode) {
		return DoctorReport{}, fmt.Errorf("unknown mode %q (expected one of: %s)", rawMode, strings.Join(ValidDoctorModes, ", "))
	}

	getenv := opts.Getenv
	if getenv == nil {
		getenv = os.Getenv
	}
	lookPath := opts.LookPath
	if lookPath == nil {
		lookPath = exec.LookPath
	}

	root := container.ResolveRoot(opts.Root, getenv)

	env := doctorEnv{
		root:     root,
		getenv:   getenv,
		lookPath: lookPath,
	}

	mode := env.resolveMode(rawMode, comp)

	var checks []DoctorCheck

	includeSwift := comp == "all" || comp == "swift"
	includeDxrun := comp == "all" || comp == "dxrun" || comp == "launchd"
	includeLaunchd := comp == "all" || comp == "launchd"
	includeMetal := comp == "all" || comp == "metal"

	if mode == DoctorModeContainer && comp != "metal" {
		checks = append(checks, env.checkContainerRuntime())
	}

	if includeSwift {
		checks = append(checks,
			env.adaptToolForMode(env.checkSwift(), mode),
			env.adaptToolForMode(env.checkLLVMTool("clang", "INIX_CLANG"), mode),
			env.adaptToolForMode(env.checkLLVMTool("ld64.lld", "INIX_LD64_LLD"), mode),
			env.adaptToolForMode(env.checkRcodesign(), mode),
		)
	}
	// DXTRAP explicitly selects the QEMU plugin even on a native host.
	// INIX_DXTRAP just names an available plugin and does not select it.
	nativeARM := mode == DoctorModeNative && goos == "linux" && goarch == "arm64" && getenv("DXTRAP") == ""
	if includeDxrun {
		check := env.adaptToolForMode(env.checkDxrun(), mode)
		if nativeARM && check.Status == DoctorStatusOK {
			check.Detail = "native Linux arm64"
		}
		checks = append(checks, check)
		if !nativeARM {
			checks = append(checks, env.adaptToolForMode(env.checkQemu(), mode))
		}
	}
	if includeLaunchd {
		checks = append(checks, env.adaptToolForMode(env.checkMachbroker(), mode))
	}
	if includeDxrun && !nativeARM {
		checks = append(checks, env.adaptToolForMode(env.checkDxtrap(), mode))
	}

	if includeSwift {
		checks = append(checks,
			env.checkSDK("MacOSX.sdk", "MacOSX", "INIX_SDK_MACOSX"),
			env.checkSDK("iPhoneOS.sdk", "iPhoneOS", "INIX_SDK_IPHONEOS"),
			env.checkSDK("iPhoneSimulator.sdk", "iPhoneSimulator", "INIX_SDK_IPHONESIMULATOR"),
			env.checkVersionPlist(),
		)
	}

	if includeDxrun {
		checks = append(checks, env.checkDxroot())
	}

	if includeLaunchd {
		checks = append(checks, env.checkSimroot())
	}

	if mode == DoctorModeContainer && comp != "metal" {
		checks = append(checks, env.checkAppleRootEnv())
	}

	if includeMetal {
		checks = append(checks, env.checkMetal(comp == "metal"))
	}

	ok := true
	hintSet := map[string]struct{}{}
	var hints []string
	for _, c := range checks {
		if c.Required && c.Status != DoctorStatusOK {
			ok = false
		}
		if c.Status != DoctorStatusOK && c.Status != DoctorStatusContainer && c.Hint != "" {
			if _, seen := hintSet[c.Hint]; !seen {
				hintSet[c.Hint] = struct{}{}
				hints = append(hints, c.Hint)
			}
		}
	}

	return DoctorReport{
		Root:      root,
		Component: comp,
		Mode:      mode,
		OK:        ok,
		Checks:    checks,
		Hints:     hints,
	}, nil
}

// FormatDoctorTable renders a DoctorReport as an aligned human-readable table.
func FormatDoctorTable(w io.Writer, rep DoctorReport) error {
	mode := rep.Mode
	if mode == "" {
		mode = DoctorModeNative
	}
	fmt.Fprintf(w, "iNIX doctor (root: %s, component: %s, mode: %s)\n\n", rep.Root, rep.Component, mode)

	tw := tabwriter.NewWriter(w, 0, 0, 2, ' ', 0)
	fmt.Fprintln(tw, "NAME\tGROUP\tSTATUS\tLOCATION / DETAIL")
	for _, c := range rep.Checks {
		loc := c.Path
		if loc == "" {
			loc = c.Detail
		} else if c.Detail != "" {
			loc = fmt.Sprintf("%s (%s)", c.Path, c.Detail)
		}
		fmt.Fprintf(tw, "%s\t%s\t%s\t%s\n", c.Name, c.Group, c.Status, loc)
	}
	if err := tw.Flush(); err != nil {
		return err
	}

	fmt.Fprintln(w)
	if rep.OK {
		if mode == DoctorModeContainer {
			fmt.Fprintln(w, "Status: READY (container mode)")
		} else {
			fmt.Fprintln(w, "Status: OK (all required components are present)")
		}
	} else {
		fmt.Fprintln(w, "Status: MISSING REQUIRED COMPONENTS")
	}

	if len(rep.Hints) > 0 {
		fmt.Fprintln(w, "\nRemediation:")
		for _, h := range rep.Hints {
			fmt.Fprintf(w, "  - %s\n", h)
		}
	}
	return nil
}

// FormatDoctorJSON renders a DoctorReport as indented JSON.
func FormatDoctorJSON(w io.Writer, rep DoctorReport) error {
	b, err := json.MarshalIndent(rep, "", "  ")
	if err != nil {
		return err
	}
	_, err = fmt.Fprintln(w, string(b))
	return err
}

type doctorEnv struct {
	root     string
	getenv   func(string) string
	lookPath func(string) (string, error)
}

const (
	groupContainer = "container"
	groupTools     = "tools"
	groupSDKs      = "sdks"
	groupDxroot    = "darwin-root"
	groupSimroot   = "sim-runtime"
	groupAppleRoot = "apple-root"
	groupMetal     = "metal"

	hintPullApple        = "Run 'inix pull <user@host>' or 'inix pull <archive>' to import Apple SDKs and runtimes."
	hintContainerRuntime = "Install Docker or Podman to run iNIX builds via 'inix run'."
)

func (e doctorEnv) resolveMode(requested, comp string) string {
	if requested == DoctorModeContainer || requested == DoctorModeNative {
		return requested
	}
	if strings.TrimSpace(e.getenv("INIX_IN_CONTAINER")) == "1" {
		return DoctorModeNative
	}
	if comp == "metal" {
		return DoctorModeNative
	}
	hasSwift := e.checkSwift().Status == DoctorStatusOK
	hasDxrun := e.checkDxrun().Status == DoctorStatusOK
	if comp == "dxrun" && hasDxrun {
		return DoctorModeNative
	}
	if hasSwift && hasDxrun {
		return DoctorModeNative
	}
	if comp == "swift" {
		hasClang := e.checkLLVMTool("clang", "INIX_CLANG").Status == DoctorStatusOK
		hasLLD := e.checkLLVMTool("ld64.lld", "INIX_LD64_LLD").Status == DoctorStatusOK
		hasRcodesign := e.checkRcodesign().Status == DoctorStatusOK
		if hasSwift && hasClang && hasLLD && hasRcodesign {
			return DoctorModeNative
		}
	}
	return DoctorModeContainer
}

func (e doctorEnv) adaptToolForMode(c DoctorCheck, mode string) DoctorCheck {
	if mode != DoctorModeContainer || c.Status == DoctorStatusOK {
		return c
	}
	c.Status = DoctorStatusContainer
	c.Required = false
	c.Detail = "provided by container image"
	c.Hint = ""
	return c
}

func (e doctorEnv) checkContainerRuntime() DoctorCheck {
	if explicit := strings.ToLower(strings.TrimSpace(e.getenv("INIX_CONTAINER_RUNTIME"))); explicit == "docker" || explicit == "podman" {
		if p, err := e.lookPath(explicit); err == nil && p != "" {
			return DoctorCheck{
				Name:     "container-runtime",
				Group:    groupContainer,
				Status:   DoctorStatusOK,
				Required: true,
				Path:     p,
				Detail:   explicit,
			}
		}
		return DoctorCheck{
			Name:     "container-runtime",
			Group:    groupContainer,
			Status:   DoctorStatusMissing,
			Required: true,
			Detail:   fmt.Sprintf("INIX_CONTAINER_RUNTIME=%s not found on PATH", explicit),
			Hint:     hintContainerRuntime,
		}
	}
	for _, rt := range []string{"docker", "podman"} {
		if p, err := e.lookPath(rt); err == nil && p != "" {
			return DoctorCheck{
				Name:     "container-runtime",
				Group:    groupContainer,
				Status:   DoctorStatusOK,
				Required: true,
				Path:     p,
				Detail:   rt,
			}
		}
	}
	return DoctorCheck{
		Name:     "container-runtime",
		Group:    groupContainer,
		Status:   DoctorStatusMissing,
		Required: true,
		Detail:   "neither docker nor podman found on PATH",
		Hint:     hintContainerRuntime,
	}
}

func (e doctorEnv) checkAppleRootEnv() DoctorCheck {
	envPath := filepath.Join(e.root, "env.sh")
	manifestPath := filepath.Join(e.root, "manifest.json")
	hasEnv := isRegularFile(envPath)
	hasManifest := isRegularFile(manifestPath)
	if hasEnv {
		detail := ""
		if hasManifest {
			detail = "manifest.json present"
		}
		return DoctorCheck{
			Name:     "env.sh",
			Group:    groupAppleRoot,
			Status:   DoctorStatusOK,
			Required: false,
			Path:     envPath,
			Detail:   detail,
		}
	}
	if hasManifest {
		return DoctorCheck{
			Name:     "env.sh",
			Group:    groupAppleRoot,
			Status:   DoctorStatusOptionalMissing,
			Required: false,
			Path:     manifestPath,
			Detail:   "env.sh missing (manifest.json present)",
			Hint:     hintPullApple,
		}
	}
	return DoctorCheck{
		Name:     "env.sh",
		Group:    groupAppleRoot,
		Status:   DoctorStatusOptionalMissing,
		Required: false,
		Detail:   "not found",
		Hint:     hintPullApple,
	}
}

func isRegularFile(p string) bool {
	if p == "" {
		return false
	}
	info, err := os.Stat(p)
	return err == nil && !info.IsDir()
}

func isDir(p string) bool {
	if p == "" {
		return false
	}
	info, err := os.Stat(p)
	return err == nil && info.IsDir()
}

func (e doctorEnv) firstFile(candidates ...string) string {
	for _, p := range candidates {
		if isRegularFile(p) {
			return p
		}
	}
	return ""
}

func (e doctorEnv) firstDir(candidates ...string) string {
	for _, p := range candidates {
		if isDir(p) {
			return p
		}
	}
	return ""
}

func (e doctorEnv) findTool(name string, envFiles []string, envDirVars []string, rootRels []string, allowPath bool) (string, string) {
	for _, v := range envFiles {
		if p := e.getenv(v); p != "" {
			if isRegularFile(p) {
				return p, ""
			}
			return "", fmt.Sprintf("%s=%s not found", v, p)
		}
	}
	for _, v := range envDirVars {
		if d := e.getenv(v); d != "" {
			p := filepath.Join(d, name)
			if isRegularFile(p) {
				return p, ""
			}
		}
	}
	for _, rel := range rootRels {
		p := filepath.Join(e.root, rel)
		if isRegularFile(p) {
			return p, ""
		}
	}
	if allowPath {
		if p, err := e.lookPath(name); err == nil && p != "" {
			return p, ""
		}
	}
	return "", "not found"
}

func (e doctorEnv) checkSwift() DoctorCheck {
	p, detail := e.findTool(
		"swift",
		nil,
		[]string{"INIX_SWIFT_BIN"},
		[]string{
			filepath.Join("swift", "usr", "bin", "swift"),
			filepath.Join("swift", "bin", "swift"),
			filepath.Join("bin", "swift"),
		},
		true,
	)
	return toolResult("swift", p, detail, "Install the Linux Swift toolchain or set INIX_SWIFT_BIN.")
}

func (e doctorEnv) checkLLVMTool(name, directEnv string) DoctorCheck {
	p, detail := e.findTool(
		name,
		[]string{directEnv},
		[]string{"INIX_LLVM_BIN"},
		[]string{
			filepath.Join("llvm", "bin", name),
			filepath.Join("inix", "llvm", "bin", name),
			filepath.Join("bin", name),
		},
		true,
	)
	return toolResult(name, p, detail, fmt.Sprintf("Install LLVM (%s) on PATH or set INIX_LLVM_BIN.", name))
}

func (e doctorEnv) checkRcodesign() DoctorCheck {
	p, detail := e.findTool(
		"rcodesign",
		[]string{"INIX_RCODESIGN"},
		nil,
		[]string{
			filepath.Join("rcodesign", "bin", "rcodesign"),
			filepath.Join("bin", "rcodesign"),
		},
		true,
	)
	return toolResult("rcodesign", p, detail, "Install rcodesign on PATH or set INIX_RCODESIGN.")
}

func (e doctorEnv) checkDxrun() DoctorCheck {
	p, detail := e.findTool(
		"dxrun",
		[]string{"DXRUN", "INIX_DXRUN"}, // Same precedence as darwin-run.
		nil,
		[]string{
			filepath.Join("bin", "dxrun"),
			filepath.Join("dxrun", "dxrun"),
		},
		true,
	)
	return toolResult("dxrun", p, detail, "Build or install dxrun and add it to PATH or set INIX_DXRUN / DXRUN.")
}

func (e doctorEnv) qemuPath() string {
	p, _ := e.findTool(
		"qemu-aarch64",
		[]string{"QEMU"},
		nil,
		[]string{
			filepath.Join("dxqemu", "bin", "qemu-aarch64"),
			filepath.Join("inix", "dxqemu", "bin", "qemu-aarch64"),
			filepath.Join("bin", "qemu-aarch64"),
		},
		true,
	)
	return p
}

func (e doctorEnv) checkQemu() DoctorCheck {
	p, detail := e.findTool(
		"qemu-aarch64",
		[]string{"QEMU"},
		nil,
		[]string{
			filepath.Join("dxqemu", "bin", "qemu-aarch64"),
			filepath.Join("inix", "dxqemu", "bin", "qemu-aarch64"),
			filepath.Join("bin", "qemu-aarch64"),
		},
		true,
	)
	return toolResult("qemu-aarch64", p, detail, "Install iNIX qemu-aarch64 on PATH or set QEMU.")
}

func (e doctorEnv) checkMachbroker() DoctorCheck {
	if p := e.getenv("INIX_MACHBROKER"); p != "" {
		if isRegularFile(p) {
			return toolResult("machbroker", p, "", "")
		}
		return toolResult("machbroker", "", fmt.Sprintf("INIX_MACHBROKER=%s not found", p), "Install machbroker alongside qemu-aarch64 or set INIX_MACHBROKER.")
	}
	var candidates []string
	if q := e.getenv("QEMU"); q != "" {
		candidates = append(candidates, filepath.Join(filepath.Dir(q), "machbroker"))
	}
	candidates = append(candidates,
		filepath.Join(e.root, "dxqemu", "bin", "machbroker"),
		filepath.Join(e.root, "inix", "dxqemu", "bin", "machbroker"),
		filepath.Join(e.root, "bin", "machbroker"),
	)
	if p := e.firstFile(candidates...); p != "" {
		return toolResult("machbroker", p, "", "")
	}
	if p, err := e.lookPath("machbroker"); err == nil && p != "" {
		return toolResult("machbroker", p, "", "")
	}
	return toolResult("machbroker", "", "not found", "Install machbroker alongside qemu-aarch64 or set INIX_MACHBROKER.")
}

func (e doctorEnv) checkDxtrap() DoctorCheck {
	if p := e.getenv("DXTRAP"); p != "" {
		if isRegularFile(p) {
			return toolResult("dxtrap.so", p, "", "")
		}
		return toolResult("dxtrap.so", "", fmt.Sprintf("DXTRAP=%s not found", p), "Set DXTRAP to the QEMU plugin or unset it.")
	}
	if p := e.getenv("INIX_DXTRAP"); p != "" {
		if isRegularFile(p) {
			return toolResult("dxtrap.so", p, "", "")
		}
		return toolResult("dxtrap.so", "", fmt.Sprintf("INIX_DXTRAP=%s not found", p), "Install dxtrap.so under dxqemu/lib or set INIX_DXTRAP.")
	}
	var candidates []string
	if q := e.qemuPath(); q != "" {
		candidates = append(candidates, filepath.Join(filepath.Dir(filepath.Dir(q)), "lib", "dxtrap.so"))
	}
	candidates = append(candidates,
		filepath.Join(e.root, "dxqemu", "lib", "dxtrap.so"),
		filepath.Join(e.root, "inix", "dxqemu", "lib", "dxtrap.so"),
		filepath.Join(e.root, "lib", "dxtrap.so"),
	)
	if p := e.firstFile(candidates...); p != "" {
		return toolResult("dxtrap.so", p, "", "")
	}
	return toolResult("dxtrap.so", "", "not found", "Install dxtrap.so under dxqemu/lib or set INIX_DXTRAP.")
}

func (e doctorEnv) checkSDK(name, platform, envVar string) DoctorCheck {
	if p := e.getenv(envVar); p != "" {
		if isDir(p) {
			return DoctorCheck{Name: name, Group: groupSDKs, Status: DoctorStatusOK, Required: true, Path: p}
		}
		return DoctorCheck{
			Name:     name,
			Group:    groupSDKs,
			Status:   DoctorStatusMissing,
			Required: true,
			Detail:   fmt.Sprintf("%s=%s not found", envVar, p),
			Hint:     hintPullApple,
		}
	}
	relPlatform := filepath.Join("sdks", platform+".platform", "Developer", "SDKs", name)
	p := e.firstDir(
		filepath.Join(e.root, "xcode-inputs", relPlatform),
		filepath.Join(e.root, "xcode", relPlatform),
		filepath.Join(e.root, "inix", "xcode", relPlatform),
		filepath.Join(e.root, relPlatform),
		filepath.Join(e.root, "sdks", name),
		filepath.Join(e.root, "xcode-inputs", "downloads", relPlatform),
	)
	if p != "" {
		return DoctorCheck{Name: name, Group: groupSDKs, Status: DoctorStatusOK, Required: true, Path: p}
	}
	return DoctorCheck{
		Name:     name,
		Group:    groupSDKs,
		Status:   DoctorStatusMissing,
		Required: true,
		Detail:   "not found",
		Hint:     hintPullApple,
	}
}

func (e doctorEnv) checkVersionPlist() DoctorCheck {
	var candidates []string
	// If any SDK env var is set and sits under <xcode>/sdks/<Platform>.platform/Developer/SDKs/<SDK>, check <xcode>/meta/version.plist.
	for _, envVar := range []string{"INIX_SDK_MACOSX", "INIX_SDK_IPHONEOS", "INIX_SDK_IPHONESIMULATOR"} {
		if sdkPath := e.getenv(envVar); sdkPath != "" {
			// <xcode>/sdks/<Platform>.platform/Developer/SDKs/<Name>.sdk -> 5 levels up is <xcode>
			xcodeDir := filepath.Dir(filepath.Dir(filepath.Dir(filepath.Dir(filepath.Dir(sdkPath)))))
			candidates = append(candidates,
				filepath.Join(xcodeDir, "meta", "version.plist"),
				filepath.Join(xcodeDir, "Contents", "version.plist"),
			)
		}
	}
	candidates = append(candidates,
		filepath.Join(e.root, "xcode-inputs", "meta", "version.plist"),
		filepath.Join(e.root, "xcode", "meta", "version.plist"),
		filepath.Join(e.root, "inix", "xcode", "meta", "version.plist"),
		filepath.Join(e.root, "meta", "version.plist"),
		filepath.Join(e.root, "xcode", "Contents", "version.plist"),
		filepath.Join(e.root, "xcode-inputs", "downloads", "meta", "version.plist"),
	)
	if p := e.firstFile(candidates...); p != "" {
		return DoctorCheck{Name: "version.plist", Group: groupSDKs, Status: DoctorStatusOK, Required: true, Path: p}
	}
	return DoctorCheck{
		Name:     "version.plist",
		Group:    groupSDKs,
		Status:   DoctorStatusMissing,
		Required: true,
		Detail:   "not found",
		Hint:     hintPullApple,
	}
}

func (e doctorEnv) checkDxroot() DoctorCheck {
	dir := e.getenv("DXROOT")
	if dir == "" {
		dir = e.firstDir(
			filepath.Join(e.root, "dxroot"),
			filepath.Join(e.root, "inix", "dxroot"),
		)
	}
	if dir == "" {
		return DoctorCheck{
			Name:     "DXROOT",
			Group:    groupDxroot,
			Status:   DoctorStatusMissing,
			Required: true,
			Detail:   "not found",
			Hint:     hintPullApple,
		}
	}
	if !isDir(dir) {
		return DoctorCheck{
			Name:     "DXROOT",
			Group:    groupDxroot,
			Status:   DoctorStatusMissing,
			Required: true,
			Detail:   fmt.Sprintf("DXROOT=%s not found", dir),
			Hint:     hintPullApple,
		}
	}
	marker := filepath.Join(dir, ".inix-dxroot")
	if !isRegularFile(marker) {
		return DoctorCheck{
			Name:     "DXROOT",
			Group:    groupDxroot,
			Status:   DoctorStatusMissing,
			Required: true,
			Path:     dir,
			Detail:   ".inix-dxroot marker missing",
			Hint:     hintPullApple,
		}
	}
	if c, bad := unpatchedCacheCheck("DXROOT", groupDxroot, marker, filepath.Join(dir, "System", "Library", "dyld"), "dyld_shared_cache_arm64e"); bad {
		return c
	}
	return DoctorCheck{
		Name:     "DXROOT",
		Group:    groupDxroot,
		Status:   DoctorStatusOK,
		Required: true,
		Path:     dir,
	}
}

// unpatchedCacheCheck reports a root of `inix pull` whose dyld shared cache was not patched. The
// ready marker of such a root holds a schema line. Roots that CI builds are patched before they
// are published and have no such line, so they are not checked here.
func unpatchedCacheCheck(name, group, marker, cacheDir, cacheName string) (DoctorCheck, bool) {
	body, err := os.ReadFile(marker)
	if err != nil || !strings.Contains(string(body), "\nschema ") {
		return DoctorCheck{}, false
	}
	cache := filepath.Join(cacheDir, cacheName)
	if !isRegularFile(cache) || isRegularFile(filepath.Join(cacheDir, ".inix-patched")) {
		return DoctorCheck{}, false
	}
	return DoctorCheck{
		Name:     name,
		Group:    group,
		Status:   DoctorStatusMissing,
		Required: true,
		Path:     cache,
		Detail:   "the dyld shared cache is not patched",
		Hint:     "Run 'inix pull' again without --skip-patch. It needs python3 with numpy.",
	}, true
}

func (e doctorEnv) checkSimroot() DoctorCheck {
	simHome := e.getenv("SIMROOT_HOME")
	simRoot := e.getenv("SIMROOT")

	if simHome == "" && simRoot != "" {
		// Derive SIMROOT_HOME if SIMROOT points to <home>/Runtime.simruntime/Contents/Resources/RuntimeRoot or <home>/RuntimeRoot.
		cleaned := filepath.Clean(simRoot)
		suffix := filepath.Join("Runtime.simruntime", "Contents", "Resources", "RuntimeRoot")
		if strings.HasSuffix(cleaned, string(filepath.Separator)+suffix) {
			simHome = strings.TrimSuffix(cleaned, string(filepath.Separator)+suffix)
		} else if filepath.Base(cleaned) == "RuntimeRoot" {
			simHome = filepath.Dir(cleaned)
		}
	}
	if simHome == "" {
		simHome = e.firstDir(
			filepath.Join(e.root, "simroot"),
			filepath.Join(e.root, "inix", "simroot"),
		)
	}

	if simHome == "" {
		return DoctorCheck{
			Name:     "SIMROOT",
			Group:    groupSimroot,
			Status:   DoctorStatusMissing,
			Required: true,
			Detail:   "not found",
			Hint:     hintPullApple,
		}
	}
	if !isDir(simHome) {
		return DoctorCheck{
			Name:     "SIMROOT",
			Group:    groupSimroot,
			Status:   DoctorStatusMissing,
			Required: true,
			Detail:   fmt.Sprintf("SIMROOT_HOME=%s not found", simHome),
			Hint:     hintPullApple,
		}
	}

	marker := filepath.Join(simHome, ".inix-simroot")
	if !isRegularFile(marker) {
		return DoctorCheck{
			Name:     "SIMROOT",
			Group:    groupSimroot,
			Status:   DoctorStatusMissing,
			Required: true,
			Path:     simHome,
			Detail:   ".inix-simroot marker missing",
			Hint:     hintPullApple,
		}
	}

	runtimeRoot := simRoot
	if runtimeRoot == "" {
		runtimeRoot = e.firstDir(
			filepath.Join(simHome, "Runtime.simruntime", "Contents", "Resources", "RuntimeRoot"),
			filepath.Join(simHome, "RuntimeRoot"),
		)
	}
	if runtimeRoot == "" || !isDir(runtimeRoot) {
		return DoctorCheck{
			Name:     "SIMROOT",
			Group:    groupSimroot,
			Status:   DoctorStatusMissing,
			Required: true,
			Path:     simHome,
			Detail:   "RuntimeRoot not found",
			Hint:     hintPullApple,
		}
	}

	if c, bad := unpatchedCacheCheck("SIMROOT", groupSimroot, marker, filepath.Join(runtimeRoot, "System", "Library", "Caches", "com.apple.dyld"), "dyld_sim_shared_cache_arm64"); bad {
		return c
	}
	return DoctorCheck{
		Name:     "SIMROOT",
		Group:    groupSimroot,
		Status:   DoctorStatusOK,
		Required: true,
		Path:     runtimeRoot,
	}
}

func (e doctorEnv) checkMetal(required bool) DoctorCheck {
	statusMissing := DoctorStatusOptionalMissing
	if required {
		statusMissing = DoctorStatusMissing
	}
	hint := "Optional: set INIX_DEVELOPER_DIR (with usr/bin/metal), INIX_METAL_ROOT, or install the native Metal toolchain on PATH to compile Metal shaders."
	if required {
		hint = "Set INIX_DEVELOPER_DIR (with usr/bin/metal), INIX_METAL_ROOT, or install the native Metal toolchain on PATH to compile Metal shaders."
	}

	if devDir := e.getenv("INIX_DEVELOPER_DIR"); devDir != "" {
		if p := e.firstFile(filepath.Join(devDir, "usr", "bin", "metal")); p != "" {
			return DoctorCheck{Name: "metal", Group: groupMetal, Status: DoctorStatusOK, Required: required, Path: p}
		}
	}

	if metalRoot := e.getenv("INIX_METAL_ROOT"); metalRoot != "" {
		if isDir(metalRoot) {
			return DoctorCheck{Name: "metal", Group: groupMetal, Status: DoctorStatusOK, Required: required, Path: metalRoot}
		}
		return DoctorCheck{
			Name:     "metal",
			Group:    groupMetal,
			Status:   statusMissing,
			Required: required,
			Detail:   fmt.Sprintf("INIX_METAL_ROOT=%s not found", metalRoot),
			Hint:     hint,
		}
	}

	if d := e.firstDir(
		filepath.Join(e.root, "metal"),
	); d != "" {
		return DoctorCheck{Name: "metal", Group: groupMetal, Status: DoctorStatusOK, Required: required, Path: d}
	}

	if p := e.firstFile(filepath.Join(e.root, "bin", "metal")); p != "" {
		return DoctorCheck{Name: "metal", Group: groupMetal, Status: DoctorStatusOK, Required: required, Path: p}
	}

	if p, err := e.lookPath("metal"); err == nil && p != "" {
		return DoctorCheck{Name: "metal", Group: groupMetal, Status: DoctorStatusOK, Required: required, Path: p}
	}

	return DoctorCheck{
		Name:     "metal",
		Group:    groupMetal,
		Status:   statusMissing,
		Required: required,
		Detail:   "not configured",
		Hint:     hint,
	}
}

func toolResult(name, path, detail, hint string) DoctorCheck {
	if path != "" {
		return DoctorCheck{
			Name:     name,
			Group:    groupTools,
			Status:   DoctorStatusOK,
			Required: true,
			Path:     path,
		}
	}
	return DoctorCheck{
		Name:     name,
		Group:    groupTools,
		Status:   DoctorStatusMissing,
		Required: true,
		Detail:   detail,
		Hint:     hint,
	}
}
