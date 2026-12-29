package cmd

import (
	"bytes"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	deviceassets "inix/inix/scripts/device"
)

func TestDeviceSubcommandsForwardArgumentsToIsolatedHelper(t *testing.T) {
	repo := t.TempDir()
	writePythonTool(t, repo, "scripts/device/cli.py")
	env := append(os.Environ(), "INIX_REPO="+repo)

	cases := []struct {
		args []string
		want string
	}{
		{
			args: []string{"list", "--json"},
			want: "list|--json",
		},
		{
			args: []string{"reveal-developer-mode", "--host", "192.0.2.10", "--pairing", "/path/device.mobiledevicepairing"},
			want: "reveal-developer-mode|--host|192.0.2.10|--pairing|/path/device.mobiledevicepairing",
		},
		{
			args: []string{"pair", "--udid", "00008110-00123456789ABCDE", "--output", "device.mobiledevicepairing", "--enable-wifi"},
			want: "pair|--udid|00008110-00123456789ABCDE|--output|device.mobiledevicepairing|--enable-wifi",
		},
		{
			args: []string{"enable-wifi", "--udid", "00008110-00123456789ABCDE"},
			want: "enable-wifi|--udid|00008110-00123456789ABCDE",
		},
		{
			args: []string{"install", "--ipa", "My App.ipa", "--host", "192.168.1.50", "--pairing", "device.mobiledevicepairing"},
			want: "install|--ipa|My App.ipa|--host|192.168.1.50|--pairing|device.mobiledevicepairing",
		},
		{
			args: []string{"status", "--udid", "00008110-00123456789ABCDE", "--json"},
			want: "status|--udid|00008110-00123456789ABCDE|--json",
		},
	}

	for _, tc := range cases {
		code, out, stderr := runCLIWithEnv(t, env, append([]string{"device"}, tc.args...)...)
		if code != 0 || !strings.Contains(out, "ARGS="+tc.want) {
			t.Fatalf("device %v: code=%d out=%q stderr=%q", tc.args, code, out, stderr)
		}
	}
}

func TestDeviceHelpListsSubcommands(t *testing.T) {
	code, out, stderr := runCLIWithEnv(t, os.Environ(), "device", "--help")
	if code != 0 {
		t.Fatalf("device --help: code=%d stderr=%q", code, stderr)
	}
	for _, want := range []string{
		"list",
		"reveal-developer-mode",
		"pair",
		"enable-wifi",
		"install",
		"status",
	} {
		if !strings.Contains(out, want) {
			t.Fatalf("device --help missing subcommand %q in output:\n%s", want, out)
		}
	}
}

func TestDeviceEmbeddedAssetsMatchSourceFiles(t *testing.T) {
	if len(deviceassets.CliPy) == 0 {
		t.Fatal("embedded cli.py is empty")
	}
	if len(deviceassets.RequirementsTxt) == 0 {
		t.Fatal("embedded requirements.txt is empty")
	}
	diskCLI, err := os.ReadFile(filepath.Join("..", "scripts", "device", "cli.py"))
	if err != nil {
		t.Fatalf("read scripts/device/cli.py: %v", err)
	}
	if !bytes.Equal(deviceassets.CliPy, diskCLI) {
		t.Fatal("embedded cli.py does not match scripts/device/cli.py")
	}
	diskReq, err := os.ReadFile(filepath.Join("..", "scripts", "device", "requirements.txt"))
	if err != nil {
		t.Fatalf("read scripts/device/requirements.txt: %v", err)
	}
	if !bytes.Equal(deviceassets.RequirementsTxt, diskReq) {
		t.Fatal("embedded requirements.txt does not match scripts/device/requirements.txt")
	}
}

func cleanEnvWithoutRepo(cacheHome string) []string {
	var env []string
	for _, entry := range os.Environ() {
		if strings.HasPrefix(entry, "INIX_REPO=") ||
			strings.HasPrefix(entry, "INIX_REPO_ROOT=") ||
			strings.HasPrefix(entry, "XDG_CACHE_HOME=") ||
			strings.HasPrefix(entry, "INIX_DEVICE_NO_VENV=") {
			continue
		}
		env = append(env, entry)
	}
	return append(env,
		"INIX_TEST_CLI=1",
		"XDG_CACHE_HOME="+cacheHome,
		"INIX_DEVICE_NO_VENV=1",
	)
}

