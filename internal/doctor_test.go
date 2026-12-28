package internal

import (
	"bytes"
	"encoding/json"
	"errors"
	"inix/inix/internal/container"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func touchFile(t *testing.T, p, body string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(p, []byte(body), 0o755); err != nil {
		t.Fatal(err)
	}
}

func makeDir(t *testing.T, p string) {
	t.Helper()
	if err := os.MkdirAll(p, 0o755); err != nil {
		t.Fatal(err)
	}
}

func mapGetenv(m map[string]string) func(string) string {
	return func(k string) string { return m[k] }
}

func noLookPath(string) (string, error) {
	return "", errors.New("not in PATH")
}

func populateCompleteRoot(t *testing.T, root string) {
	t.Helper()
	touchFile(t, filepath.Join(root, "swift", "usr", "bin", "swift"), "")
	touchFile(t, filepath.Join(root, "llvm", "bin", "clang"), "")
	touchFile(t, filepath.Join(root, "llvm", "bin", "ld64.lld"), "")
	touchFile(t, filepath.Join(root, "rcodesign", "bin", "rcodesign"), "")
	touchFile(t, filepath.Join(root, "bin", "dxrun"), "")
	touchFile(t, filepath.Join(root, "dxqemu", "bin", "qemu-aarch64"), "")
	touchFile(t, filepath.Join(root, "dxqemu", "bin", "machbroker"), "")
	touchFile(t, filepath.Join(root, "dxqemu", "lib", "dxtrap.so"), "")

	for _, p := range []string{"MacOSX", "iPhoneOS", "iPhoneSimulator"} {
		makeDir(t, filepath.Join(root, "xcode", "sdks", p+".platform", "Developer", "SDKs", p+".sdk"))
	}
	touchFile(t, filepath.Join(root, "xcode", "meta", "version.plist"), "<plist/>")

	touchFile(t, filepath.Join(root, "dxroot", ".inix-dxroot"), "app Xcode.app\n")
	touchFile(t, filepath.Join(root, "simroot", ".inix-simroot"), "runtime 27.0\n")
	makeDir(t, filepath.Join(root, "simroot", "Runtime.simruntime", "Contents", "Resources", "RuntimeRoot"))
}

func checkByName(t *testing.T, rep DoctorReport, name string) DoctorCheck {
	t.Helper()
	for _, c := range rep.Checks {
		if c.Name == name {
			return c
		}
	}
	t.Fatalf("check %q not found in report %+v", name, rep.Checks)
	return DoctorCheck{}
}

func TestRunDoctorCompleteTree(t *testing.T) {
	root := t.TempDir()
	populateCompleteRoot(t, root)

	rep, err := runDoctor(DoctorOptions{
		Root:      root,
		Component: "all",
		Getenv:    mapGetenv(map[string]string{}),
		LookPath:  noLookPath,
	}, "linux", "amd64")
	if err != nil {
		t.Fatalf("RunDoctor failed: %v", err)
	}
	if !rep.OK {
		t.Fatalf("expected OK report for complete tree, got checks: %+v", rep.Checks)
	}
	if rep.Root != root {
		t.Errorf("expected root %q, got %q", root, rep.Root)
	}

	// Metal is optional in "all" mode, so it should be optional-missing and not fail the report.
	metal := checkByName(t, rep, "metal")
	if metal.Status != DoctorStatusOptionalMissing || metal.Required {
		t.Errorf("expected metal optional-missing and required=false, got %+v", metal)
	}

	for _, name := range []string{
		"swift", "clang", "ld64.lld", "rcodesign", "dxrun", "qemu-aarch64", "machbroker", "dxtrap.so",
		"MacOSX.sdk", "iPhoneOS.sdk", "iPhoneSimulator.sdk", "version.plist", "DXROOT", "SIMROOT",
	} {
		c := checkByName(t, rep, name)
		if c.Status != DoctorStatusOK {
			t.Errorf("expected %s ok, got %+v", name, c)
		}
		if c.Path == "" {
			t.Errorf("expected %s path to be populated", name)
		}
	}
}

func TestRunDoctorPartialAndMissing(t *testing.T) {
	root := t.TempDir()
	// Provide only clang on PATH and DXROOT without marker.
	makeDir(t, filepath.Join(root, "dxroot"))
	makeDir(t, filepath.Join(root, "simroot"))
	touchFile(t, filepath.Join(root, "simroot", ".inix-simroot"), "runtime 27.0\n")

	rep, err := RunDoctor(DoctorOptions{
		Root:      root,
		Component: "all",
		Getenv:    mapGetenv(map[string]string{}),
		LookPath: func(name string) (string, error) {
			if name == "clang" {
				return "/usr/bin/clang", nil
			}
			return "", errors.New("not found")
		},
	})
	if err != nil {
		t.Fatalf("RunDoctor failed: %v", err)
	}
	if rep.OK {
		t.Fatalf("expected OK=false for partial tree")
	}

	clang := checkByName(t, rep, "clang")
	if clang.Status != DoctorStatusOK || clang.Path != "/usr/bin/clang" {
		t.Errorf("expected clang from PATH, got %+v", clang)
	}

	dxroot := checkByName(t, rep, "DXROOT")
	if dxroot.Status != DoctorStatusMissing || !strings.Contains(dxroot.Detail, ".inix-dxroot") {
		t.Errorf("expected DXROOT missing due to marker, got %+v", dxroot)
	}

	simroot := checkByName(t, rep, "SIMROOT")
	if simroot.Status != DoctorStatusMissing || !strings.Contains(simroot.Detail, "RuntimeRoot") {
		t.Errorf("expected SIMROOT missing due to RuntimeRoot, got %+v", simroot)
	}

	foundPullHint := false
	for _, h := range rep.Hints {
		if strings.Contains(h, "inix pull") {
			foundPullHint = true
			break
		}
	}
	if !foundPullHint {
		t.Errorf("expected remediation hint mentioning 'inix pull', got %v", rep.Hints)
	}

	var tableBuf bytes.Buffer
	if err := FormatDoctorTable(&tableBuf, rep); err != nil {
		t.Fatalf("FormatDoctorTable failed: %v", err)
	}
	table := tableBuf.String()
	if !strings.Contains(table, "MISSING REQUIRED COMPONENTS") || !strings.Contains(table, "inix pull") {
		t.Errorf("unexpected table output:\n%s", table)
	}
}

func TestRunDoctorEnvOverrides(t *testing.T) {
	base := t.TempDir()
	emptyRoot := filepath.Join(base, "empty-root")
	makeDir(t, emptyRoot)

	llvmBin := filepath.Join(base, "custom-llvm")
	swiftBin := filepath.Join(base, "custom-swift")
	touchFile(t, filepath.Join(llvmBin, "clang"), "")
	touchFile(t, filepath.Join(llvmBin, "ld64.lld"), "")
	touchFile(t, filepath.Join(swiftBin, "swift"), "")

	rcodesign := filepath.Join(base, "tools", "rcodesign")
	dxrun := filepath.Join(base, "tools", "dxrun")
	qemu := filepath.Join(base, "q", "bin", "qemu-aarch64")
	machbroker := filepath.Join(base, "q", "bin", "machbroker")
	dxtrap := filepath.Join(base, "q", "lib", "dxtrap.so")
	touchFile(t, rcodesign, "")
	touchFile(t, dxrun, "")
	touchFile(t, qemu, "")
	touchFile(t, machbroker, "")
	touchFile(t, dxtrap, "")

	xcode := filepath.Join(base, "xc")
	sdkMac := filepath.Join(xcode, "sdks", "MacOSX.platform", "Developer", "SDKs", "MacOSX.sdk")
	sdkIOS := filepath.Join(xcode, "sdks", "iPhoneOS.platform", "Developer", "SDKs", "iPhoneOS.sdk")
	sdkSim := filepath.Join(xcode, "sdks", "iPhoneSimulator.platform", "Developer", "SDKs", "iPhoneSimulator.sdk")
	makeDir(t, sdkMac)
	makeDir(t, sdkIOS)
	makeDir(t, sdkSim)
	touchFile(t, filepath.Join(xcode, "meta", "version.plist"), "")

	dxroot := filepath.Join(base, "my-dxroot")
	touchFile(t, filepath.Join(dxroot, ".inix-dxroot"), "key test\n")

	simHome := filepath.Join(base, "my-sim")
	simRoot := filepath.Join(simHome, "RuntimeRoot")
	touchFile(t, filepath.Join(simHome, ".inix-simroot"), "key test\n")
	makeDir(t, simRoot)

	devDir := filepath.Join(base, "developer-dir")
	metalBin := filepath.Join(devDir, "usr", "bin", "metal")
	touchFile(t, metalBin, "#!/bin/sh\n")

	env := map[string]string{
		"INIX_LOCAL_ROOT":          emptyRoot,
		"INIX_LLVM_BIN":            llvmBin,
		"INIX_SWIFT_BIN":           swiftBin,
		"INIX_RCODESIGN":           rcodesign,
		"DXRUN":                    dxrun,
		"QEMU":                     qemu,
		"INIX_SDK_MACOSX":          sdkMac,
		"INIX_SDK_IPHONEOS":        sdkIOS,
		"INIX_SDK_IPHONESIMULATOR": sdkSim,
		"DXROOT":                   dxroot,
		"SIMROOT_HOME":             simHome,
		"SIMROOT":                  simRoot,
		"INIX_DEVELOPER_DIR":       devDir,
	}

	rep, err := runDoctor(DoctorOptions{
		Component: "all",
		Getenv:    mapGetenv(env),
		LookPath:  noLookPath,
	}, "linux", "amd64")
	if err != nil {
		t.Fatalf("RunDoctor failed: %v", err)
	}
	if !rep.OK {
		t.Fatalf("expected OK with env overrides, got checks: %+v", rep.Checks)
	}
	if rep.Root != emptyRoot {
		t.Errorf("expected root from INIX_LOCAL_ROOT %q, got %q", emptyRoot, rep.Root)
	}
	if c := checkByName(t, rep, "metal"); c.Status != DoctorStatusOK || c.Path != metalBin {
		t.Errorf("expected metal ok from INIX_DEVELOPER_DIR, got %+v", c)
	}
	if c := checkByName(t, rep, "version.plist"); c.Status != DoctorStatusOK {
		t.Errorf("expected version.plist discovered via SDK env var, got %+v", c)
	}
	if c := checkByName(t, rep, "dxtrap.so"); c.Status != DoctorStatusOK || c.Path != dxtrap {
		t.Errorf("expected dxtrap.so discovered via QEMU sibling lib, got %+v", c)
	}
}

func TestRunDoctorJSONAndComponents(t *testing.T) {
	root := t.TempDir()
	// Only populate swift component; dxrun/launchd/metal are absent.
	touchFile(t, filepath.Join(root, "swift", "usr", "bin", "swift"), "")
	touchFile(t, filepath.Join(root, "llvm", "bin", "clang"), "")
	touchFile(t, filepath.Join(root, "llvm", "bin", "ld64.lld"), "")
	touchFile(t, filepath.Join(root, "rcodesign", "bin", "rcodesign"), "")
	for _, p := range []string{"MacOSX", "iPhoneOS", "iPhoneSimulator"} {
		makeDir(t, filepath.Join(root, "xcode", "sdks", p+".platform", "Developer", "SDKs", p+".sdk"))
	}
	touchFile(t, filepath.Join(root, "xcode", "meta", "version.plist"), "")

	swiftRep, err := RunDoctor(DoctorOptions{
		Root:      root,
		Component: "swift",
		Getenv:    mapGetenv(map[string]string{}),
		LookPath:  noLookPath,
	})
	if err != nil {
		t.Fatalf("RunDoctor swift failed: %v", err)
	}
	if !swiftRep.OK {
		t.Fatalf("expected swift component OK, got %+v", swiftRep.Checks)
	}

	var buf bytes.Buffer
	if err := FormatDoctorJSON(&buf, swiftRep); err != nil {
		t.Fatalf("FormatDoctorJSON failed: %v", err)
	}
	var decoded DoctorReport
	if err := json.Unmarshal(buf.Bytes(), &decoded); err != nil {
		t.Fatalf("invalid JSON output: %v\n%s", err, buf.String())
	}
	if !decoded.OK || decoded.Component != "swift" || len(decoded.Checks) != 8 {
		t.Errorf("unexpected decoded JSON report: %+v", decoded)
	}

	// Explicit --component metal must require metal.
	metalRep, err := RunDoctor(DoctorOptions{
		Root:      root,
		Component: "metal",
		Getenv:    mapGetenv(map[string]string{}),
		LookPath:  noLookPath,
	})
	if err != nil {
		t.Fatalf("RunDoctor metal failed: %v", err)
	}
	if metalRep.OK {
		t.Fatalf("expected --component metal to fail when metal is absent")
	}
	if c := checkByName(t, metalRep, "metal"); c.Status != DoctorStatusMissing || !c.Required {
		t.Errorf("expected metal missing and required=true, got %+v", c)
	}

	// A stray metal-wine-cache directory alone must not satisfy checkMetal.
	if err := os.MkdirAll(filepath.Join(root, "metal-wine-cache"), 0o755); err != nil {
		t.Fatalf("mkdir metal-wine-cache: %v", err)
	}
	metalCacheRep, err := RunDoctor(DoctorOptions{
		Root:      root,
		Component: "metal",
		Getenv:    mapGetenv(map[string]string{}),
		LookPath:  noLookPath,
	})
	if err != nil {
		t.Fatalf("RunDoctor metal with metal-wine-cache failed: %v", err)
	}
	if metalCacheRep.OK {
		t.Fatalf("expected --component metal to fail when only metal-wine-cache is present")
	}
	if c := checkByName(t, metalCacheRep, "metal"); c.Status != DoctorStatusMissing || !c.Required {
		t.Errorf("expected metal missing and required=true with only metal-wine-cache, got %+v", c)
	}

	// Invalid component returns error.
	if _, err := RunDoctor(DoctorOptions{Root: root, Component: "bogus"}); err == nil {
		t.Fatalf("expected error for invalid component")
	}
}

func TestResolveDoctorRootPriority(t *testing.T) {
	if r := container.ResolveRoot("/explicit", mapGetenv(map[string]string{"INIX_ROOT": "/inix", "INIX_LOCAL_ROOT": "/local", "INIX_HOME": "/home", "HOME": "/u"})); r != "/explicit" {
		t.Errorf("expected /explicit, got %q", r)
	}
	if r := container.ResolveRoot("", mapGetenv(map[string]string{"INIX_ROOT": "/inix", "INIX_LOCAL_ROOT": "/local", "INIX_HOME": "/home", "HOME": "/u"})); r != "/inix" {
		t.Errorf("expected /inix, got %q", r)
	}
	if r := container.ResolveRoot("", mapGetenv(map[string]string{"INIX_LOCAL_ROOT": "/local", "INIX_HOME": "/home", "HOME": "/u"})); r != "/local" {
		t.Errorf("expected /local, got %q", r)
	}
	if r := container.ResolveRoot("", mapGetenv(map[string]string{"INIX_HOME": "/home", "HOME": "/u"})); r != "/home" {
		t.Errorf("expected /home, got %q", r)
	}
	if r := container.ResolveRoot("", mapGetenv(map[string]string{"HOME": "/u"})); r != filepath.Join("/u", ".inix") {
		t.Errorf("expected /u/.inix, got %q", r)
	}
	if r := container.ResolveRoot("  ~/custom-inix  ", mapGetenv(map[string]string{"HOME": " /u "})); r != filepath.Join("/u", "custom-inix") {
		t.Errorf("expected /u/custom-inix, got %q", r)
	}
	if r := container.ResolveRoot("   ", mapGetenv(map[string]string{"INIX_ROOT": " ~/env-inix ", "HOME": "/u"})); r != filepath.Join("/u", "env-inix") {
		t.Errorf("expected /u/env-inix, got %q", r)
	}
	if r := container.ResolveRoot("", mapGetenv(map[string]string{"INIX_HOME": " ~ ", "HOME": "/u"})); r != "/u" {
		t.Errorf("expected /u, got %q", r)
	}
}

func populatePulledAppleRoot(t *testing.T, root string) {
	t.Helper()
	for _, p := range []string{"MacOSX", "iPhoneOS", "iPhoneSimulator"} {
		makeDir(t, filepath.Join(root, "xcode-inputs", "sdks", p+".platform", "Developer", "SDKs", p+".sdk"))
	}
	touchFile(t, filepath.Join(root, "xcode-inputs", "meta", "version.plist"), "<plist/>")
	touchFile(t, filepath.Join(root, "dxroot", ".inix-dxroot"), "app Xcode.app\n")
	touchFile(t, filepath.Join(root, "simroot", ".inix-simroot"), "runtime 27.0\n")
	makeDir(t, filepath.Join(root, "simroot", "Runtime.simruntime", "Contents", "Resources", "RuntimeRoot"))
	touchFile(t, filepath.Join(root, "manifest.json"), "{}\n")
	touchFile(t, filepath.Join(root, "env.sh"), "# env\n")
}

func TestRunDoctorContainerModeAutoAndExplicit(t *testing.T) {
	root := t.TempDir()
	populatePulledAppleRoot(t, root)

	dockerLookPath := func(name string) (string, error) {
		if name == "docker" {
			return "/usr/bin/docker", nil
		}
		return "", errors.New("not found")
	}

	// 1. Auto mode on a Docker host without native swift/clang/dxrun -> container mode READY.
	rep, err := RunDoctor(DoctorOptions{
		Root:      root,
		Component: "all",
		Mode:      DoctorModeAuto,
		Getenv:    mapGetenv(map[string]string{}),
		LookPath:  dockerLookPath,
	})
	if err != nil {
		t.Fatalf("RunDoctor auto container failed: %v", err)
	}
	if !rep.OK || rep.Mode != DoctorModeContainer {
		t.Fatalf("expected OK=true mode=container, got ok=%v mode=%q checks=%+v", rep.OK, rep.Mode, rep.Checks)
	}
	rt := checkByName(t, rep, "container-runtime")
	if rt.Status != DoctorStatusOK || rt.Path != "/usr/bin/docker" || rt.Detail != "docker" {
		t.Errorf("unexpected container-runtime check: %+v", rt)
	}
	for _, tool := range []string{"swift", "clang", "ld64.lld", "rcodesign", "dxrun", "qemu-aarch64", "machbroker", "dxtrap.so"} {
		c := checkByName(t, rep, tool)
		if c.Status != DoctorStatusContainer || c.Required {
			t.Errorf("expected %s to be in-container and non-required, got %+v", tool, c)
		}
	}
	var table bytes.Buffer
	if err := FormatDoctorTable(&table, rep); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(table.String(), "Status: READY (container mode)") {
		t.Errorf("expected READY (container mode) status line, got:\n%s", table.String())
	}

	// 2. Podman-only host also succeeds in container mode.
	podmanRep, err := RunDoctor(DoctorOptions{
		Root:      root,
		Component: "all",
		Mode:      DoctorModeContainer,
		Getenv:    mapGetenv(map[string]string{}),
		LookPath: func(name string) (string, error) {
			if name == "podman" {
				return "/usr/bin/podman", nil
			}
			return "", errors.New("not found")
		},
	})
	if err != nil || !podmanRep.OK {
		t.Fatalf("expected podman container mode OK, got ok=%v err=%v", podmanRep.OK, err)
	}
	if c := checkByName(t, podmanRep, "container-runtime"); c.Detail != "podman" {
		t.Errorf("expected podman detail, got %+v", c)
	}

	// 3. Missing both Docker and Podman in container mode fails with clear remediation hint.
	noRuntimeRep, err := RunDoctor(DoctorOptions{
		Root:      root,
		Component: "all",
		Mode:      DoctorModeContainer,
		Getenv:    mapGetenv(map[string]string{}),
		LookPath:  noLookPath,
	})
	if err != nil {
		t.Fatalf("RunDoctor container without runtime failed: %v", err)
	}
	if noRuntimeRep.OK {
		t.Fatalf("expected OK=false when docker and podman are missing")
	}
	foundHint := false
	for _, h := range noRuntimeRep.Hints {
		if strings.Contains(h, "Install Docker or Podman") {
			foundHint = true
			break
		}
	}
	if !foundHint {
		t.Errorf("expected Docker/Podman remediation hint, got %v", noRuntimeRep.Hints)
	}

	// 4. Inside container (INIX_IN_CONTAINER=1) auto mode switches to native mode and requires host tools.
	inContainerRep, err := RunDoctor(DoctorOptions{
		Root:      root,
		Component: "all",
		Mode:      DoctorModeAuto,
		Getenv:    mapGetenv(map[string]string{"INIX_IN_CONTAINER": "1"}),
		LookPath:  dockerLookPath,
	})
	if err != nil {
		t.Fatalf("RunDoctor INIX_IN_CONTAINER=1 failed: %v", err)
	}
	if inContainerRep.Mode != DoctorModeNative || inContainerRep.OK {
		t.Fatalf("expected mode=native and OK=false without tools inside container, got mode=%q ok=%v", inContainerRep.Mode, inContainerRep.OK)
	}

	// 5. Explicit --mode native fails when host toolchains are absent even if Docker is installed.
	nativeRep, err := RunDoctor(DoctorOptions{
		Root:      root,
		Component: "all",
		Mode:      DoctorModeNative,
		Getenv:    mapGetenv(map[string]string{}),
		LookPath:  dockerLookPath,
	})
	if err != nil {
		t.Fatalf("RunDoctor explicit native failed: %v", err)
	}
	if nativeRep.Mode != DoctorModeNative || nativeRep.OK {
		t.Fatalf("expected explicit native mode to fail without host tools, got mode=%q ok=%v", nativeRep.Mode, nativeRep.OK)
	}

	// 6. Invalid --mode returns an error.
	if _, err := RunDoctor(DoctorOptions{Root: root, Mode: "bogus"}); err == nil {
		t.Fatalf("expected error for invalid mode")
	}

	// 7. Stock swift + docker + pulled root (without ld64.lld/rcodesign) stays in container mode and passes for --component swift.
	swiftDockerRep, err := RunDoctor(DoctorOptions{
		Root:      root,
		Component: "swift",
		Mode:      DoctorModeAuto,
		Getenv:    mapGetenv(map[string]string{}),
		LookPath: func(name string) (string, error) {
			switch name {
			case "swift":
				return "/usr/bin/swift", nil
			case "docker":
				return "/usr/bin/docker", nil
			default:
				return "", errors.New("not found")
			}
		},
	})
	if err != nil {
		t.Fatalf("RunDoctor swift auto-mode failed: %v", err)
	}
	if swiftDockerRep.Mode != DoctorModeContainer || !swiftDockerRep.OK {
		t.Fatalf("expected mode=container and OK=true for stock swift + docker without ld64.lld/rcodesign, got mode=%q ok=%v checks=%+v", swiftDockerRep.Mode, swiftDockerRep.OK, swiftDockerRep.Checks)
	}

	// 8. --component swift auto-selects native when INIX_LD64_LLD is set alongside swift, clang, and rcodesign.
	toolDir := t.TempDir()
	swiftPath := filepath.Join(toolDir, "swift")
	clangPath := filepath.Join(toolDir, "clang")
	lldPath := filepath.Join(toolDir, "ld64.lld")
	rcodesignPath := filepath.Join(toolDir, "rcodesign")
	touchFile(t, swiftPath, "")
	touchFile(t, clangPath, "")
	touchFile(t, lldPath, "")
	touchFile(t, rcodesignPath, "")

	swiftNativeRep, err := RunDoctor(DoctorOptions{
		Root:      root,
		Component: "swift",
		Mode:      DoctorModeAuto,
		Getenv: mapGetenv(map[string]string{
			"INIX_SWIFT_BIN": toolDir,
			"INIX_CLANG":     clangPath,
			"INIX_LD64_LLD":  lldPath,
			"INIX_RCODESIGN": rcodesignPath,
		}),
		LookPath: dockerLookPath,
	})
	if err != nil {
		t.Fatalf("RunDoctor swift auto-native failed: %v", err)
	}
	if swiftNativeRep.Mode != DoctorModeNative || !swiftNativeRep.OK {
		t.Fatalf("expected mode=native and OK=true with INIX_LD64_LLD set, got mode=%q ok=%v checks=%+v", swiftNativeRep.Mode, swiftNativeRep.OK, swiftNativeRep.Checks)
	}
}

func TestDoctorDxrunHost(t *testing.T) {
	root := t.TempDir()
	touchFile(t, filepath.Join(root, "dxroot", ".inix-dxroot"), "app Xcode.app\n")
	touchFile(t, filepath.Join(root, "bin", "dxrun"), "")
	for _, tc := range []struct {
		os, arch, plugin string
		native           bool
	}{
		{"linux", "arm64", "", true},
		{"linux", "amd64", "", false},
		{"linux", "arm64", "explicit-plugin", false},
		{"darwin", "arm64", "", false},
	} {
		t.Run(tc.os+"-"+tc.arch+"-"+tc.plugin, func(t *testing.T) {
			rep, err := runDoctor(DoctorOptions{
				Component: "dxrun", Root: root, Getenv: mapGetenv(map[string]string{
					"DXRUN": filepath.Join(root, "bin", "dxrun"), "INIX_DXRUN": "stale",
					"DXTRAP": tc.plugin, "INIX_DXTRAP": "available-only",
				}), LookPath: noLookPath,
			}, tc.os, tc.arch)
			if err != nil || rep.OK != tc.native || rep.Mode != DoctorModeNative {
				t.Fatalf("unexpected dxrun result: %+v, %v", rep, err)
			}
			if tc.native {
				if len(rep.Checks) != 2 || rep.Checks[0].Name != "dxrun" || rep.Checks[0].Detail != "native Linux arm64" {
					t.Fatalf("unexpected native checks: %+v", rep.Checks)
				}
			} else if checkByName(t, rep, "qemu-aarch64").Status != DoctorStatusMissing {
				t.Fatalf("expected missing emulator: %+v", rep.Checks)
			}
		})
	}
}
