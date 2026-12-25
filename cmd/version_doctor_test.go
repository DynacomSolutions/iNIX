package cmd

import (
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

func runCLIWithEnv(t *testing.T, extraEnv []string, args ...string) (int, string, string) {
	t.Helper()
	c := exec.Command(os.Args[0], args...)
	c.Env = append(extraEnv, "INIX_TEST_CLI=1")
	var stdout, stderr strings.Builder
	c.Stdout = &stdout
	c.Stderr = &stderr
	err := c.Run()
	code := 0
	if ee, ok := err.(*exec.ExitError); ok {
		code = ee.ExitCode()
	} else if err != nil {
		t.Fatal(err)
	}
	return code, stdout.String(), stderr.String()
}

func TestVersionCommand(t *testing.T) {
	code, out, _ := runCLIWithEnv(t, os.Environ(), "version")
	if code != 0 || !strings.Contains(out, "inix dev") {
		t.Fatalf("version: code=%d out=%q", code, out)
	}

	code, out, _ = runCLIWithEnv(t, os.Environ(), "version", "--json")
	if code != 0 {
		t.Fatalf("version --json: code=%d out=%q", code, out)
	}
	var doc map[string]string
	if err := json.Unmarshal([]byte(out), &doc); err != nil {
		t.Fatalf("version --json invalid JSON: %v\n%s", err, out)
	}
	if doc["version"] != "dev" || doc["commit"] != "unknown" || doc["build_date"] != "unknown" {
		t.Fatalf("unexpected version JSON: %v", doc)
	}
}

func TestDoctorCommandExitCodes(t *testing.T) {
	emptyRoot := t.TempDir()
	cleanEnv := []string{"PATH=" + emptyRoot, "HOME=" + emptyRoot}

	code, out, _ := runCLIWithEnv(t, cleanEnv, "doctor", "--root", emptyRoot, "--json")
	if code != 1 {
		t.Fatalf("doctor on empty root: expected exit 1, got %d (out=%s)", code, out)
	}
	var doc map[string]any
	if err := json.Unmarshal([]byte(out), &doc); err != nil {
		t.Fatalf("doctor --json invalid JSON: %v\n%s", err, out)
	}
	if doc["ok"] != false {
		t.Fatalf("expected ok=false, got %v", doc["ok"])
	}

	// Invalid component should exit 2.
	code, _, stderr := runCLIWithEnv(t, cleanEnv, "doctor", "--root", emptyRoot, "--component", "nope")
	if code != 2 || !strings.Contains(stderr, "unknown component") {
		t.Fatalf("doctor invalid component: code=%d stderr=%q", code, stderr)
	}

	// Metal component satisfied via INIX_DEVELOPER_DIR/usr/bin/metal exits 0.
	devDir := filepath.Join(emptyRoot, "dev-dir")
	metalBin := filepath.Join(devDir, "usr", "bin", "metal")
	if err := os.MkdirAll(filepath.Dir(metalBin), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(metalBin, []byte("#!/bin/sh\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	metalEnv := append(cleanEnv, "INIX_DEVELOPER_DIR="+devDir)
	code, out, _ = runCLIWithEnv(t, metalEnv, "doctor", "--root", emptyRoot, "--component", "metal", "--json")
	if code != 0 {
		t.Fatalf("doctor --component metal with developer dir: expected exit 0, got %d (out=%s)", code, out)
	}

	// Invalid mode should exit 2.
	code, _, stderr = runCLIWithEnv(t, cleanEnv, "doctor", "--root", emptyRoot, "--mode", "nope")
	if code != 2 || !strings.Contains(stderr, "unknown mode") {
		t.Fatalf("doctor invalid mode: code=%d stderr=%q", code, stderr)
	}

	// Container host (docker on PATH + pulled Apple root, no host swift/clang/dxrun) exits 0 with READY (container mode).
	binDir := t.TempDir()
	if err := os.WriteFile(filepath.Join(binDir, "docker"), []byte("#!/bin/sh\nexit 0\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	pulledRoot := t.TempDir()
	for _, p := range []string{"MacOSX", "iPhoneOS", "iPhoneSimulator"} {
		if err := os.MkdirAll(filepath.Join(pulledRoot, "xcode-inputs", "sdks", p+".platform", "Developer", "SDKs", p+".sdk"), 0o755); err != nil {
			t.Fatal(err)
		}
	}
	if err := os.MkdirAll(filepath.Join(pulledRoot, "xcode-inputs", "meta"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(pulledRoot, "xcode-inputs", "meta", "version.plist"), []byte("<plist/>"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(pulledRoot, "dxroot"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(pulledRoot, "dxroot", ".inix-dxroot"), []byte("app Xcode.app\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(pulledRoot, "simroot", "Runtime.simruntime", "Contents", "Resources", "RuntimeRoot"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(pulledRoot, "simroot", ".inix-simroot"), []byte("runtime 27.0\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(pulledRoot, "env.sh"), []byte("# env\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	containerEnv := []string{"PATH=" + binDir, "HOME=" + emptyRoot}
	code, out, stderr = runCLIWithEnv(t, containerEnv, "doctor", "--root", pulledRoot)
	if code != 0 || !strings.Contains(out, "Status: READY (container mode)") {
		t.Fatalf("doctor container host: expected exit 0 and READY (container mode), got code=%d out=%q stderr=%q", code, out, stderr)
	}
}
