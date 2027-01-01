package cmd

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func writePythonTool(t *testing.T, root, relative string) {
	t.Helper()
	path := filepath.Join(root, relative)
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte("import sys\nprint('ARGS=' + '|'.join(sys.argv[1:]))\n"), 0o644); err != nil {
		t.Fatal(err)
	}
}

func TestCommandsPassArgumentsToIsolatedHelpers(t *testing.T) {
	repo := t.TempDir()
	writePythonTool(t, repo, "scripts/preview/preview.py")
	writePythonTool(t, repo, "scripts/debug/remote_lldb.py")
	writePythonTool(t, repo, "scripts/signing/personal_team/cli.py")
	env := append(os.Environ(), "INIX_REPO="+repo)
	for _, tc := range []struct {
		command string
		args    []string
		want    string
	}{
		{command: "preview", args: []string{"--platform", "ios", "Sources"}, want: "--platform|ios|Sources"},
		{command: "debug", args: []string{"--udid", "abc", "--bundle-id", "dev.example.App"}, want: "--udid|abc|--bundle-id|dev.example.App"},
		{command: "companion-bootstrap", args: []string{"--udid", "abc", "--assets", "My Apps"}, want: "--udid|abc|--assets|My Apps"},
	} {
		code, out, stderr := runCLIWithEnv(t, env, append([]string{tc.command}, tc.args...)...)
		if code != 0 || !strings.Contains(out, "ARGS="+tc.want) {
			t.Fatalf("%s: code=%d out=%q stderr=%q", tc.command, code, out, stderr)
		}
	}
}

func TestToolIBToolCompilesMainMenuAndRejectsBadTarget(t *testing.T) {
	inPath := filepath.Join("..", "apps", "inix-parity-runner", "Resources", "fixtures", "MainMenu.xib")
	outPath := filepath.Join(t.TempDir(), "MainMenu.nib")

	code, _, stderr := runCLIWithEnv(t, os.Environ(), "tool", "ibtool", "--compile", outPath, "--minimum-deployment-target", "15.0", inPath)
	if code != 0 {
		t.Fatalf("inix tool ibtool failed: code=%d stderr=%q", code, stderr)
	}
	info, err := os.Stat(outPath)
	if err != nil {
		t.Fatalf("expected output file %s: %v", outPath, err)
	}
	if info.Size() != 3123 {
		t.Fatalf("expected 3123-byte MainMenu.nib, got %d", info.Size())
	}

	// Invalid deployment target must exit non-zero cleanly.
	code, _, stderr = runCLIWithEnv(t, os.Environ(), "tool", "ibtool", "--compile", outPath, "--minimum-deployment-target", "garbage", inPath)
	if code == 0 || !strings.Contains(stderr, "minimum-deployment-target") {
		t.Fatalf("expected failure for invalid deployment target: code=%d stderr=%q", code, stderr)
	}
}

func TestToolCoreMLCCompilesTinyModelAndRejectsBadXcode(t *testing.T) {
	inPath := filepath.Join("..", "apps", "inix-parity-runner", "Resources", "fixtures", "Tiny.mlmodel")
	outDir := t.TempDir()

	code, _, stderr := runCLIWithEnv(t, os.Environ(), "tool", "coremlc", "--xcode", "27", inPath, outDir)
	if code != 0 {
		t.Fatalf("inix tool coremlc failed: code=%d stderr=%q", code, stderr)
	}
	if _, err := os.Stat(filepath.Join(outDir, "Tiny.mlmodelc", "model.espresso.net")); err != nil {
		t.Fatalf("expected compiled model.espresso.net: %v", err)
	}

	code, _, stderr = runCLIWithEnv(t, os.Environ(), "tool", "coremlc", "--xcode", "99", inPath, outDir)
	if code == 0 || !strings.Contains(stderr, "INIX_COREML_XCODE") {
		t.Fatalf("expected failure for invalid xcode version: code=%d stderr=%q", code, stderr)
	}
}
