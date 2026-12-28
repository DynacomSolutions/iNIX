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
