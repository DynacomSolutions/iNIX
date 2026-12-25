package cmd

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func makeFakeBin(t *testing.T, dir, name, script string) string {
	t.Helper()
	p := filepath.Join(dir, name)
	if err := os.WriteFile(p, []byte(script), 0o755); err != nil {
		t.Fatal(err)
	}
	return p
}

func TestRunCommandDryRunAndFlagPassthrough(t *testing.T) {
	binDir := t.TempDir()
	makeFakeBin(t, binDir, "docker", "#!/bin/sh\nexit 0\n")

	rootDir := t.TempDir()
	workDir := t.TempDir()
	env := []string{
		"PATH=" + binDir,
		"HOME=" + t.TempDir(),
	}

	// With explicit `--` separator and flags belonging to the inner command.
	code, out, stderr := runCLIWithEnv(t, env,
		"run", "--root", rootDir, "--workdir", workDir, "--image", "ghcr.io/dynacomsolutions/inix:0.5.0", "--dry-run",
		"--", "inix-xcodebuild", "-project", "App.xcodeproj", "-scheme", "App",
	)
	if code != 0 {
		t.Fatalf("inix run --dry-run with -- failed: code=%d stderr=%q out=%q", code, stderr, out)
	}
	for _, want := range []string{
		"docker run --rm",
		"-v " + workDir + ":/workspace",
		"-w /workspace",
		"-v " + rootDir + ":/inix-root:ro",
		"-e INIX_ROOT=/inix-root",
		"-e INIX_IN_CONTAINER=1",
		"ghcr.io/dynacomsolutions/inix:0.5.0",
		"inix-xcodebuild -project App.xcodeproj -scheme App",
	} {
		if !strings.Contains(out, want) {
			t.Errorf("dry-run output missing %q\ngot: %s", want, out)
		}
	}

	// Without `--` separator: SetInterspersed(false) must still pass `-project` to inner command.
	code, out, stderr = runCLIWithEnv(t, env,
		"run", "--root", rootDir, "--workdir", workDir, "--dry-run",
		"inix-xcodebuild", "-project", "App.xcodeproj", "--configuration", "Release",
	)
	if code != 0 {
		t.Fatalf("inix run --dry-run without -- failed: code=%d stderr=%q out=%q", code, stderr, out)
	}
	if !strings.Contains(out, "inix-xcodebuild -project App.xcodeproj --configuration Release") {
		t.Errorf("expected inner flags passed through verbatim, got: %s", out)
	}
}

func TestRunCommandExitCodePassthrough(t *testing.T) {
	binDir := t.TempDir()
	makeFakeBin(t, binDir, "docker", "#!/bin/sh\necho \"docker-called\"\nexit 42\n")

	rootDir := t.TempDir()
	workDir := t.TempDir()
	env := []string{
		"PATH=" + binDir + ":/bin:/usr/bin",
		"HOME=" + t.TempDir(),
	}

	code, out, stderr := runCLIWithEnv(t, env,
		"run", "--root", rootDir, "--workdir", workDir, "--", "false",
	)
	if code != 42 {
		t.Fatalf("expected child exit code 42, got %d (out=%q stderr=%q)", code, out, stderr)
	}
	if !strings.Contains(out, "docker-called") {
		t.Errorf("expected stdout from runtime, got %q", out)
	}
}

func TestRunCommandMissingArgsAndMissingRoot(t *testing.T) {
	binDir := t.TempDir()
	makeFakeBin(t, binDir, "docker", "#!/bin/sh\nexit 0\n")
	env := []string{"PATH=" + binDir, "HOME=" + t.TempDir()}

	// No command -> exit 2 (usage).
	code, _, _ := runCLIWithEnv(t, env, "run")
	if code != 2 {
		t.Fatalf("inix run with no args: expected exit 2, got %d", code)
	}

	// Missing root -> exit 1 with inix pull hint.
	missingRoot := filepath.Join(t.TempDir(), "no-such-root")
	code, _, stderr := runCLIWithEnv(t, env, "run", "--root", missingRoot, "--dry-run", "--", "inix", "doctor")
	if code != 1 || !strings.Contains(stderr, "inix pull") {
		t.Fatalf("expected exit 1 with inix pull hint, got code=%d stderr=%q", code, stderr)
	}
}