func TestDeviceStandaloneRunsFromEmbeddedAssetsOutsideRepo(t *testing.T) {
	if _, err := exec.LookPath("python3"); err != nil {
		t.Skip("python3 not found")
	}
	outsideDir := t.TempDir()
	cacheHome := t.TempDir()

	c := exec.Command(os.Args[0], "device", "list", "--help")
	c.Dir = outsideDir
	c.Env = cleanEnvWithoutRepo(cacheHome)
	var stdout, stderr bytes.Buffer
	c.Stdout = &stdout
	c.Stderr = &stderr
	if err := c.Run(); err != nil {
		t.Fatalf("standalone device list --help failed: %v\nstdout=%s\nstderr=%s", err, stdout.String(), stderr.String())
	}
	if !strings.Contains(stdout.String(), "--json") {
		t.Fatalf("expected --json in standalone device list --help output, got:\n%s", stdout.String())
	}

	toolDir := filepath.Join(cacheHome, "inix", "tools", "device", deviceAssetsHash())
	dirInfo, err := os.Lstat(toolDir)
	if err != nil {
		t.Fatalf("stat materialized tool dir: %v", err)
	}
	if dirInfo.Mode().Perm() != 0o700 {
		t.Fatalf("expected tool dir mode 0700, got %o", dirInfo.Mode().Perm())
	}
	for _, name := range []string{"cli.py", "requirements.txt"} {
		info, err := os.Lstat(filepath.Join(toolDir, name))
		if err != nil {
			t.Fatalf("stat materialized %s: %v", name, err)
		}
		if info.Mode().Perm() != 0o600 {
			t.Fatalf("expected %s mode 0600, got %o", name, info.Mode().Perm())
		}
	}
}

func TestDeviceEmbeddedRejectsSymlinksInCacheDir(t *testing.T) {
	t.Run("symlinked tool directory", func(t *testing.T) {
		cacheHome := t.TempDir()
		decoy := t.TempDir()
		parent := filepath.Join(cacheHome, "inix", "tools", "device")
		if err := os.MkdirAll(parent, 0o700); err != nil {
			t.Fatal(err)
		}
		link := filepath.Join(parent, deviceAssetsHash())
		if err := os.Symlink(decoy, link); err != nil {
			t.Fatal(err)
		}
		t.Setenv("XDG_CACHE_HOME", cacheHome)
		if _, err := ensureEmbeddedDeviceTool(); err == nil || !strings.Contains(err.Error(), "symlink") {
			t.Fatalf("expected symlink rejection for tool dir, got: %v", err)
		}
	})

	t.Run("symlinked cli.py file", func(t *testing.T) {
		cacheHome := t.TempDir()
		decoyFile := filepath.Join(t.TempDir(), "decoy.py")
		if err := os.WriteFile(decoyFile, []byte("raise SystemExit(99)\n"), 0o600); err != nil {
			t.Fatal(err)
		}
		toolDir := filepath.Join(cacheHome, "inix", "tools", "device", deviceAssetsHash())
		if err := os.MkdirAll(toolDir, 0o700); err != nil {
			t.Fatal(err)
		}
		if err := os.Symlink(decoyFile, filepath.Join(toolDir, "cli.py")); err != nil {
			t.Fatal(err)
		}
		t.Setenv("XDG_CACHE_HOME", cacheHome)
		if _, err := ensureEmbeddedDeviceTool(); err == nil || !strings.Contains(err.Error(), "symlink") {
			t.Fatalf("expected symlink rejection for cli.py, got: %v", err)
		}
	})
}

