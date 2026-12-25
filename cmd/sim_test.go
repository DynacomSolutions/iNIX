package cmd

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// inix sim hands its arguments to scripts/darwinuser/simdevice.sh unchanged and ends with the script's own exit status.
func TestSimPassesArgumentsAndExitStatus(t *testing.T) {
	repo := t.TempDir()
	dir := filepath.Join(repo, "scripts", "darwinuser")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "simdevice.sh"), []byte("printf '[%s]' \"$@\"\necho \"runtime=$INIX_SIM_RUNTIME\"\nexit 7\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	env := append(os.Environ(), "INIX_REPO="+repo, "INIX_SIM_RUNTIME=/rt/watchos")
	for _, c := range []struct {
		args []string
		want string
	}{
		{[]string{"sim", "run", "watchos", "--alive", "60", "--screenshot", "a b.png", "My App.app"}, "[run][watchos][--alive][60][--screenshot][a b.png][My App.app]runtime=/rt/watchos"},
		{[]string{"sim", "test", "visionos", "--host-app", "A.app", "--xctest", "T.xctest", "--work", "w"}, "[test][visionos][--host-app][A.app][--xctest][T.xctest][--work][w]runtime=/rt/watchos"},
	} {
		code, out, stderr := runCLIWithEnv(t, env, c.args...)
		if code != 7 || strings.TrimSpace(out) != c.want {
			t.Errorf("%v: exit %d, stdout %q, stderr %q; want exit 7 and %q", c.args, code, out, stderr, c.want)
		}
	}
}

func TestSimUsageErrors(t *testing.T) {
	env := append(os.Environ(), "INIX_REPO="+t.TempDir())
	for _, args := range [][]string{{"sim", "run"}, {"sim", "run", "ios", "A.app"}, {"sim", "test", "tvos", "--work", "w"}, {"sim", "run", "watchos"}} {
		if code, _, stderr := runCLIWithEnv(t, env, args...); code != 2 || !strings.Contains(stderr, "inix sim:") {
			t.Errorf("%v: exit %d, stderr %q; want exit 2 and a message", args, code, stderr)
		}
	}
	code, out, _ := runCLIWithEnv(t, env, "sim", "run", "--help")
	if code != 0 || !strings.Contains(out, "INIX_SIM_RUNTIME") || !strings.Contains(out, "visionos") {
		t.Errorf("sim run --help: exit %d, %q", code, out)
	}
}