func TestDeviceEmbeddedRejectsOverlyPermissiveModes(t *testing.T) {
	t.Run("shared 0755 inix parent directory is accepted", func(t *testing.T) {
		cacheHome := t.TempDir()
		inixDir := filepath.Join(cacheHome, "inix")
		if err := os.Mkdir(inixDir, 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.Chmod(inixDir, 0o755); err != nil {
			t.Fatal(err)
		}
		t.Setenv("XDG_CACHE_HOME", cacheHome)
		script, err := ensureEmbeddedDeviceTool()
		if err != nil {
			t.Fatalf("expected 0755 shared inix dir to be accepted, got: %v", err)
		}
		toolDir := filepath.Dir(script)
		info, err := os.Lstat(toolDir)
		if err != nil {
			t.Fatal(err)
		}
		if info.Mode().Perm() != 0o700 {
			t.Fatalf("expected tool dir mode 0700, got %04o", info.Mode().Perm())
		}
	})

	t.Run("world-readable tool directory", func(t *testing.T) {
		cacheHome := t.TempDir()
		toolDir := filepath.Join(cacheHome, "inix", "tools", "device", deviceAssetsHash())
		if err := os.MkdirAll(filepath.Dir(toolDir), 0o700); err != nil {
			t.Fatal(err)
		}
		if err := os.Mkdir(toolDir, 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.Chmod(toolDir, 0o755); err != nil {
			t.Fatal(err)
		}
		t.Setenv("XDG_CACHE_HOME", cacheHome)
		if _, err := ensureEmbeddedDeviceTool(); err == nil || !strings.Contains(err.Error(), "permissive mode") {
			t.Fatalf("expected mode rejection for tool dir, got: %v", err)
		}
	})

	t.Run("group-writable parent cache directory", func(t *testing.T) {
		cacheHome := t.TempDir()
		inixDir := filepath.Join(cacheHome, "inix")
		if err := os.Mkdir(inixDir, 0o770); err != nil {
			t.Fatal(err)
		}
		if err := os.Chmod(inixDir, 0o770); err != nil {
			t.Fatal(err)
		}
		t.Setenv("XDG_CACHE_HOME", cacheHome)
		if _, err := ensureEmbeddedDeviceTool(); err == nil || !strings.Contains(err.Error(), "permissive mode") {
			t.Fatalf("expected mode rejection for inix dir, got: %v", err)
		}
	})

	t.Run("world-readable cli.py file", func(t *testing.T) {
		cacheHome := t.TempDir()
		toolDir := filepath.Join(cacheHome, "inix", "tools", "device", deviceAssetsHash())
		for _, p := range []string{
			filepath.Join(cacheHome, "inix"),
			filepath.Join(cacheHome, "inix", "tools"),
			filepath.Join(cacheHome, "inix", "tools", "device"),
			toolDir,
		} {
			if err := os.Mkdir(p, 0o700); err != nil {
				t.Fatal(err)
			}
			if err := os.Chmod(p, 0o700); err != nil {
				t.Fatal(err)
			}
		}
		cliPath := filepath.Join(toolDir, "cli.py")
		if err := os.WriteFile(cliPath, deviceassets.CliPy, 0o644); err != nil {
			t.Fatal(err)
		}
		if err := os.Chmod(cliPath, 0o644); err != nil {
			t.Fatal(err)
		}
		t.Setenv("XDG_CACHE_HOME", cacheHome)
		if _, err := ensureEmbeddedDeviceTool(); err == nil || !strings.Contains(err.Error(), "permissive mode") {
			t.Fatalf("expected mode rejection for cli.py, got: %v", err)
		}
	})
}

func TestDeviceCacheBaseIgnoresRelativeXDGCacheHome(t *testing.T) {
	home := t.TempDir()
	want := filepath.Join(home, ".cache")
	t.Setenv("HOME", home)
	for _, rel := range []string{"-c", "rel/cache", "./cache"} {
		t.Setenv("XDG_CACHE_HOME", rel)
		got, err := deviceCacheBase()
		if err != nil {
			t.Fatalf("deviceCacheBase(%q): %v", rel, err)
		}
		if got != want {
			t.Fatalf("deviceCacheBase(%q) = %q, want %q", rel, got, want)
		}
	}
}
